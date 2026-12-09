from collections import deque
import queue
import threading
from types import SimpleNamespace
from unittest.mock import Mock
import numpy as np
import pytest
from thin_jarvis.wake_handoff import WakePacket,capture_handoff,packet_from_result,without_wake_word
from thin_jarvis.speech_capture import FRAME_SAMPLES

VOICE=np.full(FRAME_SAMPLES,2000,dtype='<i2').tobytes()
COMMAND=np.full(FRAME_SAMPLES,3500,dtype='<i2').tobytes()
SILENCE=bytes(FRAME_SAMPLES*2)

def microphone(frames):
    pending=queue.Queue()
    for frame in frames:pending.put(frame)
    return SimpleNamespace(wake=pending,discard_commands=Mock(),discard_wake=Mock())


def test_bare_wake_greeting_threshold_is_half_second_not_command_silence():
    mic=microphone([SILENCE]*30)
    packet=WakePacket(VOICE*10,.32)
    assert capture_handoff(packet,mic,threading.Event()) is None
    assert mic.wake.qsize()==14  # 16 x 32 ms = .512 s, within one audio frame.


@pytest.mark.parametrize('gap',[0,5,9])
def test_inline_command_before_half_second_keeps_audio_and_skips_greeting(gap):
    mic=microphone([SILENCE]*gap+[COMMAND]*22+[SILENCE]*30)
    capture=capture_handoff(WakePacket(VOICE*10,.32),mic,threading.Event())
    assert capture is not None and VOICE*10 in capture.audio and COMMAND*22 in capture.audio
    mic.discard_commands.assert_called_once();mic.discard_wake.assert_called_once()


def test_command_after_half_second_leaves_command_for_normal_capture():
    mic=microphone([SILENCE]*20+[COMMAND]*22)
    assert capture_handoff(WakePacket(VOICE*10,.32),mic,threading.Event()) is None
    assert mic.wake.qsize()==26


def test_packet_trims_old_standby_audio_without_cutting_wake_word():
    frames=deque([SILENCE]*10+[VOICE]*10)
    result={'partial':'jarvis','partial_result':[{'word':'jarvis','start':.32,'end':.64}]}
    packet=packet_from_result(frames,sum(map(len,frames)),result)
    assert VOICE*10 in packet.audio and .41<=packet.wake_end<=.43


def test_only_leading_wake_word_is_removed():
    assert without_wake_word('Jarvis, open project jarvis')=='open project jarvis'
    assert without_wake_word('Thank you Jarvis')=='Thank you Jarvis'
    assert without_wake_word('set volume to forty percent')=='set volume to forty percent'


def test_unstable_partial_wakes_without_waiting_for_stable_word_timestamps():
    frames=deque([VOICE]*4+[SILENCE]*8+[COMMAND]*6)
    packet=packet_from_result(frames,sum(map(len,frames)),{'partial':'jarvis'})
    assert packet is not None and packet.wake_end is None
    assert COMMAND*6 in packet.audio and VOICE*4 not in packet.audio
