import asyncio,json,threading
from types import SimpleNamespace
from pathlib import Path
import numpy as np
import pytest
from thin_jarvis.speech_capture import collect_utterance,FRAME_SAMPLES
from thin_jarvis.voice import listen_for_command
from thin_jarvis.voice_runtime import VoiceState
from thin_jarvis.voice_prompts import Prompts,REPEAT_PROMPTS
from thin_jarvis.router import Router

class Recognizer:
    def __init__(self):self.resets=0
    def AcceptWaveform(self,frame):return False
    def PartialResult(self):return '{"partial":""}'
    def FinalResult(self):return '{"text":"what time is it"}'
    def Reset(self):self.resets+=1

speech=np.full(FRAME_SAMPLES,1500,dtype='<i2').tobytes()
silence=bytes(FRAME_SAMPLES*2)

def test_short_noise_does_not_end_capture_before_question():
    recognizer=Recognizer()
    frames=[speech]*4+[silence]*30+[speech]*18+[silence]*30
    result=collect_utterance(frames,recognizer,.8)
    assert recognizer.resets==1 and result.fast_text=='what time is it' and result.audio
    assert not result.too_short


def test_only_short_noise_is_ignored_for_full_input_window():
    recognizer=Recognizer();consumed=[]
    def frames():
        for index,frame in enumerate([speech]*4+[silence]*100):consumed.append(index);yield frame
    result=collect_utterance(frames(),recognizer,.8)
    assert len(consumed)==104 and not result.audio and not result.fast_text


def test_recognized_short_control_is_kept():
    recognizer=Recognizer();recognizer.PartialResult=lambda:'{"partial":"time"}';recognizer.FinalResult=lambda:'{"text":"time"}'
    result=collect_utterance([speech]*5+[silence]*30,recognizer,.8)
    assert result.fast_text=='time' and result.audio

@pytest.mark.parametrize('second',['What time is it?','Thank you, Jarvis.'])
async def test_repeat_prompt_listens_again_without_wake(config,monkeypatch,second):
    from thin_jarvis import voice
    state=VoiceState(config);state.write('awake');closing=threading.Event();captures=[];spoken=[]
    sequence=iter([SimpleNamespace(fast_text='',audio=b'',too_short=True),SimpleNamespace(fast_text='wrong',audio=second.encode())])
    def capture(*args):captures.append(args[2]);return next(sequence)
    monkeypatch.setattr(voice,'capture_command',capture)
    class Speech:
        def say(self,text,*args):
            spoken.append(text);done=threading.Event();done.set();return done
    result=await listen_for_command(config,object(),SimpleNamespace(transcribe=lambda data:data.decode()),Speech(),state,closing,Router(config,None),Prompts())
    assert result[0]==second and captures==[12000,30000]
    assert len(spoken)==1 and spoken[0] in REPEAT_PROMPTS
    assert state.last_capture['attempt']==2

async def test_retry_waits_for_its_prompt_to_finish(config,monkeypatch):
    from thin_jarvis import voice
    state=VoiceState(config);closing=threading.Event();prompt_done=threading.Event();calls=[]
    def capture(*args):
        calls.append(1)
        if len(calls)==1:return SimpleNamespace(fast_text='',audio=b'')
        assert prompt_done.is_set()
        return SimpleNamespace(fast_text='wrong',audio=b'time')
    monkeypatch.setattr(voice,'capture_command',capture)
    class Speech:
        def say(self,*args):threading.Timer(.05,prompt_done.set).start();return prompt_done
    result=await listen_for_command(config,object(),SimpleNamespace(transcribe=lambda data:data.decode()),Speech(),state,closing,Router(config,None),Prompts())
    assert result[0]=='time' and len(calls)==2
async def test_followup_silence_returns_quietly_to_wake(config,monkeypatch):
    from thin_jarvis import voice
    state=VoiceState(config);state.write('awake');spoken=[]
    monkeypatch.setattr(voice,'capture_command',lambda *args:SimpleNamespace(fast_text='',audio=b''))
    speech=SimpleNamespace(say=lambda text,*args:spoken.append(text))
    result=await listen_for_command(config,object(),object(),speech,state,threading.Event(),Router(config,None),Prompts(),prompt_on_silence=False)
    assert result is None and spoken==[] and state.engaged is False


