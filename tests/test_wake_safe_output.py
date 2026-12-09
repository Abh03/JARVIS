import asyncio
from pathlib import Path
from types import SimpleNamespace

import pytest

from thin_jarvis.voice import Speech
from thin_jarvis.voice_prompts import spoken_text
from thin_jarvis.router import Router


@pytest.mark.parametrize('text,expected',[
    ('JARVIS is ready.', 'assistant is ready.'),
    ("Jarvis's project", "assistant's project"),
    ('Open C:\\JARVIS\\thin_jarvis', 'Open C:\\assistant\\thin_assistant'),
    ('Done, sir.', 'Done, sir.'),
    ('A jarvis tool and JARVIS answer.', 'A assistant tool and assistant answer.'),
])
def test_spoken_text_never_contains_wake_word(text,expected):
    assert spoken_text(text)==expected


@pytest.mark.parametrize('command,expected',[
    ('stop music', ('media','pause')), ('stop the music', ('media','pause')),
    ('stop video', ('media','pause')), ('stop talking', ('stop',None)),
    ('stop listening', ('wake-disable',None)), ('stop', ('stop',None)),
])
def test_stop_app_alias_preserves_existing_stop_controls(config,memory,command,expected):
    assert Router(config,memory).route(command)==expected


async def test_speech_sanitizes_both_cloud_and_sapi(config,tmp_path,monkeypatch):
    import comtypes.client
    cloud=[];local=[]
    class Speaker:
        def Speak(self,text,*args):local.append(text)
        def WaitUntilDone(self,*args):return True
    monkeypatch.setattr(comtypes.client,'CreateObject',lambda *args:Speaker())
    monkeypatch.setattr('thin_jarvis.tts.CloudSpeech.synthesize',lambda self,text,cancel:cloud.append(text))
    speech=Speech(recordings=tmp_path,config=config)
    try:
        assert await asyncio.to_thread(speech.say('JARVIS is ready.').wait,2)
        assert await asyncio.to_thread(speech.say('Jarvis is listening.',kind='acknowledgment').wait,2)
        assert cloud==['assistant is ready.']
        assert local==['assistant is ready.','assistant is listening.']
    finally:speech.close()


def test_timer_alert_does_not_speak_wake_word(config,monkeypatch):
    from thin_jarvis.desktop_controls import DesktopControls
    scripts=[]
    monkeypatch.setattr('winsound.Beep',lambda *args:None)
    monkeypatch.setattr('thin_jarvis.desktop_controls.powershell',lambda script,values:scripts.append(script))
    DesktopControls(config).timer_alert('1')
    assert 'Speak("Timer "' in scripts[0] and '"Jarvis' not in scripts[0]
