import json
import threading

import numpy as np

from thin_jarvis import speech_capture
from thin_jarvis.speech_capture import collect_utterance,capture_frames,FRAME_SAMPLES

SPEECH=np.full(FRAME_SAMPLES,1500,dtype='<i2').tobytes()
BODY=np.full(FRAME_SAMPLES,3000,dtype='<i2').tobytes()
SILENCE=bytes(FRAME_SAMPLES*2)


class Recognizer:
    def AcceptWaveform(self,frame):return False
    def PartialResult(self):return json.dumps({'partial':'send an email from main to second'})
    def FinalResult(self):return json.dumps({'text':'send an email subject test body hello'})
    def Reset(self):pass


def test_email_pause_does_not_cut_off_body_and_short_commands_remain_fast():
    frames=[SPEECH]*30+[SILENCE]*40+[BODY]*30+[SILENCE]*80
    result=collect_utterance(frames,Recognizer(),.8)
    assert BODY*30 in result.audio
    used=[]
    def short_frames():
        for frame in [SPEECH]*15+[SILENCE]*80:used.append(frame);yield frame
    recognizer=Recognizer();recognizer.PartialResult=lambda:'{"partial":"time"}'
    collect_utterance(short_frames(),recognizer,.8)
    assert len(used)==15+25


def test_body_followup_uses_dictation_pause_even_without_email_keyword():
    recognizer=Recognizer();recognizer.PartialResult=lambda:'{"partial":"hello there"}'
    result=collect_utterance([SPEECH]*30+[SILENCE]*40+[BODY]*30+[SILENCE]*80,recognizer,.8,dictation=True)
    assert BODY*30 in result.audio


def test_speech_extends_initial_wait_deadline_and_remains_bounded(monkeypatch):
    now=[0.0];started=threading.Event()
    monkeypatch.setattr(speech_capture.time,'monotonic',lambda:now[0])
    class Source:
        def get(self,timeout):now[0]+=1;return SPEECH
    frames=capture_frames(Source(),12000,speech_started=started)
    assert next(frames)==SPEECH
    now[0]=13;started.set()
    assert next(frames)==SPEECH
    now[0]=104
    assert list(frames)==[]


def test_capture_signals_speech_started_only_after_real_activity():
    signal=[]
    collect_utterance([SPEECH]*15+[SILENCE]*80,Recognizer(),.8,on_speech_start=lambda:signal.append(True))
    assert signal==[True]
    signal.clear()
    collect_utterance([SPEECH]*2+[SILENCE]*80,Recognizer(),.8,on_speech_start=lambda:signal.append(True))
    assert signal==[]
