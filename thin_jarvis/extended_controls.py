"""Local desktop controls; explicit targets and checked native operations only."""
import ctypes
from ctypes import wintypes as w
import os
from pathlib import Path
import time
import unicodedata
from .windows import ActionError,OutcomeUnknown


class KEYBDINPUT(ctypes.Structure):
    _fields_=[('wVk',w.WORD),('wScan',w.WORD),('dwFlags',w.DWORD),('time',w.DWORD),('dwExtraInfo',ctypes.c_size_t)]
class MOUSEINPUT(ctypes.Structure):
    _fields_=[('dx',w.LONG),('dy',w.LONG),('mouseData',w.DWORD),('dwFlags',w.DWORD),('time',w.DWORD),('dwExtraInfo',ctypes.c_size_t)]
class HARDWAREINPUT(ctypes.Structure):
    _fields_=[('uMsg',w.DWORD),('wParamL',w.WORD),('wParamH',w.WORD)]
class INPUTUNION(ctypes.Union):
    _fields_=[('ki',KEYBDINPUT),('mi',MOUSEINPUT),('hi',HARDWAREINPUT)]
class INPUT(ctypes.Structure):
    _anonymous_=('u',)
    _fields_=[('type',w.DWORD),('u',INPUTUNION)]
class MONITORINFO(ctypes.Structure):
    _fields_=[('cbSize',w.DWORD),('rcMonitor',w.RECT),('rcWork',w.RECT),('dwFlags',w.DWORD)]

def api():
    user=ctypes.WinDLL('user32',use_last_error=True)
    user.GetForegroundWindow.restype=w.HWND
    user.GetWindowThreadProcessId.argtypes=[w.HWND,ctypes.POINTER(w.DWORD)]
    user.IsWindowVisible.argtypes=[w.HWND];user.IsIconic.argtypes=[w.HWND];user.IsZoomed.argtypes=[w.HWND]
    user.ShowWindow.argtypes=[w.HWND,ctypes.c_int]
    user.SetForegroundWindow.argtypes=[w.HWND];user.SetForegroundWindow.restype=w.BOOL
    user.GetWindowRect.argtypes=[w.HWND,ctypes.POINTER(w.RECT)]
    user.SetWindowPos.argtypes=[w.HWND,w.HWND,ctypes.c_int,ctypes.c_int,ctypes.c_int,ctypes.c_int,w.UINT]
    user.MonitorFromWindow.argtypes=[w.HWND,w.DWORD];user.MonitorFromWindow.restype=w.HANDLE
    user.GetMonitorInfoW.argtypes=[w.HANDLE,ctypes.POINTER(MONITORINFO)]
    user.SendInput.argtypes=[w.UINT,ctypes.POINTER(INPUT),ctypes.c_int];user.SendInput.restype=w.UINT
    user.GetAsyncKeyState.argtypes=[ctypes.c_int];user.GetAsyncKeyState.restype=ctypes.c_short
    return user

KEYS={'enter':0x0D,'escape':0x1B,'esc':0x1B,'tab':9,'space':0x20,'backspace':8,
      'left':0x25,'up':0x26,'right':0x27,'down':0x28,'page up':0x21,'page down':0x22,'home':0x24,'end':0x23}
SHORTCUTS={'save':(0x11,0x53),'undo':(0x11,0x5A),'redo':(0x11,0x59),'copy':(0x11,0x43),
           'paste':(0x11,0x56),'select-all':(0x11,0x41),
           'new-tab':(0x11,0x54),'close-tab':(0x11,0x57),'reopen-tab':(0x11,0x10,0x54),
           'refresh':(0x74,),'back':(0x12,0x25),'forward':(0x12,0x27),
           'next-tab':(0x11,9),'previous-tab':(0x11,0x10,9)}

