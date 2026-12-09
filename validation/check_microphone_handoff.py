"""Explicit live mic handoff check. Samples are discarded, never saved."""
import json
from pathlib import Path
import subprocess
import sys
import time

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from thin_jarvis.config import load
from thin_jarvis.microphone_usage import other_capture_pids
from thin_jarvis.status_io import read_json

state=Path(load()['service']['state_dir'])
def wait_for(check,seconds=25):
    end=time.monotonic()+seconds
    while time.monotonic()<end:
        result=check()
        if result:return result
        time.sleep(.1)
    raise AssertionError('Timed out waiting for microphone handoff')

before=read_json(state/'voice-status.json')
assert before['status']=='listening'
capture=subprocess.Popen([sys.executable,'-c',
    "import sounddevice as sd,time; "
    "stream=sd.RawInputStream(samplerate=16000,channels=1,dtype='int16',callback=lambda *args:None); "
    "stream.start(); time.sleep(10); stream.close()"],creationflags=subprocess.CREATE_NO_WINDOW)
try:
    wait_for(lambda:read_json(state/'voice-supervisor.json').get('status')=='paused_microphone')
    # Check the actual capture sessions, not just the metadata label.
    wait_for(lambda:before['pid'] not in other_capture_pids())
    assert capture.poll() is None
    assert other_capture_pids()
    capture.wait(timeout=15)
    assert capture.returncode==0
    resumed=wait_for(lambda:(v if v.get('status')=='listening' and v.get('pid')!=before['pid'] and v.get('mic_frames',0)>0 else None)
        if (v:=read_json(state/'voice-status.json')) else None)
    result={'auto_paused':True,'jarvis_capture_released':True,'other_capture_kept_running':True,
        'auto_resumed_with_frames':True,'manual_preference_preserved':not (state/'wake-disabled').exists(),
        'raw_audio_saved':False,'requests_replayed':0}
    (state/'microphone-handoff-check.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))
finally:
    if capture.poll() is None:capture.terminate();capture.wait(timeout=5)
