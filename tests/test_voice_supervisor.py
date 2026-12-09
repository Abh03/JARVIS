import json
from pathlib import Path
from types import SimpleNamespace
from thin_jarvis.voice_supervisor import supervise


def test_failed_listener_restarts_without_resubmitting_a_command(config):
    calls=[];codes=iter([1,0])
    def spawn(args,**kwargs):
        calls.append(args)
        return SimpleNamespace(pid=123,poll=lambda:0,wait=lambda:next(codes))
    supervise(config,spawn=spawn,sleep=lambda _:None,probe=lambda _:[])
    assert len(calls)==2 and all(args[-3:]==['-m','thin_jarvis','voice'] for args in calls)
    assert not any('ask' in args for args in calls)
    status=json.loads((Path(config['service']['state_dir'])/'voice-supervisor.json').read_text())
    assert status['restarts']==1 and status['requests_replayed']==0 and status['status']=='stopped'


def test_manual_stop_never_restarts_listener(config):
    stop=Path(config['service']['state_dir'])/'voice-stop';calls=[]
    def spawn(args,**kwargs):
        calls.append(args)
        def finish():stop.write_text('stop');return 1
        return SimpleNamespace(pid=123,poll=lambda:0,wait=finish)
    supervise(config,spawn=spawn,sleep=lambda _:None,probe=lambda _:[])
    assert len(calls)==1


def test_wake_disabled_prevents_supervisor_from_starting_listener(config):
    (Path(config['service']['state_dir'])/'wake-disabled').write_text('disabled')
    calls=[]
    supervise(config,spawn=lambda *args,**kwargs:calls.append(args),sleep=lambda _:None,probe=lambda _:[])
    assert not calls
