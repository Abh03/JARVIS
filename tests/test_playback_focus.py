import os
from types import SimpleNamespace

import pytest

from thin_jarvis.playback_focus import PlaybackFocus, SessionVolumes


class Session:
    def __init__(self, status='playing', supported=True, accepted=True):
        self.status = status
        self.supported = supported
        self.accepted = accepted
        self.title = 'Original track'
        self.calls = []

    def get_playback_info(self):
        return SimpleNamespace(
            playback_status=SimpleNamespace(name=self.status),
            controls=SimpleNamespace(is_pause_enabled=self.supported,
                                     is_play_pause_toggle_enabled=False,
                                     is_play_enabled=True))

    async def try_get_media_properties_async(self):
        return SimpleNamespace(title=self.title, artist='Artist')

    async def try_pause_async(self):
        self.calls.append('pause')
        if self.accepted:self.status = 'paused'
        return self.accepted

    async def try_play_async(self):
        self.calls.append('play')
        self.status = 'playing'
        return True


class Volumes:
    def __init__(self):self.calls = []
    def apply(self, restore=False):self.calls.append(restore)


def focus_for(*sessions):
    manager = SimpleNamespace(get_sessions=lambda:sessions,
                              get_current_session=lambda:sessions[0])
    volumes = Volumes()
    return PlaybackFocus(manager, volumes), volumes


async def test_only_playing_sessions_are_paused_and_resumed_once():
    playing = Session()
    already_paused = Session('paused')
    focus, volumes = focus_for(playing, already_paused)
    await focus.acquire()
    await focus.acquire()  # A second wake inside the conversation is idempotent.
    assert playing.calls == ['pause'] and already_paused.calls == []
    assert focus.current_was_paused()
    await focus.release()
    await focus.release()
    assert playing.calls == ['pause', 'play'] and already_paused.calls == []
    assert volumes.calls == [False, True]


@pytest.mark.parametrize('supported,accepted',[(False,True),(True,False)])
async def test_unsupported_or_declined_pause_still_ducks_without_auto_play(supported, accepted):
    session = Session(supported=supported, accepted=accepted)
    focus, volumes = focus_for(session)
    await focus.acquire()
    assert volumes.calls == [False] and not focus.paused
    await focus.release()
    assert 'play' not in session.calls and volumes.calls == [False, True]


@pytest.mark.parametrize('change',['track','playing','stopped','explicit_command'])
async def test_restoration_respects_changes_during_conversation(change):
    session = Session()
    focus, _ = focus_for(session)
    await focus.acquire()
    if change == 'track':session.title = 'New track'
    elif change in {'playing','stopped'}:session.status = change
    await focus.release(resume=change != 'explicit_command')
    assert session.calls == ['pause']


async def test_closed_app_does_not_prevent_other_apps_from_resuming():
    closed, live = Session(), Session()
    focus, _ = focus_for(closed, live)
    await focus.acquire()
    def disappeared():raise OSError('Session closed')
    closed.get_playback_info = disappeared
    await focus.release()
    assert live.calls == ['pause','play']


async def test_media_manager_failure_still_uses_volume_fallback():
    def unavailable():raise OSError('Media controls unavailable')
    volumes = Volumes()
    focus = PlaybackFocus(SimpleNamespace(get_sessions=unavailable),volumes)
    await focus.acquire()
    await focus.release()
    assert volumes.calls == [False,True]


async def test_toggle_only_player_is_paused_and_restored_with_known_state():
    session=Session()
    def info():
        return SimpleNamespace(playback_status=SimpleNamespace(name=session.status),
                               controls=SimpleNamespace(is_pause_enabled=False,
                                                        is_play_enabled=False,
                                                        is_play_pause_toggle_enabled=True))
    async def toggle():
        session.calls.append('toggle')
        session.status='paused' if session.status=='playing' else 'playing'
        return True
    session.get_playback_info=info
    session.try_toggle_play_pause_async=toggle
    focus,_=focus_for(session)
    await focus.acquire()
    assert session.status=='paused'
    await focus.release()
    assert session.status=='playing' and session.calls==['toggle','toggle']


class MixerVolume:
    def __init__(self, value=.8, muted=False):self.value=value;self.muted=muted
    def GetMasterVolume(self):return self.value
    def GetMute(self):return self.muted
    def SetMasterVolume(self,value,context):self.value=value


def mixer_session(key,pid,state=1,muted=False):
    return SimpleNamespace(InstanceIdentifier=key,ProcessId=pid,State=state,
                           SimpleAudioVolume=MixerVolume(muted=muted))


def test_ducking_excludes_jarvis_and_preserves_manual_volume_changes(monkeypatch):
    from pycaw.pycaw import AudioUtilities
    jarvis=mixer_session('jarvis',os.getpid())
    player=mixer_session('player',123)
    manual=mixer_session('manual',456)
    inactive=mixer_session('inactive',789,state=0)
    muted=mixer_session('muted',987,muted=True)
    sessions=[jarvis,player,manual,inactive,muted]
    monkeypatch.setattr(AudioUtilities,'GetAllSessions',lambda:sessions)
    volumes=SessionVolumes()
    volumes.apply()
    assert player.SimpleAudioVolume.value==pytest.approx(.08)
    assert jarvis.SimpleAudioVolume.value==.8
    assert inactive.SimpleAudioVolume.value==.8 and muted.SimpleAudioVolume.value==.8
    volumes.apply()  # Never compound the reduction.
    assert player.SimpleAudioVolume.value==pytest.approx(.08)
    manual.SimpleAudioVolume.value=.3
    # A newly created session in the same app must not inherit an old restore.
    replacement=mixer_session('replacement',123)
    sessions.append(replacement)
    volumes.apply(restore=True)
    assert player.SimpleAudioVolume.value==.8
    assert manual.SimpleAudioVolume.value==.3 and replacement.SimpleAudioVolume.value==.8
