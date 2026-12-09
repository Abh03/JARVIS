import asyncio,json,threading
from pathlib import Path
from types import SimpleNamespace
import pytest
from thin_jarvis import voice
from thin_jarvis.voice_prompts import is_stop_phrase,Prompts,SLEEP_REPLY,COMMAND_ACKNOWLEDGMENTS,QUESTION_ACKNOWLEDGMENTS,prompt_path
from thin_jarvis.voice_runtime import VoiceState

@pytest.mark.parametrize('text',['Thank you, Jarvis!','thank you jarvis','stop','cancel','stop talking','goodbye jarvis'])
def test_stop_phrases_are_explicit(text):assert is_stop_phrase(text)

@pytest.mark.parametrize('text',['stop music','play music','what is a bus stop','thank you','Jarvis'])
def test_stop_words_do_not_match_other_commands(text):assert not is_stop_phrase(text)

def test_original_prompt_selection_and_recordings():
    from thin_jarvis.config import load
    prompts=Prompts();root=load()['voice']['recordings_dir']
    previous=None
    for _ in range(5):
        bye=prompts.choose('goodbye');assert bye in SLEEP_REPLY and bye!=previous;previous=bye
        assert prompt_path(root,bye).is_file()
    assert prompts.choose('acknowledgment','What is a binary search?') in QUESTION_ACKNOWLEDGMENTS
    assert prompts.choose('acknowledgment','Build a fixture project') in COMMAND_ACKNOWLEDGMENTS

def test_visual_state_tracks_audio_not_just_requests(config):
    state=VoiceState(config)
    def mode():return json.loads(state.path.read_text())['visual_state']
    state.write('listening');assert mode()=='standby'
    state.write('capturing');assert mode()=='listening'
    state.write('listening');state.working(True);assert mode()=='thinking'
    state.speaking(True);assert mode()=='speaking'
    state.working(False);assert mode()=='speaking'
    state.speaking(False);assert mode()=='listening'
    state.end_interaction();assert mode()=='standby'
    state.write('stopped');assert mode()=='stopped'

async def test_recorded_prompt_audio_callbacks_and_completion(monkeypatch):
    from thin_jarvis.config import load
    import comtypes.client
    class Speaker:
        def Speak(self,*a):raise AssertionError('Available recording should be used')
    monkeypatch.setattr(comtypes.client,'CreateObject',lambda *a:Speaker())
    played=[];activity=[];first=[]
    monkeypatch.setattr(voice,'play_clip',lambda path:played.append(path))
    speech=voice.Speech(lambda *a:first.append(a),activity.append,load()['voice']['recordings_dir'])
    try:
        prompt=SLEEP_REPLY[0];done=speech.say(prompt,None,'goodbye')
        assert await asyncio.to_thread(done.wait,2)
        assert played and activity==[True,False] and first==[(None,'goodbye')]
    finally:speech.close()

async def test_stop_purges_old_prompt_and_does_not_replay(monkeypatch):
    import comtypes.client,winsound
    from thin_jarvis.config import load
    monkeypatch.setattr(comtypes.client,'CreateObject',lambda *a:object())
    monkeypatch.setattr(winsound,'PlaySound',lambda *a:None)
    entered=threading.Event();release=threading.Event();played=[]
    def play(path):
        played.append(path)
        if len(played)==1:entered.set();release.wait(2)
    monkeypatch.setattr(voice,'play_clip',play)
    speech=voice.Speech(recordings=load()['voice']['recordings_dir'])
    try:
        first=speech.say(SLEEP_REPLY[0]);assert await asyncio.to_thread(entered.wait,2)
        stale=speech.say(SLEEP_REPLY[1]);speech.stop();release.set()
        goodbye=speech.say(SLEEP_REPLY[2]);assert await asyncio.to_thread(goodbye.wait,2)
        assert stale.is_set() and len(played)==2
        assert played[1].name==prompt_path(load()['voice']['recordings_dir'],SLEEP_REPLY[2]).name
    finally:release.set();speech.close()
