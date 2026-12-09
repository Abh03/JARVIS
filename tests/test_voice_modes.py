import asyncio
import json
from pathlib import Path
import queue
import threading
from types import SimpleNamespace

import pytest

from thin_jarvis import voice
from thin_jarvis.router import Router
from thin_jarvis.voice_policy import local_feedback
from thin_jarvis.voice_prompts import DONE_REPLY, prompt_path


@pytest.mark.parametrize('text,enabled', [
    ('keep listening', True), ('stay active', True), ('stay alert', True),
    ('please keep listening', True),
    ('go to standby', False), ('stop active listening', False),
])
def test_listening_phrases_route_locally(config, memory, text, enabled):
    assert Router(config, memory).route(text) == ('listening-mode', enabled)


@pytest.mark.parametrize('text,expected', [
    ('close brave', ('close-app', 'brave')),
    ('close vs code', ('close-app', 'vs code')),
    ('stop brave', ('close-app', 'brave')),
    ('stop vs code', ('close-app', 'vs code')),
    ('stop the chrome', ('close-app', 'chrome')),
    ('stop brave later', ('local-help', None)),
    ('stop brave and word', ('local-help', None)),
    ('close the chrome', ('close-app', 'chrome')),
    ('close brave later', ('local-help', None)),
    ('close brave and word', ('local-help', None)),
    ('close unknown', ('local-help', None)),
    ('stop unknown', ('local-help', None)),
])
def test_short_close_requires_exact_app(config, memory, text, expected):
    assert Router(config, memory).route(text) == expected


@pytest.mark.parametrize('kind,arg,result,feedback', [
    ('desktop', 'screenshot', 'Screenshot saved locally: x.png', 'done'),
    ('desktop', 'lock', 'Screen lock requested.', 'quiet'),
    ('desktop', 'show', 'Show desktop requested.', 'quiet'),
    ('volume-step', 10, 'Volume is 30%.', 'done'),
    ('brightness', ('set', 40), 'Brightness: 40%.', 'quiet'),
    ('brightness', ('read', None), 'Brightness: 40%.', 'answer'),
    ('timer', ('cancel', 'latest'), 'No matching active timer.', 'answer'),
    ('timer', ('start', 10), 'Timer 1 set for 10 seconds.', 'done'),
    ('power', 'shutdown', 'Device shutdown scheduled in 30 seconds.', 'answer'),
    ('close-app', 'brave', 'No visible windows found for brave.', 'answer'),
])
def test_feedback_policy(kind, arg, result, feedback):
    assert local_feedback(kind, arg, result) == feedback


