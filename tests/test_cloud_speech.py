import asyncio,base64,io,json,threading,wave
from pathlib import Path
import pytest
from thin_jarvis.tts import CloudSpeech,SpeechError
from thin_jarvis.greetings import Greetings
from thin_jarvis import voice
from datetime import datetime
from zoneinfo import ZoneInfo


def wav():
    out=io.BytesIO()
    with wave.open(out,'wb') as w:
        w.setnchannels(1);w.setsampwidth(2);w.setframerate(24000);w.writeframes(bytes(480))
    return out.getvalue()


def setup(config):
    root=Path(config['service']['state_dir'])/'tts';root.mkdir()
    for provider in ('elevenlabs','gemini'):(root/f'{provider}-key').write_text('synthetic-test-secret')
    return root


def test_credit_exhaustion_falls_back_and_rechecks_after_reset(config,monkeypatch):
    root=setup(config);calls=[];now=[1000]
    def transport(url,header,key,payload=None):
        calls.append((url,payload))
        if url.endswith('/subscription'):
            return json.dumps({'character_count':100 if now[0]<2000 else 0,'character_limit':100,'next_character_count_reset_unix':2000}).encode()
        if 'elevenlabs' in url:return b'mp3'
        return json.dumps({'steps':[{'type':'model_output','content':[{'type':'audio','data':base64.b64encode(wav()).decode()}]}]}).encode()
    monkeypatch.setattr('thin_jarvis.tts.mp3_wav',lambda raw:wav())
    speech=CloudSpeech(config,transport,lambda:now[0])
    assert speech.synthesize('test')==wav()
    assert json.loads((root/'status.json').read_text())['provider']=='gemini'
    assert all('/text-to-speech/' not in url for url,_ in calls)
    calls.clear();assert speech.synthesize('next')==wav()
    assert len(calls)==1 and 'googleapis' in calls[0][0]
    now[0]=2001;assert speech.synthesize('test')==wav()
    assert json.loads((root/'status.json').read_text())['provider']=='elevenlabs'


def test_synthesis_only_key_does_not_require_billing_permission(config,monkeypatch):
    setup(config);calls=[]
    def transport(url,*args):
        calls.append(url)
        if url.endswith('/subscription'):raise SpeechError('provider','missing_permissions')
        return b'mp3'
    monkeypatch.setattr('thin_jarvis.tts.mp3_wav',lambda raw:wav())
    speech=CloudSpeech(config,transport)
    assert speech.synthesize('one')==wav() and speech.synthesize('two')==wav()
    assert sum(url.endswith('/subscription') for url in calls)==1
    assert not any('googleapis' in url for url in calls)


def test_quota_error_switches_provider_without_replaying_elevenlabs(config):
    setup(config);calls=[]
    def transport(url,*args):
        calls.append(url)
        if url.endswith('/subscription'):return b'{"character_count":0,"character_limit":100}'
        if 'elevenlabs' in url:raise SpeechError('provider','credits_exhausted')
        return json.dumps({'steps':[{'type':'model_output','content':[{'type':'audio','data':base64.b64encode(wav()).decode()}]}]}).encode()
    speech=CloudSpeech(config,transport)
    assert speech.synthesize('test')==wav();assert speech.synthesize('test')==wav()
    assert sum('/text-to-speech/' in u for u in calls)==1


def test_cancel_during_network_call_drops_audio_and_does_not_fallback(config):
    setup(config);canceled=[False];calls=[]
    speech=CloudSpeech(config)
    def synth(text):calls.append(text);canceled[0]=True;return wav()
    speech.elevenlabs=synth;speech.gemini=lambda _:pytest.fail('Canceled speech must not use fallback')
    assert speech.synthesize('private sentence',lambda:canceled[0]) is None
    assert calls==['private sentence']


@pytest.mark.parametrize('hour,folder',[(8,'Morning'),(14,'Afternoon'),(20,'Evening')])
def test_recorded_greeting_respects_one_hour_and_local_time(config,hour,folder):
    greetings=Greetings(config)
    now=datetime(2026,11,23,hour,tzinfo=ZoneInfo('Asia/Katmandu')).timestamp()
    greetings.touch(now-3601);selected=greetings.select(now)
    assert selected.parent.name==folder and selected.is_file()
    greetings.touch(now-3600)
    assert greetings.select(now).name=='yes-sir.mp3'
    assert Greetings(config).select(now).name=='yes-sir.mp3'


def test_recent_text_conversation_suppresses_long_greeting(config):
    from thin_jarvis.memory import Memory
    memory=Memory(Path(config['service']['state_dir'])/'memory.sqlite3')
    memory.touch_session('personal',now=10000);memory.close()
    assert Greetings(config).select(10001).name=='yes-sir.mp3'


async def test_missing_recordings_never_call_tts_for_greeting(config,monkeypatch,tmp_path):
    config['voice']['recordings_dir']=str(tmp_path/'missing')
    class Speech:
        def say(self,*a):pytest.fail('Greeting must not synthesize')
    monkeypatch.setattr(voice,'play_clip',lambda _:pytest.fail('Missing clip'))
    await voice.greet(config,Speech())


async def test_answer_uses_cloud_playback_but_prompt_stays_recorded(config,monkeypatch):
    import comtypes.client
    calls=[];played=[]
    monkeypatch.setattr(comtypes.client,'CreateObject',lambda _:object())
    monkeypatch.setattr(voice,'play_clip',lambda _:played.append('recording'))
    monkeypatch.setattr(voice,'play_wav',lambda _:played.append('cloud'))
    monkeypatch.setattr('thin_jarvis.tts.CloudSpeech.synthesize',lambda self,text,canceled:calls.append(text) or wav())
    speech=voice.Speech(recordings=config['voice']['recordings_dir'],config=config)
    try:
        assert await asyncio.to_thread(speech.say('One moment, sir.',kind='acknowledgment').wait,2)
        assert await asyncio.to_thread(speech.say('Your answer.').wait,2)
        assert calls==['Your answer.'] and played==['recording','cloud']
    finally:speech.close()


async def test_stop_during_cloud_request_can_play_goodbye_immediately(config,monkeypatch):
    import comtypes.client,winsound
    entered=threading.Event();release=threading.Event();played=[]
    monkeypatch.setattr(comtypes.client,'CreateObject',lambda _:object())
    monkeypatch.setattr(winsound,'PlaySound',lambda *a:None)
    def cloud(self,text,canceled):
        entered.set();release.wait(3);return None if canceled() else wav()
    monkeypatch.setattr('thin_jarvis.tts.CloudSpeech.synthesize',cloud)
    monkeypatch.setattr(voice,'play_clip',lambda _:played.append('goodbye'))
    monkeypatch.setattr(voice,'play_wav',lambda _:pytest.fail('Canceled answer'))
    speech=voice.Speech(recordings=config['voice']['recordings_dir'],config=config)
    try:
        answer=speech.say('A slow cloud answer.');assert await asyncio.to_thread(entered.wait,1)
        speech.stop()
        from thin_jarvis.voice_prompts import SLEEP_REPLY
        goodbye=speech.say(SLEEP_REPLY[0],kind='goodbye')
        assert await asyncio.to_thread(goodbye.wait,1)
        assert answer.is_set() and played==['goodbye']
    finally:release.set();speech.close()
