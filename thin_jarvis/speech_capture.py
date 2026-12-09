"""Capture a silence-bounded JARVIS command and transcribe it offline with Whisper."""

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass
import json
import math
import os
from pathlib import Path
import queue
import re
import time
import threading
import unicodedata

SAMPLE_RATE = 16_000
FRAME_SAMPLES = 512
COMMAND_SILENCE_SECONDS = 0.8
SILENCE_FRAMES = math.ceil(COMMAND_SILENCE_SECONDS * SAMPLE_RATE / FRAME_SAMPLES)
MIN_SPEECH_FRAMES = 10
MIN_ACTIVITY_FRAMES = 3
GOODBYE_PHRASE = "thank you jarvis"
MIN_TRANSCRIPT_CONFIDENCE = 0.35
MIN_NON_LATIN_LANGUAGE_CONFIDENCE = 0.50
DICTATION_SILENCE_SECONDS = 2.2
MAX_SPEECH_SECONDS = 90

def dictation_request(text):
    return bool(re.search(r'(?i)\b(?:e[- ]?mail|draft|compose|dictate|dictation|subject|body|reply)\b',text))


def capture_frames(source,timeout_ms,stop_event=None,speech_started=None):
    """Bound silence before speech separately from the length of spoken content."""
    deadline=time.monotonic()+timeout_ms/1000;recording=False
    while True:
        if stop_event is not None and stop_event.is_set():return
        if not recording and speech_started is not None and speech_started.is_set():
            deadline=time.monotonic()+MAX_SPEECH_SECONDS;recording=True
        remaining=deadline-time.monotonic()
        if remaining<=0:return
        try:yield source.get(timeout=min(.2,remaining))
        except queue.Empty:continue
COMMAND_VOCABULARY = (
    'Jarvis voice commands: play music, pause music, resume playback, '
    'what time is it, set volume, volume up, volume down, lock my screen, show desktop, '
    'take a screenshot, set brightness, battery status, system info, set a timer for five minutes, '
    'restart my laptop, shut down my laptop, close Brave, stop Brave, '
    'keep listening, stay alert, stay active, stop listening, go to standby, '
    'switch to VS Code, snap this window left, mute Brave, switch to headphones, '
    'open downloads, reopen closed tab, save this file, find my resume, put my laptop to sleep, '
    'thank you Jarvis, review my pending email, confirm send email.'
)


@dataclass(frozen=True)
class CommandCapture:
    audio: bytes = b""
    fast_text: str = ""
    too_short: bool = False


class LocalSpeech:
    def __init__(self, model_path):
        from pywhispercpp.model import Model
        model_path = Path(model_path)
        if not model_path.is_file():
            raise FileNotFoundError('Configured local Whisper model is unavailable')
        self.model = Model(
            str(model_path), language="en", no_context=True,
            n_threads=min(4, os.cpu_count() or 1), print_progress=False,
            print_realtime=False, redirect_whispercpp_logs_to=None,
        )
        self.vocabulary=COMMAND_VOCABULARY

    def set_account_aliases(self,aliases):
        import re
        names=[name for name in aliases if isinstance(name,str) and re.fullmatch(r'[a-z][a-z0-9_-]{0,31}',name)]
        self.account_vocabulary=(' Gmail account aliases: '+', '.join(names[:20])+'. Summarize unread emails from an account.' if names else '')
        self.vocabulary=COMMAND_VOCABULARY+getattr(self,'project_vocabulary','')+self.account_vocabulary

    def set_project_names(self,names):
        names=[name for name in names if isinstance(name,str) and re.fullmatch(r'[a-zA-Z0-9 ._-]{1,60}',name)]
        self.project_vocabulary=(' VS Code project names: '+', '.join(names[:20])+'. Open project by name in VS Code.' if names else '')
        self.vocabulary=COMMAND_VOCABULARY+self.project_vocabulary+getattr(self,'account_vocabulary','')

    def transcribe(self, audio: bytes) -> str:
        """Return a usable command, or an empty string when speech is unclear."""
        import numpy as np

        samples = np.frombuffer(audio, dtype="<i2").astype(np.float32) / 32768
        parts = []
        for segment in self.model.transcribe(
            samples, extract_probability=True, initial_prompt=getattr(self,'vocabulary',COMMAND_VOCABULARY),
        ):
            part = segment.text.strip()
            if not part or part == "[BLANK_AUDIO]":
                continue
            if not MIN_TRANSCRIPT_CONFIDENCE <= segment.probability <= 1.0:
                return ""
            parts.append(part)
        transcript = " ".join(parts)
        # Automatic language detection can mistake noise for a different script
        # even when the decoded tokens look individually plausible.
        letters = [char for char in transcript if char.isalpha()]
        if letters and not any(unicodedata.name(char, "").startswith("LATIN ") for char in letters):
            (_, confidence), _ = self.model.auto_detect_language(samples)
            if not MIN_NON_LATIN_LANGUAGE_CONFIDENCE <= confidence <= 1.0:
                return ""
        return transcript


