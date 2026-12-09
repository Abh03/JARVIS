"""Preserve a wake-word utterance while deciding whether a greeting is needed."""
from dataclasses import dataclass
import json
import math
import queue
import re
import time
from .speech_capture import CommandCapture,SAMPLE_RATE,FRAME_SAMPLES,DICTATION_SILENCE_SECONDS,dictation_request

WAKE_PAUSE_SECONDS=.5

@dataclass
class WakePacket:
    audio:bytes
    wake_end:float|None
    trailing:str=''
    keyword_recognizer:object=None


def packet_from_result(frames,total_bytes,result,recognizer=None):
    words=result.get('partial_result',result.get('result',[]))
    wake=next((word for word in words if word.get('word','').casefold()=='jarvis'),None)
    text=result.get('partial',result.get('text',''))
    suffix=re.split(r'(?i)\bjarvis\b',text,maxsplit=1)[-1].strip()
    if wake is None:
        if 'partial' not in result:return None
        # Unstable partial text is available hundreds of milliseconds before
        # stable word timestamps. Do not wait for endpointing to hear a command.
        import numpy as np
        buffered=b''.join(frames);quiet=0;offset=0;position=0
        for frame in frames:
            samples=np.frombuffer(frame,dtype='<i2').astype(np.float32)
            level=math.sqrt(float(np.dot(samples,samples))/max(1,len(samples)))/32768
            if level<.012:quiet+=len(frame)
            else:
                if quiet>=.16*SAMPLE_RATE*2:offset=max(0,position-int(.1*SAMPLE_RATE)*2)
                quiet=0
            position+=len(frame)
        return WakePacket(buffered[offset:],None,suffix,recognizer)
    start=max(0,int((wake['start']-.1)*SAMPLE_RATE)*2)
    buffered=b''.join(frames);base=total_bytes-len(buffered)
    offset=max(0,start-base);offset-=offset%2
    audio=buffered[offset:]
    return WakePacket(audio,max(0,wake['end']-(base+offset)/(SAMPLE_RATE*2)),suffix,recognizer)


def without_wake_word(text):
    # Strip only the leading activation, never project names inside the command.
    return re.sub(r'(?i)^\s*(?:hey[ ,]+)?jarvis\b[\s,.:;!?-]*','',text,count=1).strip()


def capture_handoff(packet,microphone,closing,silence_seconds=.8,recognizer=None):
    """None means a bare wake paused for 0.5s; otherwise return the full audio.

    Only speech/Vosk metadata decides greeting timing. Whisper still transcribes
    and authorizes every actual command; no Vosk command guess is executed.
    """
    import numpy as np
    step=FRAME_SAMPLES*2
    initial=[packet.audio[i:i+step] for i in range(0,len(packet.audio),step)]
    pending=iter(initial);audio=[];elapsed=0.;silent=0.;after_wake=0
    inline=bool(packet.trailing);dictation=False;deadline=time.monotonic()+90
    while not closing.is_set() and time.monotonic()<deadline:
        seeded=True
        try:frame=next(pending)
        except StopIteration:
            seeded=False
            try:frame=microphone.wake.get(timeout=.1)
            except queue.Empty:continue
        samples=np.frombuffer(frame,dtype='<i2').astype(np.float32)
        if not len(samples):continue
        duration=len(samples)/SAMPLE_RATE
        level=math.sqrt(float(np.dot(samples,samples))/len(samples))/32768
        talking=level>=.012
        if talking:
            silent=0
            if packet.wake_end is not None and elapsed>=packet.wake_end+.12:
                after_wake+=1
                if after_wake>=3:inline=True
        else:silent+=duration
        elapsed+=duration;audio.append(frame)
        if not seeded and packet.keyword_recognizer is not None:
            keyword=packet.keyword_recognizer
            accepted=keyword.AcceptWaveform(frame)
            data=json.loads(keyword.Result() if accepted else keyword.PartialResult())
            text=data.get('text',data.get('partial',''))
            if re.search(r'(?i)\bjarvis\b\s+\S',text):inline=True
        if recognizer is not None:
            accepted=recognizer.AcceptWaveform(frame)
            data=json.loads(recognizer.Result() if accepted else recognizer.PartialResult())
            text=data.get('text',data.get('partial',''))
            words=text.casefold().split()
            if 'jarvis' in words and words.index('jarvis')<len(words)-1:inline=True
            if dictation_request(text):dictation=True
        if elapsed>=(packet.wake_end or 0) and not inline and silent+1e-9>=WAKE_PAUSE_SECONDS:
            return None
        threshold=max(silence_seconds,DICTATION_SILENCE_SECONDS) if dictation else silence_seconds
        if inline and silent+1e-9>=threshold:
            if hasattr(microphone,'discard_commands'):microphone.discard_commands()
            if hasattr(microphone,'discard_wake'):microphone.discard_wake()
            return CommandCapture(b''.join(audio))
    return CommandCapture()
