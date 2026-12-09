import asyncio
import ctypes
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock
import pytest
from thin_jarvis.router import Router
from thin_jarvis.extended_controls import ExtendedControls,INPUT
from thin_jarvis.windows import ActionError,OutcomeUnknown


@pytest.mark.parametrize('text,expected',[
    ('switch to vs code',('window',('focus','vs code'))),
    ('focus brave',('window',('focus','brave'))),
    ('snap this window left',('window',('snap-left',None))),
    ('snap brave to the right',('window',('snap-right','brave'))),
    ('maximize this window',('window',('maximize',None))),
    ('minimize brave',('window',('minimize','brave'))),
    ('mute brave',('app-audio',('brave','mute',None))),
    ('set brave volume to thirty percent',('app-audio',('brave','volume',30))),
    ('switch to headphones',('audio-output',('switch','headphones'))),
    ('switch to speakers',('audio-output',('switch','speakers'))),
    ('open downloads',('folder','downloads')),('open my screenshots folder',('folder','screenshots')),
    ('new tab',('browser-key','new-tab')),('close tab',('browser-key','close-tab')),
    ('reopen closed tab',('browser-key','reopen-tab')),('refresh this page',('browser-key','refresh')),
    ('go back',('browser-key','back')),('press enter',('keyboard','enter')),
    ('save this file',('keyboard','save')),('undo',('keyboard','undo')),('copy',('keyboard','copy')),('paste',('keyboard','paste')),
    ('find a file named invoice',('file-search','invoice')),('find my résumé',('file-search','résumé')),
    ('which app is using the most cpu',('resources','cpu')),("what's using my ram",('resources','memory')),
    ('turn off the display',('display','off')),('put my laptop to sleep',('power','sleep')),
])
def test_new_grammar(config,memory,text,expected):assert Router(config,memory).route(text)==expected


@pytest.mark.parametrize('text',[
    'focus brave','snap this window left','mute brave','switch to headphones','open downloads',
    'new tab','close tab','press enter','save this file','find my resume','what is using my ram',
    'turn off the display','put my laptop to sleep'])
async def test_commands_never_submit_to_llm(engine,monkeypatch,text):
    sync=Mock(return_value='Local request accepted.')
    for name in ('window','keyboard','app_audio','audio_output','resources','find_files','display'):
        monkeypatch.setattr(engine.router.extended,name,sync)
    async def operation(*args,**kwargs):return sync(*args,**kwargs)
    monkeypatch.setattr(engine.router.windows,'open_project',operation)
    monkeypatch.setattr(engine.router.controls,'power',operation)
    events=[event async for event in engine.run(text,'extended-command')]
    assert events[-1]['status']=='completed',events
    assert events[-1]['llm_calls']==0 and engine.adapter.calls==0
    await engine.close()


def test_keyboard_targets_only_foreground_browser_and_releases_in_reverse(config,monkeypatch):
    user=SimpleNamespace(GetForegroundWindow=Mock(return_value=12),GetAsyncKeyState=Mock(return_value=0),SendInput=Mock(return_value=4))
    monkeypatch.setattr('thin_jarvis.extended_controls.api',lambda:user)
    controls=ExtendedControls(config)
    monkeypatch.setattr(controls,'process_path',lambda *args:Path('C:/Browser/brave.exe'))
    controls.keyboard('close-tab',browser=True)
    count,events,size=user.SendInput.call_args.args
    assert count==4 and size==ctypes.sizeof(INPUT)
    assert [(event.ki.wVk,event.ki.dwFlags) for event in events]==[(0x11,0),(0x57,0),(0x57,2),(0x11,2)]
    monkeypatch.setattr(controls,'process_path',lambda *args:Path('C:/Editor/Code.exe'))
    with pytest.raises(ActionError):controls.keyboard('close-tab',browser=True)
    assert user.SendInput.call_count==1


def test_keyboard_focus_change_and_held_modifiers_send_nothing(config,monkeypatch):
    user=SimpleNamespace(GetForegroundWindow=Mock(side_effect=[12,13]),GetAsyncKeyState=Mock(return_value=0),SendInput=Mock())
    monkeypatch.setattr('thin_jarvis.extended_controls.api',lambda:user)
    controls=ExtendedControls(config);monkeypatch.setattr(controls,'process_path',lambda *args:Path('C:/Editor/Code.exe'))
    with pytest.raises(ActionError):controls.keyboard('save')
    user.SendInput.assert_not_called()
    user.GetForegroundWindow=Mock(return_value=12);user.GetAsyncKeyState=Mock(return_value=0x8000)
    with pytest.raises(ActionError):controls.keyboard('save')
    user.SendInput.assert_not_called()


def test_file_search_is_literal_accent_insensitive_and_skips_dependencies(config,tmp_path):
    root=tmp_path/'files';root.mkdir();(root/'Résumé.pdf').write_text('not read')
    (root/'node_modules').mkdir();(root/'node_modules'/'resume.txt').write_text('not read')
    config['file_search']={'roots':[str(root)]}
    answer=ExtendedControls(config).find_files('resume')
    assert 'Résumé.pdf' in answer and 'resume.txt' not in answer
    with pytest.raises(ActionError):ExtendedControls(config).find_files('../secret')
    assert 'No matching' in ExtendedControls(config).find_files("x'; remove-item *")


