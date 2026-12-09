"""Best-effort metadata IPC; status I/O must never terminate audio capture."""
from __future__ import annotations
import json,os,threading,time
from pathlib import Path

def read_json(path):
    path=Path(path)
    if os.name!='nt':return json.loads(path.read_text(encoding='utf-8'))
    import ctypes,msvcrt
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateFileW.argtypes=[wintypes.LPCWSTR,wintypes.DWORD,wintypes.DWORD,wintypes.LPVOID,wintypes.DWORD,wintypes.DWORD,wintypes.HANDLE]
    kernel.CreateFileW.restype=wintypes.HANDLE
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    # Share deletion/rename as well as reads and writes: writers atomically replace.
    handle=kernel.CreateFileW(str(path),0x80000000,0x1|0x2|0x4,None,3,0x80,None)
    if handle==wintypes.HANDLE(-1).value:raise ctypes.WinError(ctypes.get_last_error())
    try:fd=msvcrt.open_osfhandle(handle,os.O_RDONLY|os.O_BINARY)
    except Exception:kernel.CloseHandle(handle);raise
    with os.fdopen(fd,'r',encoding='utf-8') as stream:return json.load(stream)

def write_json(path,value,attempts=5):
    path=Path(path);temporary=path.with_name(path.name+f'.{os.getpid()}.{threading.get_ident()}.tmp')
    try:
        temporary.write_text(json.dumps(value),encoding='utf-8')
        for attempt in range(attempts):
            try:os.replace(temporary,path);return True
            except PermissionError:
                if attempt+1<attempts:time.sleep(.003*(attempt+1))
        return False
    except OSError:return False
    finally:
        try:temporary.unlink(missing_ok=True)
        except OSError:pass
