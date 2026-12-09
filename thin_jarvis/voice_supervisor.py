"""Restart wake capture after process failure; never replay a request."""
from __future__ import annotations
from datetime import datetime,timezone
from pathlib import Path
import os,subprocess,sys,time
from .config import load,ROOT
from .status_io import write_json
from .voice_runtime import single_voice_instance
from .microphone_usage import other_capture_pids

def terminate_listener(child):
    """Windows venv launchers have a separate worker that owns the mic."""
    import psutil
    try:workers=psutil.Process(child.pid).children(recursive=True)
    except psutil.NoSuchProcess:workers=[]
    for worker in workers:
        try:worker.terminate()
        except psutil.NoSuchProcess:pass
    child.terminate()
    _,remaining=psutil.wait_procs(workers,timeout=2)
    for worker in remaining:
        try:worker.kill()
        except psutil.NoSuchProcess:pass

def supervise(c,spawn=None,sleep=time.sleep,probe=other_capture_pids,clock=time.monotonic):
    spawn=spawn or subprocess.Popen
    state=Path(c['service']['state_dir']);stop=state/'voice-stop';restarts=0
    yielding=state/'voice-yield';disabled=state/'wake-disabled';child=None;paused=False;free_since=None
    stopped=lambda:stop.exists() or disabled.exists()
    def report(status,**details):
        write_json(state/'voice-supervisor.json',{'status':status,'pid':os.getpid(),'restarts':restarts,'requests_replayed':0,'timestamp':datetime.now(timezone.utc).isoformat(),**details})
    try:
        yielding.unlink(missing_ok=True)
        while not stopped():
            try:
                busy=probe({os.getpid()})
            except Exception as error:
                report('paused_microphone' if paused else 'monitor_unavailable',monitor_error=type(error).__name__)
                # An unknown result must never resume a listener we suspended.
                free_since=None;sleep(.5);continue
            if busy:
                paused=True;free_since=None;report('paused_microphone',other_capture_count=len(busy));sleep(.5);continue
            if paused:
                if free_since is None:free_since=clock()
                if clock()-free_since<2:
                    report('paused_microphone',other_capture_count=0);sleep(.5);continue
                paused=False
            report('starting')
            with (state/'voice.stdout.log').open('a',encoding='utf-8') as output,(state/'voice.stderr.log').open('a',encoding='utf-8') as errors:
                child=spawn([sys.executable,'-m','thin_jarvis','voice'],cwd=ROOT,stdout=output,stderr=errors,creationflags=subprocess.CREATE_NO_WINDOW)
                report('running',child_pid=child.pid)
                interrupted=False
                while child.poll() is None:
                    if stopped():
                        yielding.touch();interrupted=True;break
                    try:
                        busy=probe({os.getpid(),child.pid})
                        monitor_error=None
                    except Exception as error:
                        busy=[];monitor_error=type(error).__name__
                    if busy:
                        paused=True;free_since=None;yielding.touch();interrupted=True
                        report('paused_microphone',other_capture_count=len(busy));break
                    report('running',child_pid=child.pid,monitor_error=monitor_error)
                    sleep(.5)
                if interrupted:
                    try:code=child.wait(timeout=4)
                    except subprocess.TimeoutExpired:
                        terminate_listener(child);code=child.wait(timeout=4)
                else:code=child.wait()
                child=None;yielding.unlink(missing_ok=True)
            if stopped():break
            if paused:continue
            if code==0:break
            restarts+=1;report('recovering',last_exit_code=code)
            # Backoff is interruptible by the manual stop command.
            for _ in range(min(100,10*restarts)):
                if stopped():break
                sleep(.1)
    finally:
        yielding.unlink(missing_ok=True)
        report('stopped')

def main():
    c=load()
    with single_voice_instance('Local\\ThinJARVISVoiceSupervisor') as acquired:
        if acquired:supervise(c)

if __name__=='__main__':main()
