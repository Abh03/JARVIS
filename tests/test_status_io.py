import ctypes,json,threading,time
from ctypes import wintypes
from pathlib import Path
from thin_jarvis.status_io import read_json,write_json
from thin_jarvis.voice_runtime import VoiceState


def lock_without_delete_sharing(path):
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE];kernel.CreateFileW.restype=wintypes.HANDLE;kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=kernel.CreateFileW(str(path),0x80000000,3,None,3,0x80,None)
    assert handle!=wintypes.HANDLE(-1).value
    return kernel,handle


def test_windows_status_lock_does_not_kill_listener(config):
    state=VoiceState(config);state.write('listening')
    kernel,handle=lock_without_delete_sharing(state.path)
    try:
        state.write('awake');state.speaking(True);state.speaking(False)
        assert state.write_failures==3
    finally:kernel.CloseHandle(handle)
    state.write('capturing')
    saved=read_json(state.path)
    assert saved['status']=='capturing' and saved['status_write_failures']==3


def test_shared_reader_and_atomic_writer_stress(tmp_path):
    path=tmp_path/'status.json';assert write_json(path,{'n':0})
    stopping=threading.Event();errors=[]
    def reader():
        while not stopping.is_set():
            try:assert isinstance(read_json(path)['n'],int)
            except OSError:pass # Atomic Windows replacement may briefly deny a new open.
            except Exception as error:errors.append(type(error).__name__)
    thread=threading.Thread(target=reader);thread.start()
    try:
        successful=sum(write_json(path,{'n':i}) for i in range(100))
    finally:stopping.set();thread.join(2)
    assert errors==[] and successful>0
    assert write_json(path,{'n':99}) and read_json(path)['n']==99


def test_metadata_storage_failure_is_nonfatal(config,monkeypatch):
    from thin_jarvis import voice_runtime
    state=VoiceState(config)
    monkeypatch.setattr(voice_runtime,'write_json',lambda *a:False)
    state.write('awake');state.working(True);state.speaking(True);state.speaking(False);state.end_interaction()
    assert state.write_failures==5 and state.engaged is False