async def run_script(config, monkeypatch, script, responses, *, fail=False, wake_phrases=('jarvis',), interactions=1, initial_inline=None):
    """Exercise the production listener with simulated microphone and service only."""
    import vosk
    from thin_jarvis.voice_runtime import VoiceState
    config['voice']['enabled'] = True
    config['voice']['overlay_enabled'] = False
    pending = iter(script)
    captures = []; requests = []; spoken = []; endings = []; greetings = []
    root = Path(config['service']['state_dir'])
    real_end = VoiceState.end_interaction
    def end(state):
        endings.append(True);real_end(state)
        if len(endings)>=interactions:(root/'voice-stop').write_text('stop')
    monkeypatch.setattr(VoiceState, 'end_interaction', end)
    class Microphone:
        def __init__(self, **kwargs):
            self.wake = queue.Queue()
            for phrase in wake_phrases:self.wake.put(phrase.encode())
        def open(self): pass
        def close(self): pass
        def playback(self, *args): pass
    monkeypatch.setattr(voice, 'Microphone', Microphone)
    monkeypatch.setattr(vosk, 'Model', lambda *args: object())
    class Recognizer:
        def __init__(self,*args):self.text=''
        def AcceptWaveform(self,data):self.text=data.decode();return True
        def Result(self):return json.dumps({'text':self.text})
    monkeypatch.setattr(vosk, 'KaldiRecognizer', Recognizer)
    if initial_inline is not None:
        from thin_jarvis.wake_handoff import WakePacket
        from thin_jarvis.speech_capture import CommandCapture
        monkeypatch.setattr(voice,'packet_from_result',lambda *args:WakePacket(b'',0))
        monkeypatch.setattr(voice,'capture_handoff',lambda *args:CommandCapture(initial_inline.encode()))
    monkeypatch.setattr(voice, 'LocalSpeech', lambda *args: SimpleNamespace(transcribe=lambda data: data.decode()))
    def capture(*args, **kwargs):
        text = next(pending)
        captures.append((text, args[2]))
        return SimpleNamespace(audio=text.encode() if text else b'', fast_text='', too_short=False)
    monkeypatch.setattr(voice, 'capture_command', capture)
    async def greet(*args): greetings.append(True)
    monkeypatch.setattr(voice, 'greet', greet)
    class Speech:
        def __init__(self, *args): pass
        def stop(self): pass
        def close(self): pass
        def busy(self): return False
        def say(self, text, *args):
            spoken.append((text, args))
            done = threading.Event();done.set();return done
    monkeypatch.setattr(voice, 'Speech', Speech)
    class Client:
        def __init__(self, *args): pass
        async def __aenter__(self): return self
        async def __aexit__(self, *args): pass
        async def request(self, *args, **kwargs): return {'service': 'ready'}
        async def ask(self, text, *args, **kwargs):
            requests.append(text)
            if fail:
                yield {'type': 'error', 'text': 'Unverified', 'uncertain': True}
                return
            yield {'type': 'text', 'text': responses[text], 'verified': True, 'speak': text != 'play music'}
            yield {'type': 'completion', 'status': 'completed', 'llm_calls': 0}
    monkeypatch.setattr(voice, 'Client', Client)
    class Focus:
        async def acquire(self): pass
        async def release(self, **kwargs): pass
        def current_was_paused(self): return False
    monkeypatch.setattr(voice, 'PlaybackFocus', Focus)
    await asyncio.wait_for(voice._listen(config), 4)
    return SimpleNamespace(captures=captures, requests=requests, spoken=spoken,
        endings=endings, greetings=greetings,
        state=json.loads((root/'voice-status.json').read_text()))


@pytest.mark.parametrize('command,response,done', [
    ('take a screenshot', 'Screenshot saved locally: fixture.png', True),
    ('volume up', 'Volume is 30%.', True),
    ('pause music', 'Media paused.', True),
    ('lock my screen', 'Screen lock requested.', False),
    ('show desktop', 'Show desktop requested.', False),
    ('brightness down', 'Brightness: 30%.', False),
    ('close brave', 'Close requested for 1 brave window(s).', False),
    ('stop brave', 'Close requested for 1 brave window(s).', False),
    ('battery status', 'Battery 80%, plugged in.', False),
])
async def test_local_command_returns_to_standby_after_feedback(config, monkeypatch, command, response, done):
    result = await run_script(config, monkeypatch, [command], {command: response})
    assert result.requests == [command] and len(result.captures) == 1
    assert bool([text for text, _ in result.spoken if text == DONE_REPLY]) == done
    if done: assert [args[-1] for text, args in result.spoken if text == DONE_REPLY] == ['completion']
    assert len(result.endings) == 1
    assert not result.state['interaction_active']


async def test_failed_screenshot_never_says_done(config, monkeypatch):
    result = await run_script(config, monkeypatch, ['take a screenshot'], {}, fail=True)
    assert not any(text == DONE_REPLY for text, _ in result.spoken)
    assert len(result.endings) == 1


async def test_inline_wake_in_production_loop_skips_greeting_and_strips_only_activation(config,monkeypatch):
    result=await run_script(config,monkeypatch,[],{'volume up':'Volume is 40%.'},initial_inline='Jarvis, volume up')
    assert result.requests==['volume up']
    assert not result.greetings and not result.captures
    assert any(text==DONE_REPLY for text,_ in result.spoken)


async def test_malformed_local_command_does_not_leave_listener_engaged(config, monkeypatch):
    result = await run_script(config, monkeypatch, ['set a timer for no seconds'], {})
    assert not result.requests and len(result.endings) == 1
    assert not any(text == DONE_REPLY for text, _ in result.spoken)


