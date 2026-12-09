import json
import subprocess
from pathlib import Path
from types import SimpleNamespace

from thin_jarvis.voice_supervisor import supervise


def test_capture_probe_ignores_inactive_and_own_worker_sessions(monkeypatch):
    import os
    import psutil
    from pycaw.utils import AudioUtilities
    from thin_jarvis.microphone_usage import other_capture_pids
    class Collection:
        def __init__(self,items):self.items=items
        def GetCount(self):return len(self.items)
        def Item(self,index):return self.items[index]
        GetSession=Item
    def session(pid,active):
        item=SimpleNamespace(GetState=lambda:active,GetProcessId=lambda:pid)
        item.QueryInterface=lambda _:item
        return item
    sessions=Collection([session(101,1),session(102,0),session(os.getpid(),1),session(103,1)])
    manager=SimpleNamespace(GetSessionEnumerator=lambda:sessions)
    manager.QueryInterface=lambda _:manager
    device=SimpleNamespace(Activate=lambda *args:manager)
    def endpoints(flow,status):
        assert (flow,status)==(1,1)
        return Collection([device])
    monkeypatch.setattr(AudioUtilities,'GetDeviceEnumerator',lambda:SimpleNamespace(EnumAudioEndpoints=endpoints))
    monkeypatch.setattr(psutil.Process,'children',lambda *args,**kwargs:[SimpleNamespace(pid=103)])
    assert other_capture_pids({os.getpid()})==[101]


def test_busy_mic_releases_child_then_resumes_without_replaying(config):
    state=Path(config['service']['state_dir']);calls=[];snapshots=[];ticks=[0]
    # Free at launch, occupied while running, then free for two seconds.
    usage=iter([[],[456],[456],[],[],[],[],[],[],[]])
    def probe(excluded):
        if len(calls)==1 and len(snapshots)==0:assert 123 in excluded
        return next(usage,[])
    def spawn(args,**kwargs):
        calls.append(args)
        def wait(**kw):
            if len(calls)==1:
                assert (state/'voice-yield').exists()
                snapshots.append(json.loads((state/'voice-supervisor.json').read_text()))
            return 0
        return SimpleNamespace(pid=123,poll=lambda:None if len(calls)==1 else 0,wait=wait)
    def sleep(seconds):ticks[0]+=seconds
    supervise(config,spawn=spawn,sleep=sleep,probe=probe,clock=lambda:ticks[0])
    assert len(calls)==2 and ticks[0]>=2.5
    assert snapshots[0]['status']=='paused_microphone'
    assert not (state/'voice-stop').exists() and not (state/'voice-yield').exists()
    assert all(args[-1]=='voice' for args in calls)


def test_manual_off_while_paused_never_starts_child(config):
    state=Path(config['service']['state_dir']);calls=[]
    def sleep(_):(state/'wake-disabled').write_text('disabled')
    supervise(config,spawn=lambda *a,**kw:calls.append(a),sleep=sleep,probe=lambda _:[456])
    assert calls==[]


def test_probe_failure_does_not_resume_paused_listener(config):
    state=Path(config['service']['state_dir']);calls=[];checks=[0]
    def probe(_):
        checks[0]+=1
        if checks[0]==1:return [456]
        raise OSError('fixture')
    def sleep(_):
        if checks[0]>2:(state/'voice-stop').touch()
    supervise(config,spawn=lambda *a,**kw:calls.append(a),sleep=sleep,probe=probe)
    assert calls==[]


def test_stuck_listener_is_terminated_before_waiting_for_free_mic(config):
    state=Path(config['service']['state_dir']);terminated=[];checks=[0]
    def probe(_):
        checks[0]+=1
        return [] if checks[0]==1 else [456]
    def wait(**kw):
        if not terminated:raise subprocess.TimeoutExpired('fixture',4)
        (state/'voice-stop').touch();return 1
    child=SimpleNamespace(pid=123,poll=lambda:None,wait=wait,terminate=lambda:terminated.append(True))
    supervise(config,spawn=lambda *a,**kw:child,sleep=lambda _:None,probe=probe)
    assert terminated==[True]
