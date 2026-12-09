import asyncio
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from thin_jarvis.desktop_controls import DesktopControls
from thin_jarvis.local_commands import duration
from thin_jarvis.local_timers import LocalTimers
from thin_jarvis.router import Router
from thin_jarvis.speech_capture import LocalSpeech
from thin_jarvis.windows import ActionError, OutcomeUnknown


@pytest.mark.parametrize('text,route,arg', [
    ('lock my screen', 'desktop', 'lock'), ('show desktop', 'desktop', 'show'),
    ('take a screenshot', 'desktop', 'screenshot'), ('volume up', 'volume-step', 10),
    ('volume down by five percent', 'volume-step', -5),
    ('set volume to forty percent', 'volume', 40),
    ('brightness down', 'brightness-step', -10), ('set brightness to 40%', 'brightness', ('set', 40)),
    ('battery status', 'system', 'battery'), ('system info', 'system', 'info'),
    ('cpu usage', 'system', 'cpu'), ('ram usage', 'system', 'memory'),
    ('free disk space', 'system', 'disk'), ('system uptime', 'system', 'uptime'),
    ('set a timer for five minutes', 'timer', ('start', 300)),
    ('start timer for 1 hour and 30 minutes', 'timer', ('start', 5400)),
    ('cancel timer 1', 'timer', ('cancel', '1')), ('cancel all timers', 'timer', ('cancel', 'all')),
    ('restart my laptop', 'power', 'restart'), ('shut down the device', 'power', 'shutdown'),
    ('shutdown the laptop', 'power', 'shutdown'), ('cancel device restart', 'power', 'cancel'),
    ('close the brave application', 'close-app', 'brave'),
    ('open project jarvis', 'vscode', 'jarvis'), ('open cv screening in vs code', 'vscode', 'cv screening'),
    ('open project postureos', 'vscode', 'posture os'),
    ('open project c v screening', 'vscode', 'cv screening'),
    ('please lock my screen!', 'desktop', 'lock'),
])
def test_local_grammar(config, memory, text, route, arg):
    assert Router(config, memory).route(text) == (route, arg)


@pytest.mark.parametrize('text', ['restart', 'shut down', 'shutdown', 'reboot', 'close unknown app',
    'restart my laptop later', 'restart my laptop and open brave', 'close the brave application later'])
async def test_incomplete_sensitive_commands_never_reach_ai(engine, text):
    events = [e async for e in engine.run(text, 'short-command')]
    assert events[-1]['llm_calls'] == 0
    assert engine.adapter.calls == 0
    assert any('No action was taken' in e.get('text', '') for e in events)
    await engine.close()


def test_alias_cannot_manufacture_sensitive_action(config, memory):
    config['aliases']['goodnight'] = 'shut down my laptop'
    config['aliases']['bye brave'] = 'close the brave application'
    router = Router(config, memory)
    assert router.route('goodnight')[0] == 'local-help'
    assert router.route('bye brave')[0] == 'local-help'


@pytest.mark.parametrize('text', ['zero seconds', '25 hours', 'five minutes then restart', '-1 seconds'])
def test_invalid_timer_durations(text):
    with pytest.raises(ValueError): duration(text)


@pytest.mark.parametrize('text', ['lock my screen', 'show desktop', 'take a screenshot', 'volume up',
    'brightness down', 'battery status', 'system info', 'open project jarvis',
    'restart my laptop', 'close the brave application', 'open brave', 'set a timer for five minutes'])
async def test_new_controls_execute_without_ai(engine, monkeypatch, text):
    sync = Mock(return_value='Local request accepted.')
    async def async_control(*args, **kwargs): return sync(*args, **kwargs)
    for name in ('desktop', 'system', 'brightness', 'close_app'):
        monkeypatch.setattr(engine.router.controls, name, sync)
    for name in ('vscode', 'power'): monkeypatch.setattr(engine.router.controls, name, async_control)
    monkeypatch.setattr(engine.router.windows, 'volume', sync)
    monkeypatch.setattr(engine.router.windows, 'open_app', async_control)
    events = [e async for e in engine.run(text, 'new-local-control')]
    assert events[-1]['type'] == 'completion', events
    assert events[-1]['llm_calls'] == 0 and engine.adapter.calls == 0
    await engine.close()


async def test_timers_expire_cancel_and_shutdown_without_alerts(monkeypatch):
    alert = Mock()
    timers = LocalTimers(alert)
    gate = asyncio.Event()
    async def sleep(_): await gate.wait()
    monkeypatch.setattr('thin_jarvis.local_timers.asyncio.sleep', sleep)
    await timers.command('start', 60)
    await timers.command('cancel', 'latest')
    gate.set()
    await timers.close()
    alert.assert_not_called()
    gate.clear()
    await timers.command('start', 1)
    task = timers.entries['2'][1]
    gate.set()
    await task
    alert.assert_called_once_with('2')
    assert not timers.entries
    await timers.command('start', 60)
    await timers.close()
    assert alert.call_count == 1


