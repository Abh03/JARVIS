"""Temporarily quiet other applications during a voice conversation."""
from __future__ import annotations

import asyncio
import os


class SessionVolumes:
    """Use per-app volume, leaving Jarvis and the master volume untouched."""
    def __init__(self):
        self.saved = {}

    def apply(self, restore=False):
        import comtypes
        from pycaw.pycaw import AudioUtilities
        comtypes.CoInitialize()
        try:
            for session in AudioUtilities.GetAllSessions():
                try:
                    key = session.InstanceIdentifier
                    volume = session.SimpleAudioVolume
                    current = volume.GetMasterVolume()
                    if restore:
                        previous = self.saved.get(key)
                        # Respect volume adjustments made during the conversation.
                        if previous and abs(current - previous[1]) < .001:
                            volume.SetMasterVolume(previous[0], None)
                    elif session.ProcessId != os.getpid() and session.State == 1 and not volume.GetMute():
                        lowered = current * .1
                        if key not in self.saved:
                            self.saved[key] = (current, lowered)
                            volume.SetMasterVolume(lowered, None)
                except Exception:
                    continue  # An application may close while enumerating it.
        finally:
            if restore:self.saved.clear()
            comtypes.CoUninitialize()


class PlaybackFocus:
    def __init__(self, manager=None, volumes=None):
        self.manager = manager
        self.volumes = volumes or SessionVolumes()
        self.paused = []
        self.active = False
        self.lock = asyncio.Lock()

    @staticmethod
    def status(session):
        return session.get_playback_info().playback_status.name.casefold()

    async def properties(self, session):
        try:
            info = await asyncio.wait_for(session.try_get_media_properties_async(), .2)
            return info.title, info.artist
        except Exception:
            return None

    async def pause(self, session):
        try:
            info = session.get_playback_info()
            if info.playback_status.name.casefold() != 'playing':return
            if info.controls.is_pause_enabled:
                operation = session.try_pause_async
            elif info.controls.is_play_pause_toggle_enabled:
                operation = session.try_toggle_play_pause_async
            else:return
            track = await self.properties(session)
            accepted = await asyncio.wait_for(operation(), .5)
            if accepted:
                # Retain the exact session, never resume an unrelated current app.
                self.paused.append((session, track))
                for _ in range(4):
                    if self.status(session) != 'playing':break
                    await asyncio.sleep(.05)
        except Exception:
            pass

    async def acquire(self):
        async with self.lock:
            if self.active:return
            self.active = True
            try:
                if self.manager is None:
                    from winsdk.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
                    self.manager = await asyncio.wait_for(Manager.request_async(), .5)
                await asyncio.gather(*(self.pause(s) for s in self.manager.get_sessions()))
            except Exception:
                pass
            # Also catches sound from apps without media controls. Paused apps
            # are harmless to duck while Windows catches up with their state.
            try:await asyncio.to_thread(self.volumes.apply)
            except Exception:pass

    async def release(self, resume=True):
        async with self.lock:
            if not self.active and not self.paused:return
            paused, self.paused = self.paused, []
            self.active = False
            try:await asyncio.to_thread(self.volumes.apply, True)
            except Exception:pass
            if not resume:return
            for session, track in paused:
                try:
                    if self.status(session) != 'paused':continue
                    if track is not None and await self.properties(session) != track:continue
                    controls = session.get_playback_info().controls
                    if controls.is_play_enabled:
                        await asyncio.wait_for(session.try_play_async(), .5)
                    elif controls.is_play_pause_toggle_enabled:
                        await asyncio.wait_for(session.try_toggle_play_pause_async(), .5)
                except Exception:
                    pass

    def current_was_paused(self):
        try:
            current = self.manager.get_current_session()
            return any(session == current for session, _ in self.paused)
        except Exception:
            return False