def render_sessions():
    from pycaw.pycaw import AudioUtilities
    from pycaw.utils import AudioSession
    from pycaw.api.audiopolicy import IAudioSessionControl2
    sessions=[];seen=set()
    for device in AudioUtilities.GetAllDevices(data_flow=0,device_state=1):
        try:
            enumerator=device.AudioSessionManager.GetSessionEnumerator()
            for index in range(enumerator.GetCount()):
                control=enumerator.GetSession(index).QueryInterface(IAudioSessionControl2)
                session=AudioSession(control);key=session.InstanceIdentifier
                if key not in seen:seen.add(key);sessions.append(session)
        except Exception:continue
    return sessions

class ExtendedControls:
    def __init__(self,c):self.c=c

    def process_path(self,user,hwnd):
        import psutil
        pid=w.DWORD();user.GetWindowThreadProcessId(hwnd,ctypes.byref(pid))
        if pid.value==os.getpid():raise ActionError('Select an application window first.')
        try:return Path(psutil.Process(pid.value).exe()).resolve()
        except psutil.Error as error:raise ActionError('Cannot identify the selected application.') from error

    def app_windows(self,user,name):
        configured=self.c['apps'].get(name)
        if not configured:raise ActionError('Unknown application. Configured names: '+', '.join(self.c['apps']))
        target=Path(configured).resolve();found=[]
        callback_type=ctypes.WINFUNCTYPE(w.BOOL,w.HWND,w.LPARAM)
        def visit(hwnd,_):
            if user.IsWindowVisible(hwnd):
                try:
                    actual=self.process_path(user,hwnd)
                    packaged=target.name.casefold()=='calc.exe' and actual.name.casefold()=='calculatorapp.exe'
                    if actual==target or packaged or (target.name.casefold()==actual.name.casefold()=='notepad.exe'):found.append(hwnd)
                except (ActionError,OSError):pass
            return True
        callback=callback_type(visit);user.EnumWindows.argtypes=[callback_type,w.LPARAM]
        if not user.EnumWindows(callback,0):raise ActionError('Cannot enumerate application windows.')
        return found

    def window(self,action,name=None):
        user=api()
        windows=self.app_windows(user,name) if name else [user.GetForegroundWindow()]
        if not windows or not windows[0]:raise ActionError('No matching window is open.')
        hwnd=windows[0];self.process_path(user,hwnd)
        if action=='focus':
            kernel=ctypes.WinDLL('kernel32',use_last_error=True)
            kernel.GetCurrentThreadId.restype=w.DWORD
            current=kernel.GetCurrentThreadId();attached=[]
            user.AttachThreadInput.argtypes=[w.DWORD,w.DWORD,w.BOOL]
            try:
                threads={user.GetWindowThreadProcessId(user.GetForegroundWindow(),None),user.GetWindowThreadProcessId(hwnd,None)}
                for thread in threads-{0,current}:
                    if user.AttachThreadInput(current,thread,True):attached.append(thread)
                if user.IsIconic(hwnd):user.ShowWindow(hwnd,9)
                user.SetForegroundWindow(hwnd)
            finally:
                for thread in reversed(attached):user.AttachThreadInput(current,thread,False)
            if user.GetForegroundWindow()!=hwnd:raise OutcomeUnknown('Windows did not grant focus; no keystrokes were sent.')
            return f'Focused {name}.'
        if action in {'minimize','maximize','restore'}:
            user.ShowWindow(hwnd,{'minimize':6,'maximize':3,'restore':9}[action])
            time.sleep(.08)
            if (action=='minimize' and not user.IsIconic(hwnd)) or (action=='maximize' and not user.IsZoomed(hwnd)) or (action=='restore' and (user.IsIconic(hwnd) or user.IsZoomed(hwnd))):
                raise OutcomeUnknown('Window state was not verified; no retry.')
            return f'Window {action} requested and state checked.'
        if action in {'snap-left','snap-right'}:
            info=MONITORINFO();info.cbSize=ctypes.sizeof(info)
            if not user.GetMonitorInfoW(user.MonitorFromWindow(hwnd,2),ctypes.byref(info)):raise ActionError('Monitor work area unavailable.')
            rect=info.rcWork;half=(rect.right-rect.left)//2
            x=rect.left if action=='snap-left' else rect.left+half
            width=half if action=='snap-left' else rect.right-x
            user.ShowWindow(hwnd,9)
            if not user.SetWindowPos(hwnd,None,x,rect.top,width,rect.bottom-rect.top,0x14):raise ActionError('Windows declined window placement.')
            actual=w.RECT();user.GetWindowRect(hwnd,ctypes.byref(actual))
            if any(abs(a-b)>16 for a,b in zip((actual.left,actual.top,actual.right,actual.bottom),(x,rect.top,x+width,rect.bottom))):
                raise OutcomeUnknown('Window placement did not match; the application may enforce a minimum size. No retry.')
            return f'Window positioned on the {action[5:]} half of its monitor.'
        raise ActionError('Unsupported window action.')

    def keyboard(self,action,browser=False):
        user=api();hwnd=user.GetForegroundWindow()
        if not hwnd:raise ActionError('No foreground application.')
        target=self.process_path(user,hwnd)
        if browser and target.name.casefold() not in {'brave.exe','chrome.exe','msedge.exe','firefox.exe'}:
            raise ActionError('Select a browser window before using a browser shortcut.')
        keys=SHORTCUTS.get(action) or ((KEYS[action],) if action in KEYS else None)
        if not keys:raise ActionError('Unsupported key. Use Enter, Escape, Tab, Space, arrows, Page Up/Down, Home, End, or a supported shortcut.')
        if any(user.GetAsyncKeyState(key)&0x8000 for key in (0x10,0x11,0x12,0x5B,0x5C)):
            raise ActionError('Release held modifier keys before giving a keyboard command.')
        extended={0x21,0x22,0x23,0x24,0x25,0x26,0x27,0x28}
        events=[INPUT(type=1,ki=KEYBDINPUT(wVk=key,dwFlags=int(key in extended))) for key in keys]
        events += [INPUT(type=1,ki=KEYBDINPUT(wVk=key,dwFlags=2|int(key in extended))) for key in reversed(keys)]
        if user.GetForegroundWindow()!=hwnd:raise ActionError('Focus changed before dispatch; no keys were sent.')
        sent=user.SendInput(len(events),(INPUT*len(events))(*events),ctypes.sizeof(INPUT))
        if sent!=len(events):
            # Release only modifiers we attempted, without replaying the shortcut.
            release=[INPUT(type=1,ki=KEYBDINPUT(wVk=key,dwFlags=2)) for key in keys if key in {0x10,0x11,0x12}]
            if release:user.SendInput(len(release),(INPUT*len(release))(*release),ctypes.sizeof(INPUT))
            raise OutcomeUnknown('Windows did not accept all key events; no shortcut was repeated.')
        return f'{action.replace("-"," ").capitalize()} key events sent to {target.name}; application outcome is not independently verified.'

    def app_audio(self,name,action,value=None):
        import comtypes
        configured=self.c['apps'].get(name)
        if not configured:raise ActionError('Unknown configured application: '+name)
        if action=='volume' and (not isinstance(value,int) or not 0<=value<=100):raise ActionError('App volume must be 0 through 100.')
        if action not in {'volume','mute','unmute'}:raise ActionError('Unsupported app audio control.')
        comtypes.CoInitialize()
        try:
            target=Path(configured).resolve();sessions=[]
            for session in render_sessions():
                try:
                    if session.Process and Path(session.Process.exe()).resolve()==target:sessions.append(session)
                except Exception:continue
            if not sessions:raise ActionError(f'No active audio session for {name}. Start its audio first.')
            for session in sessions:
                volume=session.SimpleAudioVolume
                if action=='volume':
                    volume.SetMasterVolume(value/100,None)
                    if abs(volume.GetMasterVolume()*100-value)>1:raise OutcomeUnknown('App volume readback mismatch; no retry.')
                else:
                    mute=action=='mute';volume.SetMute(int(mute),None)
                    if bool(volume.GetMute())!=mute:raise OutcomeUnknown('App mute readback mismatch; no retry.')
            return f'{name} volume is {value}%.' if action=='volume' else f'{name} {"muted" if action=="mute" else "unmuted"}.'
        finally:comtypes.CoUninitialize()

    def audio_output(self,action,name=None):
        import comtypes
        from pycaw.pycaw import AudioUtilities
        from pycaw.constants import ERole
        comtypes.CoInitialize()
        try:
            devices=AudioUtilities.GetAllDevices(data_flow=0,device_state=1)
            if action=='list':return 'Available audio outputs: '+('; '.join(d.FriendlyName for d in devices) or 'none')+'.'
            if action=='current':return 'Current audio output: '+AudioUtilities.GetSpeakers().FriendlyName+'.'
            if action!='switch' or not name:raise ActionError('Unsupported audio output command.')
            alias=self.c.get('audio_outputs',{}).get(name,name).casefold()
            variants={'headphones':('headphones','headset'),'speakers':('speakers',)}.get(alias,(alias,))
            exact=[d for d in devices if alias in {d.id.casefold(),d.FriendlyName.casefold()}]
            matches=exact or [d for d in devices if any(term in d.FriendlyName.casefold() for term in variants)]
            if len(matches)!=1:raise ActionError('Audio output is unavailable or ambiguous. Say list audio outputs and use a full device name.')
            chosen=matches[0]
            AudioUtilities.SetDefaultDevice(chosen.id,roles=[ERole.eConsole,ERole.eMultimedia,ERole.eCommunications])
            if AudioUtilities.GetSpeakers().id!=chosen.id:raise OutcomeUnknown('Default audio output readback mismatch; no retry.')
            return f'Audio output switched to {chosen.FriendlyName}.'
        finally:comtypes.CoUninitialize()

    def resources(self,kind):
        import psutil
        processes=[process for process in psutil.process_iter(['name','memory_info']) if process.pid!=0]
        if kind=='cpu':
            for process in processes:
                try:process.cpu_percent(None)
                except psutil.Error:pass
            time.sleep(.3)
        totals={}
        for process in processes:
            try:
                name=process.info['name'] or 'unknown'
                amount=process.cpu_percent(None)/max(1,psutil.cpu_count() or 1) if kind=='cpu' else process.info['memory_info'].rss/2**20
                totals[name]=totals.get(name,0)+amount
            except (psutil.Error,AttributeError):pass
        if not totals:return 'No accessible process information.'
        unit='% CPU' if kind=='cpu' else 'MB RAM working set'
        return 'Largest app usage: '+ '; '.join(f'{name}: {amount:.1f} {unit}' for name,amount in sorted(totals.items(),key=lambda item:item[1],reverse=True)[:5])+'.'

    def find_files(self,query):
        # Literal metadata-only search: no file is opened or uploaded, no shell
        # or query language is evaluated. Bound work even on very large trees.
        query=query.strip().strip('"\'')
        if not query or len(query)>160 or any(char in query for char in '\\/:\x00'):raise ActionError('Use a filename or part of one, without a directory path.')
        def fold(value):return ''.join(char for char in unicodedata.normalize('NFKD',value.casefold()) if not unicodedata.combining(char))
        needle=fold(query);roots=[]
        for value in self.c.get('file_search',{}).get('roots',list(self.c.get('folders',{}).values())+list(self.c['projects'].values())):
            path=Path(value).resolve()
            if path.is_dir() and not any(path.is_relative_to(parent) for parent in roots):
                roots=[parent for parent in roots if not parent.is_relative_to(path)];roots.append(path)
        skip={'.git','.venv','venv','node_modules','__pycache__','.next','build','dist','models','state'}
        def traversable(path):
            try:return not path.is_symlink() and getattr(path.lstat(),'st_reparse_tag',0)!=0xA0000003
            except OSError:return False
        deadline=time.monotonic()+5;scanned=0;matches=[];partial=False;inaccessible=[]
        for root in roots:
            for folder,dirs,files in os.walk(root,followlinks=False,onerror=lambda error:inaccessible.append(True)):
                if time.monotonic()>=deadline:partial=True;break
                dirs[:]=sorted(d for d in dirs if d not in skip and traversable(Path(folder,d)))
                for filename in files:
                    scanned+=1
                    if needle in fold(filename):matches.append(str(Path(folder,filename)))
                    if len(matches)>=20 or scanned>=50000 or time.monotonic()>=deadline:partial=True;break
                if partial:break
            if partial:break
        result='\n'.join(matches) if matches else 'No matching filenames found in the configured search roots.'
        return result+ ('\nSearch limit reached; results may be incomplete.' if partial else '')+ ('\nSome folders were inaccessible; results may be incomplete.' if inaccessible else '')

    def display(self,action):
        if action!='off':raise ActionError('Unsupported display control.')
        user=api();user.SendMessageTimeoutW.argtypes=[w.HWND,w.UINT,w.WPARAM,w.LPARAM,w.UINT,w.UINT,ctypes.POINTER(ctypes.c_size_t)]
        user.SendMessageTimeoutW.restype=ctypes.c_ssize_t
        result=ctypes.c_size_t()
        if not user.SendMessageTimeoutW(0xFFFF,0x0112,0xF170,2,2,1000,ctypes.byref(result)):
            raise OutcomeUnknown('Display-off request was not confirmed; no retry.')
        return 'Display-off requested.'


