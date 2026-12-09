import json,os,subprocess,sys,time
from pathlib import Path
from thin_jarvis.voice_runtime import VoiceState


def wait_for(path,predicate,timeout=4):
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        try:
            state=json.loads(path.read_text())
            if predicate(state):return state
        except (OSError,ValueError):pass
        time.sleep(.02)
    raise AssertionError('Overlay did not reach the expected UI state')


def test_overlay_native_visibility_speaking_and_goodbye(config):
    # Isolated UI fixture: no microphone, audio playback, AI or real action.
    state=VoiceState(config);state.write('listening')
    report=Path(config['service']['state_dir'])/'overlay-status.json'
    process=subprocess.Popen([sys.executable,'-m','thin_jarvis.overlay','--state',str(state.path),'--owner-pid',str(os.getpid()),'--hide-standby'],stdout=subprocess.DEVNULL,stderr=subprocess.PIPE,creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        wait_for(report,lambda r:r.get('status')=='running' and r.get('visible') is False)
        state.write('awake')
        wait_for(report,lambda r:r.get('visible') is True and r.get('rendered_state')=='listening')
        state.speaking(True)
        spoken=wait_for(report,lambda r:r.get('rendered_state')=='speaking' and r.get('activity',0)>.9)
        assert spoken['speaking_frames']>0
        state.speaking(False)
        wait_for(report,lambda r:r.get('visible') is True and r.get('rendered_state')=='listening')
        state.end_interaction()
        wait_for(report,lambda r:r.get('visible') is False)
        state.write('stopped');process.wait(timeout=3)
        assert process.returncode==0
    finally:
        if process.poll() is None:process.terminate();process.wait(timeout=3)
