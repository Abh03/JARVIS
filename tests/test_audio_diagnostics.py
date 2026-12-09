import json
import time
import uuid
import wave
from types import SimpleNamespace

from thin_jarvis.audio_diagnostics import AudioDiagnostics
from thin_jarvis.speech_capture import Microphone, FRAME_SAMPLES
from thin_jarvis.status_io import write_json


def armed(tmp_path, remaining=3, expires=None):
    write_json(tmp_path/'audio-diagnostics-armed.json',
               {'session':str(uuid.uuid4()),'remaining':remaining,
                'expires':expires if expires is not None else time.time()+600})
    return AudioDiagnostics(tmp_path)


def test_recording_disabled_unless_explicitly_armed(tmp_path):
    diagnostic=AudioDiagnostics(tmp_path)
    diagnostic.receive(b'\x00\x00',False)
    assert not diagnostic.begin() and diagnostic.end() is None
    assert not diagnostic.recent and not list(tmp_path.iterdir())


def test_raw_keeps_gated_audio_and_whisper_file_is_exact(tmp_path):
    diagnostic=armed(tmp_path)
    microphone=Microphone(diagnostics=diagnostic)
    greeting=b'\x00\x01'*FRAME_SAMPLES
    command=b'\x00\x02'*FRAME_SAMPLES
    microphone.playback(True)
    microphone.receive(greeting,status='input overflow')
    microphone.playback(False)
    assert diagnostic.begin()
    microphone.receive(command)
    recording=diagnostic.end()
    # Later microphone frames during transcription must not enter this clip.
    microphone.receive(b'\x00\x03'*FRAME_SAMPLES)
    result=diagnostic.save(recording,SimpleNamespace(audio=command,fast_text='wrong'),
                           'Play music.','ggml-small.en.bin',1)
    from pathlib import Path
    folder=Path(result).parent
    with wave.open(str(folder/'01-microphone.wav'),'rb') as raw:
        assert raw.getframerate()==16000 and raw.getnchannels()==1 and raw.getsampwidth()==2
        assert raw.readframes(raw.getnframes())==greeting+command
    with wave.open(str(folder/'01-whisper-input.wav'),'rb') as processed:
        assert processed.readframes(processed.getnframes())==command
    details=json.loads(Path(result).read_text())
    assert details['whisper_transcript']=='Play music.'
    assert details['callback_statuses']==['input overflow']
    assert details['playback_gated_ms']==32 and details['capture_start_offset_ms']==32


def test_three_attempt_limit_survives_restart(tmp_path):
    diagnostic=armed(tmp_path)
    for _ in range(3):
        assert diagnostic.begin()
        diagnostic.receive(b'\x00\x01',False)
        assert diagnostic.end() is not None
    assert not diagnostic.begin()
    assert not AudioDiagnostics(tmp_path).begin()
    diagnostic.receive(b'\x00\x01',False)
    assert not diagnostic.recent


def test_expired_arm_cannot_record(tmp_path):
    diagnostic=armed(tmp_path,expires=time.time()-1)
    diagnostic.receive(b'\x00\x01',False)
    assert not diagnostic.begin() and not diagnostic.recent


def test_buffers_are_bounded_and_empty_whisper_input_is_preserved(tmp_path):
    diagnostic=armed(tmp_path)
    for _ in range(100):diagnostic.receive(b'\x00\x01',False)
    assert len(diagnostic.recent)==64
    diagnostic.begin()
    for _ in range(1300):diagnostic.receive(b'\x00\x01',False)
    recording=diagnostic.end()
    assert len(recording['frames'])==1200
    result=diagnostic.save(recording,SimpleNamespace(audio=b'',fast_text=''),'',
                           'ggml-small.en.bin',1)
    from pathlib import Path
    with wave.open(str(Path(result).parent/'01-whisper-input.wav'),'rb') as processed:
        assert processed.getnframes()==0