class Microphone:
    """Keep capture open across wake, playback, and command handoffs.

    Wake recognition and command capture have independent queues so waiting for
    a response to finish cannot consume the start of the owner's next command.
    Playback gates only the command queue; wake/stop detection remains available.
    """
    def __init__(self, device=None, on_frame=None, diagnostics=None):
        self.device = device
        self.on_frame = on_frame
        self.diagnostics = diagnostics
        self.wake = queue.Queue(maxsize=64)
        self.commands = queue.Queue(maxsize=64)
        self.lock = threading.Lock()
        self.speakers = set()
        self.stream = None

    @staticmethod
    def _put_latest(target, frame):
        try:
            target.put_nowait(frame)
        except queue.Full:
            try:target.get_nowait()
            except queue.Empty:pass
            target.put_nowait(frame)

    def receive(self, data, _frames=None, _timing=None, status=None):
        frame = bytes(data)
        self._put_latest(self.wake, frame)
        with self.lock:
            if not self.speakers:self._put_latest(self.commands, frame)
            if self.diagnostics:
                self.diagnostics.receive(frame, bool(self.speakers), status)
        if self.on_frame:self.on_frame()

    def playback(self, active, source='speech'):
        with self.lock:
            if active:self.speakers.add(source)
            else:self.speakers.discard(source)
            # Flush only at playback boundaries, never when listening starts.
            while True:
                try:self.commands.get_nowait()
                except queue.Empty:break

    def frames(self, timeout_ms, stop_event=None, speech_started=None):
        return capture_frames(self.commands,timeout_ms,stop_event,speech_started)

    def discard_wake(self):
        # Command audio has already been handled by the command recognizer.
        while True:
            try:self.wake.get_nowait()
            except queue.Empty:break

    def discard_commands(self):
        with self.lock:
            while True:
                try:self.commands.get_nowait()
                except queue.Empty:break

    def open(self):
        import sounddevice as sd
        self.stream = sd.RawInputStream(
            samplerate=SAMPLE_RATE, blocksize=FRAME_SAMPLES, device=self.device,
            dtype='int16', channels=1, callback=self.receive,
        )
        self.stream.__enter__()
        return self

    def close(self):
        stream=self.stream;self.stream=None
        if stream is not None:stream.__exit__(None, None, None)