@pytest.mark.parametrize('boundary',['greeting','speech','repeat'])
def test_immediate_reply_is_buffered_before_command_listener_starts(monkeypatch,boundary):
    import sounddevice,vosk
    from thin_jarvis.speech_capture import Microphone,capture_command
    opened=[];closed=[]
    class Input:
        def __init__(self,**kw):opened.append(kw)
        def __enter__(self):return self
        def __exit__(self,*args):closed.append(True)
    monkeypatch.setattr(sounddevice,'RawInputStream',Input)
    recognizer=Recognizer()
    monkeypatch.setattr(vosk,'KaldiRecognizer',lambda *args:recognizer)
    mic=Microphone().open()
    try:
        # Playback echo is excluded, while stop/wake recognition stays live.
        mic.playback(True,boundary)
        mic.receive(speech)
        assert mic.commands.empty() and not mic.wake.empty()
        mic.playback(False,boundary)
        # The owner starts immediately. Wake processing can consume its copy
        # before the command recognizer is constructed without losing audio.
        for frame in [speech]*18+[silence]*30:mic.receive(frame)
        while not mic.wake.empty():mic.wake.get_nowait()
        captured=capture_command(object(),None,100,.8,None,mic)
        assert captured.fast_text=='what time is it'
        assert captured.audio.startswith(speech*18)
        assert len(opened)==1 and mic.wake.empty()
    finally:mic.close()
    assert closed==[True]


def test_microphone_overflow_keeps_recent_audio_and_stops_promptly():
    from thin_jarvis.speech_capture import Microphone
    mic=Microphone()
    for index in range(100):mic.receive(bytes([index]))
    assert mic.commands.qsize()==64
    assert mic.commands.get_nowait()==bytes([36])
    closing=threading.Event();closing.set()
    assert list(mic.frames(12000,closing))==[]


@pytest.mark.parametrize('vosk_text,whisper_text',[
    ('pause music','What time is it?'),
    ('stop','Set volume to 35%'),
    ('time','Thank you, Jarvis.'),
    ('','Play music'),
])
async def test_whisper_is_authoritative_for_every_command(config,monkeypatch,vosk_text,whisper_text):
    from thin_jarvis import voice
    state=VoiceState(config);calls=[]
    audio=speech*18
    monkeypatch.setattr(voice,'capture_command',lambda *args:SimpleNamespace(fast_text=vosk_text,audio=audio))
    def transcribe(data):calls.append(data);return whisper_text
    def unexpected_prompt(*args):raise AssertionError('Valid Whisper command should not prompt')
    result=await listen_for_command(config,object(),SimpleNamespace(transcribe=transcribe),
                                  SimpleNamespace(say=unexpected_prompt),state,threading.Event(),Router(config,None),Prompts())
    assert result[0]==whisper_text and calls==[audio]
    assert state.request_capture['refinement']=='whisper '+Path(config['voice']['whisper_model']).stem.removeprefix('ggml-')


@pytest.mark.parametrize('failure',['empty','exception'])
async def test_bad_whisper_result_retries_without_executing_vosk_guess(config,monkeypatch,failure):
    from thin_jarvis import voice
    state=VoiceState(config);calls=[];spoken=[]
    monkeypatch.setattr(voice,'capture_command',lambda *args:SimpleNamespace(fast_text='pause music',audio=speech*18))
    def transcribe(data):
        calls.append(data)
        if len(calls)==1:
            if failure=='exception':raise RuntimeError('STT unavailable')
            return ''
        return 'What time is it?'
    def say(text,*args):
        spoken.append(text);done=threading.Event();done.set();return done
    result=await listen_for_command(config,object(),SimpleNamespace(transcribe=transcribe),
                                  SimpleNamespace(say=say),state,threading.Event(),Router(config,None),Prompts())
    assert result[0]=='What time is it?' and len(calls)==2
    assert len(spoken)==1 and spoken[0] in REPEAT_PROMPTS


async def test_vosk_text_without_audio_cannot_dispatch_a_command(config,monkeypatch):
    from thin_jarvis import voice
    state=VoiceState(config);state.write('awake')
    monkeypatch.setattr(voice,'capture_command',lambda *args:SimpleNamespace(fast_text='pause music',audio=b''))
    def unexpected(*args):raise AssertionError('No audio to transcribe or prompt about')
    result=await listen_for_command(config,object(),SimpleNamespace(transcribe=unexpected),
                                  SimpleNamespace(say=unexpected),state,threading.Event(),Router(config,None),Prompts(),prompt_on_silence=False)
    assert result is None and not state.engaged
