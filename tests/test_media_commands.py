import asyncio
from types import SimpleNamespace
import pytest
from thin_jarvis.router import Router
from thin_jarvis.windows import WindowsActions,OutcomeUnknown,ActionError

@pytest.mark.parametrize('text,action',[
    ('play','resume'),('play music','resume'),('play the music','resume'),('resume playback','resume'),
    ('continue music','resume'),('unpause the video','resume'),('please play music','resume'),
    ('pause music please','pause'),('pause the music','pause'),('stop music','pause'),
    ('next song','next'),('previous song','previous'),('toggle playback','toggle')])
def test_generic_playback_is_local(config,memory,text,action):
    assert Router(config,memory).route(text)==('media',action)

def test_named_song_remains_a_browser_search(config,memory):
    assert Router(config,memory).route('play Halo by Beyonce')==('music','halo by beyonce')

class Session:
    def __init__(self,status='paused',direct=True,accepted=True,changes=True):
        self.status=status;self.direct=direct;self.accepted=accepted;self.changes=changes;self.calls=[]
    def get_playback_info(self):
        return SimpleNamespace(playback_status=SimpleNamespace(name=self.status.upper()),controls=SimpleNamespace(is_play_enabled=self.direct,is_pause_enabled=self.direct,is_play_pause_toggle_enabled=True))
    async def try_play_async(self):
        self.calls.append('play')
        if self.changes:self.status='playing'
        return self.accepted
    async def try_pause_async(self):
        self.calls.append('pause')
        if self.changes:self.status='paused'
        return self.accepted
    async def try_toggle_play_pause_async(self):
        self.calls.append('toggle');self.status='playing' if self.status=='paused' else 'paused';return self.accepted
    async def try_skip_next_async(self):raise AssertionError()
    async def try_skip_previous_async(self):raise AssertionError()

async def action(session,request):
    windows=WindowsActions();windows.media_manager=SimpleNamespace(get_current_session=lambda:session)
    return await windows.media(request)

async def test_play_when_playing_is_idempotent():
    session=Session('playing');assert await action(session,'resume')=='Media playing.';assert session.calls==[]

async def test_direct_play_and_pause_verify_state():
    session=Session('paused');assert await action(session,'resume')=='Media playing.'
    assert await action(session,'pause')=='Media paused.';assert session.calls==['play','pause']

async def test_gesture_equivalent_is_chosen_only_before_dispatch():
    session=Session('paused',direct=False);assert await action(session,'resume')=='Media playing.';assert session.calls==['toggle']
    session=Session('paused',accepted=False,changes=False)
    with pytest.raises(ActionError):await action(session,'resume')
    assert session.calls==['play']

async def test_unverified_play_is_not_repeated(monkeypatch):
    original=asyncio.sleep
    async def immediate(_):await original(0)
    monkeypatch.setattr('thin_jarvis.windows.asyncio.sleep',immediate)
    session=Session('paused',changes=False)
    with pytest.raises(OutcomeUnknown):await action(session,'resume')
    assert session.calls==['play']

async def test_generic_playback_never_calls_ai(engine):
    calls=[]
    async def media(action):calls.append(action);return 'Media playing.'
    engine.router.windows.media=media
    events=[e async for e in engine.run('play music','play-current')]
    assert events[-1]['llm_calls']==0 and engine.adapter.calls==0 and calls==['resume']
    await engine.close()