def capture_command(model, device: int | None, timeout_ms: int, silence_seconds: float = 0.8, stop_event=None, microphone=None, dictation=False) -> CommandCapture:
    """Return the buffered audio and a fast local transcript after closing the mic."""
    import sounddevice as sd
    from vosk import KaldiRecognizer

    recognizer = KaldiRecognizer(model, SAMPLE_RATE)
    speech_started=threading.Event()
    if microphone is not None:
        result = collect_utterance(microphone.frames(timeout_ms, stop_event,speech_started), recognizer, silence_seconds,dictation,speech_started.set)
        microphone.discard_wake()
        return result
    pending: queue.Queue[bytes] = queue.Queue(maxsize=64)

    def capture(indata, _frames, _timing, _status):
        try:
            pending.put_nowait(bytes(indata))
        except queue.Full:
            pass

    def frames():
        yield from capture_frames(pending,timeout_ms,stop_event,speech_started)

    with sd.RawInputStream(
        samplerate=SAMPLE_RATE, blocksize=FRAME_SAMPLES, device=device,
        dtype="int16", channels=1, callback=capture,
    ):
        return collect_utterance(frames(), recognizer, silence_seconds,dictation,speech_started.set)


def collect_utterance(frames: Iterable[bytes], recognizer, silence_seconds: float = 0.8,dictation=False,on_speech_start=None) -> CommandCapture:
    """Buffer one utterance and stop on the first frame past the silence threshold."""
    import numpy as np

    pre_roll: deque[bytes] = deque(maxlen=10)
    audio: list[bytes] = []
    recognized: list[str] = []
    speech = silence = 0
    accepted_short = False
    started=False;pause_frames=math.ceil((max(silence_seconds,DICTATION_SILENCE_SECONDS) if dictation else silence_seconds)*SAMPLE_RATE/FRAME_SAMPLES)
    for frame in frames:
        samples = np.frombuffer(frame, dtype="<i2").astype(np.float32)
        level = math.sqrt(float(np.dot(samples, samples)) / len(samples)) / 32768
        # Use a higher threshold to start capture than to retain soft word endings.
        talking = level >= (0.008 if audio else 0.015)
        if not audio:
            if not talking:
                pre_roll.append(frame)
                continue
            audio.extend(pre_roll)
            if pre_roll and recognizer.AcceptWaveform(b"".join(pre_roll)):
                recognized.append(json.loads(recognizer.Result()).get("text", ""))

        audio.append(frame)
        if recognizer.AcceptWaveform(frame):
            recognized.append(json.loads(recognizer.Result()).get("text", ""))
        if talking:
            speech += 1
            silence = 0
            if speech>=MIN_SPEECH_FRAMES and not started:
                started=True
                if on_speech_start:on_speech_start()
        else:
            silence += 1
        if silence == math.ceil(silence_seconds * SAMPLE_RATE / FRAME_SAMPLES) and not dictation:
            try:partial=json.loads(recognizer.PartialResult()).get('partial','')
            except (AttributeError,ValueError):partial=''
            if dictation_request(' '.join(recognized+[partial])):
                dictation=True;pause_frames=math.ceil(max(silence_seconds,DICTATION_SILENCE_SECONDS)*SAMPLE_RATE/FRAME_SAMPLES)
        if silence >= pause_frames:
            if speech >= MIN_SPEECH_FRAMES:
                break
            # A click or the greeting's acoustic tail must not close a fresh
            # listening window. Keep listening unless Vosk identifies a real
            # short control (e.g. time/pause/stop).
            try:partial=json.loads(recognizer.PartialResult()).get('partial','').strip().casefold()
            except (AttributeError,ValueError):partial=''
            short_controls={'time','date','pause','play','stop','cancel','next','previous','mute','unmute'}
            candidate=' '.join(filter(None,recognized+[partial])).strip()
            if speech >= MIN_ACTIVITY_FRAMES and candidate in short_controls:
                accepted_short = True
                break
            audio.clear()
            pre_roll.clear()
            recognized.clear()
            recognizer.Reset()
            speech = silence = 0

    if speech < MIN_SPEECH_FRAMES and not accepted_short:
        return CommandCapture()
    recognized.append(json.loads(recognizer.FinalResult()).get("text", ""))
    # Keep a short tail for Whisper without passing the entire silence window.
    tail = max(0, silence - 8)
    return CommandCapture(b"".join(audio[:len(audio) - tail]), " ".join(filter(None, recognized)))


