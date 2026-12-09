"""Bounded, explicitly armed recordings for comparing capture with Whisper input."""
from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from pathlib import Path
import argparse
import json
import threading
import time
import uuid
import wave

from .status_io import read_json, write_json


class AudioDiagnostics:
    def __init__(self, state_dir):
        self.root = Path(state_dir) / 'audio-diagnostics'
        self.arm_path = Path(state_dir) / 'audio-diagnostics-armed.json'
        self.lock = threading.Lock()
        self.recent = deque(maxlen=64)  # About two seconds before capture starts.
        self.current = None
        self.remaining = 0
        self.expires = 0
        self.saved = None
        try:
            settings = read_json(self.arm_path)
            self.remaining = min(3, max(0, int(settings['remaining'])))
            self.expires = float(settings['expires'])
            self.session = str(uuid.UUID(settings['session']))
        except (OSError, ValueError, KeyError, TypeError):
            self.session = str(uuid.uuid4())

    def receive(self, frame, gated, status=''):
        with self.lock:
            if time.time() >= self.expires or (self.remaining <= 0 and self.current is None):
                self.recent.clear()
                return
            item = (frame, gated, str(status) if status else '')
            self.recent.append(item)
            if self.current is not None:self.current['frames'].append(item)

    def begin(self):
        with self.lock:
            if self.remaining <= 0 or time.time() >= self.expires:return False
            seed = list(self.recent)
            number = 4 - self.remaining
            self.remaining -= 1
            self.current = {'number':number, 'frames':deque(seed, maxlen=1200),
                            'capture_start_offset_ms':sum(len(f[0]) for f in seed) / 32,
                            'started_at':datetime.now(timezone.utc).isoformat()}
            settings = {'session':self.session,'remaining':self.remaining,'expires':self.expires}
        write_json(self.arm_path, settings)
        return True

    def end(self):
        with self.lock:
            current, self.current = self.current, None
            if self.remaining <= 0:self.recent.clear()
            if current is not None:current['frames'] = list(current['frames'])
            return current

    @staticmethod
    def wav(path, audio):
        with wave.open(str(path), 'wb') as output:
            output.setnchannels(1)
            output.setsampwidth(2)
            output.setframerate(16000)
            output.writeframes(audio)

    @staticmethod
    def levels(audio):
        import numpy as np
        values = np.frombuffer(audio, dtype='<i2').astype(np.float64)
        if not len(values):return {'duration_ms':0,'peak':0,'rms':0,'clipped_samples':0}
        return {'duration_ms':len(values)/16,'peak':round(float(np.max(np.abs(values)))/32768,5),
                'rms':round(float(np.sqrt(np.mean(values * values)))/32768,5),
                'clipped_samples':int(np.count_nonzero(np.abs(values) >= 32760))}

    def save(self, recording, capture, transcript, model, attempt):
        if recording is None:return None
        folder = self.root / self.session
        folder.mkdir(parents=True, exist_ok=True)
        prefix = f"{recording['number']:02d}"
        raw = b''.join(frame for frame, _, _ in recording['frames'])
        self.wav(folder / f'{prefix}-microphone.wav', raw)
        self.wav(folder / f'{prefix}-whisper-input.wav', capture.audio)
        details = {'started_at':recording['started_at'],'attempt':attempt,'model':Path(model).name,
                   'language':'en','whisper_transcript':transcript,'vosk_transcript':capture.fast_text,
                   'capture_start_offset_ms':recording['capture_start_offset_ms'],
                   'microphone':self.levels(raw),'whisper_input':self.levels(capture.audio),
                   'playback_gated_ms':sum(len(frame) for frame,gated,_ in recording['frames'] if gated)/32,
                   'callback_statuses':sorted({status for _,_,status in recording['frames'] if status}),
                   'remaining':self.remaining}
        (folder / f'{prefix}-transcript.json').write_text(json.dumps(details, indent=2), encoding='utf-8')
        self.saved = str(folder / f'{prefix}-transcript.json')
        return self.saved


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--arm', action='store_true', help='Save the next three capture attempts; expires in ten minutes')
    args = parser.parse_args()
    from .config import load
    state_dir = Path(load()['service']['state_dir'])
    if args.arm:
        settings = {'session':str(uuid.uuid4()),'remaining':3,'expires':time.time()+600}
        if not write_json(state_dir/'audio-diagnostics-armed.json',settings):raise OSError('Could not arm audio diagnostics')
        print(json.dumps({'armed':True,'captures':3,'restart_voice_listener':True,
                          'output':str(state_dir/'audio-diagnostics'/settings['session'])}))
    else:
        try:print(json.dumps(read_json(state_dir/'audio-diagnostics-armed.json'),indent=2))
        except OSError:print('Audio diagnostics are not armed.')


if __name__ == '__main__':main()
