"""Inspect Windows capture sessions without opening or recording a microphone."""
from __future__ import annotations


def other_capture_pids(excluded=()):
    import comtypes
    import psutil
    from pycaw.api.audiopolicy import IAudioSessionControl2, IAudioSessionManager2
    from pycaw.utils import AudioUtilities

    # A Windows venv launcher can have a different PID from its Python worker.
    # Exclude only the listener's process tree, never unrelated Python apps.
    excluded=set(excluded)
    for pid in tuple(excluded):
        try:excluded.update(child.pid for child in psutil.Process(pid).children(recursive=True))
        except psutil.NoSuchProcess:pass
    comtypes.CoInitialize()
    try:
        # eCapture=1, DEVICE_STATE_ACTIVE=1. Re-enumerate on each poll so newly
        # created sessions and device switches are visible. Never inspect render.
        devices=AudioUtilities.GetDeviceEnumerator().EnumAudioEndpoints(1,1)
        found=set()
        for index in range(devices.GetCount()):
            device=devices.Item(index)
            manager=device.Activate(IAudioSessionManager2._iid_,comtypes.CLSCTX_ALL,None).QueryInterface(IAudioSessionManager2)
            sessions=manager.GetSessionEnumerator()
            for number in range(sessions.GetCount()):
                session=sessions.GetSession(number).QueryInterface(IAudioSessionControl2)
                if session.GetState()==1:  # AudioSessionStateActive, even if muted
                    pid=session.GetProcessId()
                    if pid not in excluded:found.add(pid)
        return sorted(found)
    finally:
        # Release COM pointers before uninitializing the apartment.
        devices=None;device=None;manager=None;sessions=None;session=None
        comtypes.CoUninitialize()