async def test_continuous_mode_survives_silence_media_and_many_commands(config, monkeypatch):
    script = ['stay alert', '', 'take a screenshot', 'play music', 'volume down', 'go to standby']
    responses = {'take a screenshot': 'Screenshot saved locally: fixture.png',
        'play music': 'Media playing.', 'volume down': 'Volume is 20%.'}
    result = await run_script(config, monkeypatch, script, responses)
    assert result.requests == ['take a screenshot', 'play music', 'volume down']
    assert len(result.captures) == len(script) and len(result.greetings) == 1
    assert len(result.endings) == 1 and not result.state['continuous_listening']
    assert sum(text == DONE_REPLY for text, _ in result.spoken) == 2
    assert all(timeout == 12000 for _, timeout in result.captures)


@pytest.mark.parametrize('script',[['stop listening'],['stay alert','stop listening']])
async def test_stop_listening_disables_wake_without_service_or_llm(config,monkeypatch,script):
    result=await run_script(config,monkeypatch,script,{})
    assert not result.requests
    assert (Path(config['service']['state_dir'])/'wake-disabled').exists()
    assert result.state['status']=='stopped'
    assert not result.state['continuous_listening']
    assert any(text=='Turning wake-word listening off, sir.' for text,_ in result.spoken)


async def test_thank_you_signoff_preserves_wake_enabled(config,monkeypatch):
    result=await run_script(config,monkeypatch,['thank you jarvis'],{})
    assert not result.requests
    assert not (Path(config['service']['state_dir'])/'wake-disabled').exists()
    assert len(result.endings)==1


@pytest.mark.parametrize('phrase',['thank you jarvis','goodbye jarvis','stop','cancel','stop talking'])
async def test_stop_phrases_are_ignored_in_standby_before_and_after_signoff(config,monkeypatch,phrase):
    result=await run_script(config,monkeypatch,['thank you jarvis','thank you jarvis'],{},
        wake_phrases=(phrase,'jarvis',phrase,'jarvis'),interactions=2)
    assert not result.requests
    assert len(result.captures)==2 and len(result.greetings)==2
    assert len(result.endings)==2 and result.state['wake_count']==2
    assert len(result.spoken)==2
    assert all(args[-1]=='goodbye' for _,args in result.spoken)
    assert not (Path(config['service']['state_dir'])/'wake-disabled').exists()


def test_completion_recording_is_optional_and_replaceable(tmp_path):
    assert prompt_path(tmp_path, DONE_REPLY) is None
    folder = tmp_path/'Completion replies';folder.mkdir()
    clip = folder/'done-sir.mp3';clip.write_bytes(b'fixture')
    assert prompt_path(tmp_path, DONE_REPLY) == clip


async def test_completion_uses_offline_sapi_when_mp3_missing(config, tmp_path, monkeypatch):
    import comtypes.client
    calls = []
    class Speaker:
        def Speak(self, text, *args): calls.append(text)
        def WaitUntilDone(self, *args): return True
    monkeypatch.setattr(comtypes.client, 'CreateObject', lambda *args: Speaker())
    monkeypatch.setattr('thin_jarvis.tts.CloudSpeech.synthesize', lambda *args: pytest.fail('Completion must never call cloud TTS'))
    speech = voice.Speech(recordings=tmp_path, config=config)
    try:
        done = speech.say(DONE_REPLY, kind='completion')
        assert await asyncio.to_thread(done.wait, 2)
        assert calls == [DONE_REPLY] and done.playback_status == 'completed'
    finally: speech.close()


async def test_completion_prefers_replacement_recording(config, tmp_path, monkeypatch):
    import comtypes.client
    folder=tmp_path/'Completion replies';folder.mkdir()
    clip=folder/'done-sir.mp3';clip.write_bytes(b'fixture')
    played=[]
    monkeypatch.setattr(comtypes.client,'CreateObject',lambda *args:object())
    monkeypatch.setattr(voice,'play_clip',lambda path:played.append(path))
    monkeypatch.setattr('thin_jarvis.tts.CloudSpeech.synthesize',lambda *args:pytest.fail('No cloud TTS'))
    speech=voice.Speech(recordings=tmp_path,config=config)
    try:
        done=speech.say(DONE_REPLY,kind='completion')
        assert await asyncio.to_thread(done.wait,2)
        assert played==[clip] and done.playback_status=='completed'
    finally:speech.close()