def test_output_switch_requires_one_available_device_and_reads_back(config,monkeypatch):
    import comtypes
    from pycaw.pycaw import AudioUtilities
    monkeypatch.setattr(comtypes,'CoInitialize',lambda:None);monkeypatch.setattr(comtypes,'CoUninitialize',lambda:None)
    speaker=SimpleNamespace(id='speaker',FriendlyName='Speakers (Realtek(R) Audio)')
    headphones=SimpleNamespace(id='headphone-device',FriendlyName='Asta Wolf Headphones')
    monkeypatch.setattr(AudioUtilities,'GetAllDevices',lambda **kwargs:[speaker,headphones])
    selected=[]
    monkeypatch.setattr(AudioUtilities,'SetDefaultDevice',lambda ident,**kwargs:selected.append((ident,kwargs['roles'])))
    monkeypatch.setattr(AudioUtilities,'GetSpeakers',lambda:headphones)
    assert 'Asta Wolf' in ExtendedControls(config).audio_output('switch','headphones')
    assert selected[0][0]=='headphone-device' and len(selected[0][1])==3
    monkeypatch.setattr(AudioUtilities,'GetAllDevices',lambda **kwargs:[headphones,SimpleNamespace(id='other',FriendlyName='Other Headphones')])
    with pytest.raises(ActionError):ExtendedControls(config).audio_output('switch','headphones')
    assert len(selected)==1


def test_app_volume_changes_only_matching_process_sessions(config,monkeypatch):
    import comtypes
    from pycaw.pycaw import AudioUtilities
    monkeypatch.setattr(comtypes,'CoInitialize',lambda:None);monkeypatch.setattr(comtypes,'CoUninitialize',lambda:None)
    volume=Mock();volume.GetMasterVolume.return_value=.3;other=Mock()
    sessions=[SimpleNamespace(Process=SimpleNamespace(exe=lambda:config['apps']['brave']),SimpleAudioVolume=volume),
              SimpleNamespace(Process=SimpleNamespace(exe=lambda:config['apps']['word']),SimpleAudioVolume=other)]
    monkeypatch.setattr('thin_jarvis.extended_controls.render_sessions',lambda:sessions)
    ExtendedControls(config).app_audio('brave','volume',30)
    volume.SetMasterVolume.assert_called_once_with(.3,None);other.SetMasterVolume.assert_not_called()
    with pytest.raises(ActionError):ExtendedControls(config).app_audio('brave','volume',101)


async def test_sleep_uses_native_sleep_not_shutdown(config,monkeypatch):
    from thin_jarvis.desktop_controls import DesktopControls
    async def immediate(_):return None
    monkeypatch.setattr('thin_jarvis.desktop_controls.asyncio.sleep',immediate)
    suspend=Mock();run=Mock()
    monkeypatch.setattr('thin_jarvis.extended_controls.suspend_system',suspend)
    monkeypatch.setattr('thin_jarvis.desktop_controls.subprocess.run',run)
    controls=DesktopControls(config)
    assert '30 seconds' in await controls.power('sleep')
    await controls.power_task
    suspend.assert_called_once();run.assert_not_called()


def test_app_audio_enumerates_all_outputs_and_deduplicates(monkeypatch):
    from pycaw.pycaw import AudioUtilities
    from thin_jarvis.extended_controls import render_sessions
    first=SimpleNamespace(InstanceIdentifier='first');second=SimpleNamespace(InstanceIdentifier='second')
    def device(sessions):
        enum=SimpleNamespace(GetCount=lambda:len(sessions),GetSession=lambda index:SimpleNamespace(QueryInterface=lambda iid:sessions[index]))
        return SimpleNamespace(AudioSessionManager=SimpleNamespace(GetSessionEnumerator=lambda:enum))
    monkeypatch.setattr(AudioUtilities,'GetAllDevices',lambda **kwargs:[device([first]),device([first,second])])
    monkeypatch.setattr('pycaw.utils.AudioSession',lambda control:control)
    assert render_sessions()==[first,second]


def test_resource_ranking_excludes_windows_idle_time(config,monkeypatch):
    idle=SimpleNamespace(pid=0,info={'name':'System Idle Process'},cpu_percent=lambda _:90)
    app=SimpleNamespace(pid=12,info={'name':'editor.exe'},cpu_percent=lambda _:10)
    monkeypatch.setattr('psutil.process_iter',lambda attrs:[idle,app])
    monkeypatch.setattr('psutil.cpu_count',lambda:1)
    monkeypatch.setattr('thin_jarvis.extended_controls.time.sleep',lambda _:None)
    answer=ExtendedControls(config).resources('cpu')
    assert 'editor.exe: 10.0' in answer and 'Idle' not in answer
