from __future__ import annotations
from contextlib import contextmanager
from datetime import datetime,timezone
from pathlib import Path
import ctypes,json,os,threading
from .status_io import read_json,write_json

@contextmanager
def single_voice_instance(name='Local\\ThinJARVISVoice'):
    from ctypes import wintypes
    kernel=ctypes.WinDLL('kernel32',use_last_error=True)
    kernel.CreateMutexW.argtypes=[wintypes.LPVOID,wintypes.BOOL,wintypes.LPCWSTR];kernel.CreateMutexW.restype=wintypes.HANDLE
    kernel.CloseHandle.argtypes=[wintypes.HANDLE]
    handle=kernel.CreateMutexW(None,False,name)
    if not handle:raise OSError('Could not acquire voice instance mutex')
    try:
        yield ctypes.get_last_error()!=183
    finally:kernel.CloseHandle(handle)

class VoiceState:
    def __init__(self,c):
        self.root=Path(c['service']['state_dir']);self.path=self.root/'voice-status.json';self.stop=self.root/'voice-stop'
        self.frames=0;self.wakes=0;self.requests=0;self.status='loading';self.lock=threading.RLock();self.work=False;self.capture=False;self.speakers=set();self.engaged=False;self.write_failures=0;self.last_capture=None
    def write(self,status,**details):
        with self.lock:
            self.status=status
            self.capture=status in {'capturing','awake'}
            if status in {'awake','capturing'}:self.engaged=True
            if status in {'stopped','failed'}:self.engaged=False
            visual='stopped' if status in {'stopped','failed'} else 'standby' if not self.engaged else 'speaking' if self.speakers else 'listening' if self.capture else 'thinking' if self.work else 'listening'
            value={'status':status,'pid':os.getpid(),'timestamp':datetime.now(timezone.utc).isoformat(),'mic_frames':self.frames,'wake_count':self.wakes,'requests':self.requests,'visual_state':visual,'interaction_active':self.engaged,'continuous_listening':getattr(self,'continuous_listening',False),'last_capture':self.last_capture,**details}
            value['status_write_failures']=self.write_failures
            if not write_json(self.path,value):self.write_failures+=1

    def speaking(self,active,source='speech'):
        with self.lock:
            if active:self.speakers.add(source)
            else:self.speakers.discard(source)
            self.write(self.status)
    def working(self,active):
        with self.lock:self.work=active;self.write(self.status)

    def end_interaction(self):
        with self.lock:
            self.engaged=False;self.work=False
            self.write('listening')

def start_overlay(c,state):
    if not c['voice'].get('overlay_enabled',True):return None
    import subprocess,sys
    args=[sys.executable,'-m','thin_jarvis.overlay','--state',str(state.path),'--owner-pid',str(os.getpid())]
    if not c['voice'].get('overlay_idle_visible',False):args.append('--hide-standby')
    try:
        with (state.root/'overlay.stderr.log').open('w',encoding='utf-8') as errors:
            return subprocess.Popen(args,stdout=subprocess.DEVNULL,stderr=errors,creationflags=subprocess.CREATE_NO_WINDOW)
    except OSError:return None


def ensure_overlay(c,state,process):
    """Recover the visual child without interrupting capture or replaying work."""
    if not c['voice'].get('overlay_enabled',True):return process
    if process is not None and process.poll() is None:return process
    return start_overlay(c,state)

def live_voice_status(c):
    try:
        state=read_json(Path(c['service']['state_dir'])/'voice-status.json')
        age=(datetime.now(timezone.utc)-datetime.fromisoformat(state['timestamp'])).total_seconds()
        if state['status']=='stopped' or age>5:return {'status':'not running'}
        return {key:state[key] for key in ('status','pid','mic_frames','wake_count','requests','timestamp','visual_state')}
    except (OSError,ValueError,KeyError,TypeError):return {'status':'not running'}