async def test_power_delays_can_cancel_and_never_force_apps(config, monkeypatch):
    controls = DesktopControls(config)
    gate = asyncio.Event()
    async def sleep(_): await gate.wait()
    monkeypatch.setattr('thin_jarvis.desktop_controls.asyncio.sleep', sleep)
    run = Mock(return_value=SimpleNamespace(returncode=0))
    monkeypatch.setattr('thin_jarvis.desktop_controls.subprocess.run', run)
    assert '30 seconds' in await controls.power('restart')
    run.assert_not_called()
    with pytest.raises(ActionError): await controls.power('shutdown')
    await controls.power('cancel')
    run.assert_not_called()
    await controls.power('shutdown')
    gate.set()
    await controls.power_task
    args = run.call_args.args[0]
    assert args[1:] == ['/s', '/t', '0'] and '/f' not in args
    await controls.close()


def test_brightness_validates_and_handles_unsupported_monitor(config, monkeypatch):
    controls = DesktopControls(config)
    with pytest.raises(ActionError): controls.brightness('set', 101)
    monkeypatch.setattr('thin_jarvis.desktop_controls.powershell', Mock(side_effect=ActionError('unsupported')))
    with pytest.raises(OutcomeUnknown): controls.brightness('set', 40)


def test_battery_absent_and_system_information(config, monkeypatch):
    monkeypatch.setattr('psutil.sensors_battery', lambda: None)
    assert 'No battery' in DesktopControls(config).system('battery')
    assert 'RAM:' in DesktopControls(config).system('info')


def test_screenshot_is_saved_and_readable_without_real_capture(config, monkeypatch):
    from PIL import Image
    destination=Path(config['service']['state_dir'])/'configured screenshots'
    config['controls']['screenshots_dir']=str(destination)
    monkeypatch.setattr('PIL.ImageGrab.grab', lambda **_: Image.new('RGB', (20, 20), 'blue'))
    answer = DesktopControls(config).desktop('screenshot')
    path = Path(answer.split('locally: ', 1)[1])
    assert path.is_file() and path.parent == destination
    with Image.open(path) as image: assert image.size == (20, 20)


async def test_vscode_passes_project_as_one_literal_argument(config, tmp_path, monkeypatch):
    project = tmp_path / 'project with spaces'; project.mkdir()
    config['projects']['literal'] = str(project)
    launch = Mock(return_value=SimpleNamespace(poll=lambda: 0))
    monkeypatch.setattr('thin_jarvis.desktop_controls.subprocess.Popen', launch)
    answer = await DesktopControls(config).vscode('literal')
    assert str(project) in answer
    assert launch.call_args.args[0][1:] == ['--new-window', str(project)]
    assert launch.call_args.kwargs['shell'] is False


def test_project_vocabulary_survives_account_refresh():
    stt = object.__new__(LocalSpeech)
    stt.set_project_names(['posture os', 'cv screening', 'navigation project'])
    stt.set_account_aliases(['work'])
    assert all(n in stt.vocabulary for n in ['posture os', 'cv screening', 'navigation project', 'work'])
    stt.set_account_aliases(['personal'])
    assert 'posture os' in stt.vocabulary and 'personal' in stt.vocabulary


def test_close_only_targets_configured_app_and_preserves_save_prompts(config, monkeypatch):
    api=SimpleNamespace(IsWindowVisible=Mock(return_value=True),
        GetWindowThreadProcessId=Mock(side_effect=lambda hwnd,pid:setattr(pid._obj,'value',42)),
        EnumWindows=Mock(side_effect=lambda callback,arg:callback(123,arg)),
        PostMessageW=Mock(return_value=True))
    monkeypatch.setattr('thin_jarvis.desktop_controls.user32',lambda:api)
    monkeypatch.setattr('psutil.Process',lambda pid:SimpleNamespace(exe=lambda:config['apps']['brave']))
    controls=DesktopControls(config)
    assert 'save prompts' in controls.close_app('brave')
    api.PostMessageW.assert_called_once_with(123,0x0010,0,0)
    with pytest.raises(ActionError): controls.close_app('unknown')
    with pytest.raises(ActionError): controls.close_app('explorer')


def test_volume_steps_read_current_volume_and_clamp(monkeypatch):
    import comtypes
    from pycaw.pycaw import AudioUtilities
    from thin_jarvis.windows import WindowsActions
    endpoint=Mock()
    endpoint.GetMasterVolumeLevelScalar.side_effect=[.95,1.0]
    monkeypatch.setattr(AudioUtilities,'GetSpeakers',lambda:SimpleNamespace(EndpointVolume=endpoint))
    monkeypatch.setattr(comtypes,'CoInitialize',lambda:None)
    monkeypatch.setattr(comtypes,'CoUninitialize',lambda:None)
    assert WindowsActions().volume(delta=10)=='Volume is 100%.'
    endpoint.SetMasterVolumeLevelScalar.assert_called_once_with(1.0,None)