def suspend_system():
    """Enable the process's existing shutdown privilege, then request sleep."""
    class LUID(ctypes.Structure):_fields_=[('LowPart',w.DWORD),('HighPart',w.LONG)]
    class LUIDATTR(ctypes.Structure):_fields_=[('Luid',LUID),('Attributes',w.DWORD)]
    class PRIVILEGES(ctypes.Structure):_fields_=[('PrivilegeCount',w.DWORD),('Privileges',LUIDATTR*1)]
    kernel=ctypes.WinDLL('kernel32',use_last_error=True);advapi=ctypes.WinDLL('advapi32',use_last_error=True)
    kernel.GetCurrentProcess.restype=w.HANDLE;kernel.CloseHandle.argtypes=[w.HANDLE]
    advapi.OpenProcessToken.argtypes=[w.HANDLE,w.DWORD,ctypes.POINTER(w.HANDLE)]
    advapi.LookupPrivilegeValueW.argtypes=[w.LPCWSTR,w.LPCWSTR,ctypes.POINTER(LUID)]
    advapi.AdjustTokenPrivileges.argtypes=[w.HANDLE,w.BOOL,ctypes.POINTER(PRIVILEGES),w.DWORD,ctypes.POINTER(PRIVILEGES),ctypes.POINTER(w.DWORD)]
    token=w.HANDLE();luid=LUID();previous=PRIVILEGES();length=w.DWORD();enabled=False
    if not advapi.OpenProcessToken(kernel.GetCurrentProcess(),0x28,ctypes.byref(token)):raise ActionError('Sleep privilege unavailable.')
    try:
        if not advapi.LookupPrivilegeValueW(None,'SeShutdownPrivilege',ctypes.byref(luid)):raise ActionError('Sleep privilege lookup failed.')
        requested=PRIVILEGES(1,(LUIDATTR*1)(LUIDATTR(luid,2)))
        ctypes.set_last_error(0)
        if not advapi.AdjustTokenPrivileges(token,False,ctypes.byref(requested),ctypes.sizeof(previous),ctypes.byref(previous),ctypes.byref(length)) or ctypes.get_last_error():raise ActionError('Windows did not grant sleep permission.')
        enabled=True
        power=ctypes.WinDLL('powrprof',use_last_error=True)
        power.SetSuspendState.argtypes=[ctypes.c_ubyte,ctypes.c_ubyte,ctypes.c_ubyte];power.SetSuspendState.restype=ctypes.c_ubyte
        if not power.SetSuspendState(0,0,0):raise ActionError('Windows declined sleep; the hardware or power policy may not support it.')
    finally:
        if enabled:advapi.AdjustTokenPrivileges(token,False,ctypes.byref(previous),0,None,None)
        kernel.CloseHandle(token)
