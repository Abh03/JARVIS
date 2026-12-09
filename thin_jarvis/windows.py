from __future__ import annotations
import asyncio, subprocess
from pathlib import Path

class ActionError(RuntimeError): pass
class OutcomeUnknown(ActionError): pass

class WindowsActions:
    def __init__(self):self.media_manager=None
    def volume(self,value=None,mute=None,delta=None):
        import comtypes
        from pycaw.pycaw import AudioUtilities
        comtypes.CoInitialize()
        try:
            endpoint=AudioUtilities.GetSpeakers().EndpointVolume
            if delta is not None:
                if not isinstance(delta,int) or not -100<=delta<=100:raise ActionError('Volume step must be between -100 and 100')
                value=max(0,min(100,round(endpoint.GetMasterVolumeLevelScalar()*100)+delta))
            if value is not None:
                if not 0<=value<=100: raise ActionError('Volume must be 0 through 100')
                endpoint.SetMasterVolumeLevelScalar(value/100,None)
                actual=round(endpoint.GetMasterVolumeLevelScalar()*100)
                if abs(actual-value)>1: raise OutcomeUnknown('Volume readback did not match; not retried')
                return f'Volume is {actual}%.'
            if mute is not None:
                endpoint.SetMute(int(mute),None)
                if bool(endpoint.GetMute())!=mute: raise OutcomeUnknown('Mute readback did not match; not retried')
            return 'Muted.' if endpoint.GetMute() else 'Unmuted.'
        finally: comtypes.CoUninitialize()
    async def media(self,action):
        from winsdk.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
        if self.media_manager is None:self.media_manager=await Manager.request_async()
        s=self.media_manager.get_current_session()
        if not s: raise ActionError('No Windows media session is available')
        info=s.get_playback_info();status=info.playback_status.name.casefold()
        if action=='toggle':
            if status not in {'playing','paused','stopped'}:raise ActionError('Current playback state is unavailable; toggle was not attempted')
            action='pause' if status=='playing' else 'resume'
        desired={'pause':'paused','resume':'playing'}.get(action)
        if desired and status==desired:return 'Media paused.' if action=='pause' else 'Media playing.'
        before=None
        if action in {'next','previous'}:
            old=await s.try_get_media_properties_async();before=(old.title,old.artist)
        functions={'pause':s.try_pause_async,'resume':s.try_play_async,'next':s.try_skip_next_async,'previous':s.try_skip_previous_async}
        operation=functions[action]
        if desired:
            supported=info.controls.is_pause_enabled if action=='pause' else info.controls.is_play_enabled
            if not supported:
                # Like the touchpad's play/pause gesture, but only before dispatch
                # and with a known opposite state. Never toggle after a failed action.
                if info.controls.is_play_pause_toggle_enabled and status in {'playing','paused'}:
                    operation=s.try_toggle_play_pause_async
                else:raise ActionError('The current application does not expose this playback control')
        if not await operation():raise ActionError('The media application declined the command; no alternate action was attempted')
        for _ in range(20):
            await asyncio.sleep(.15)
            if action in {'pause','resume'}:
                status=s.get_playback_info().playback_status.name.casefold()
                if status==('paused' if action=='pause' else 'playing'): return f'Media {"paused" if action=="pause" else "playing"}.'
            else:
                new=await s.try_get_media_properties_async()
                if (new.title,new.artist)!=before: return f'Media changed to {new.title}.'
        raise OutcomeUnknown('Media command was accepted but its outcome was not verified; not retried')
    async def open_app(self,path):
        import psutil
        target=Path(path)
        if not target.is_file(): raise ActionError('Configured application does not exist')
        try: process=subprocess.Popen([str(target)],shell=False)
        except OSError as e: raise ActionError('Application could not be launched') from e
        await asyncio.sleep(.3)
        try:
            running=psutil.Process(process.pid)
            if running.is_running() and Path(running.exe()).resolve()==target.resolve(): return f'Opened {target.name}; process verified.'
        except psutil.Error: pass
        if process.poll()==0:
            return f'Launch requested for {target.name}; its launcher exited successfully.'
        raise OutcomeUnknown('Application launch was attempted; running process was not verified; not retried')
    async def open_project(self,path):
        target=Path(path)
        if not target.is_dir(): raise ActionError('Configured project directory does not exist')
        # Shell COM returns live Explorer locations; inspect them after opening.
        script='''$p=$env:THIN_PROJECT_PATH; $s=New-Object -ComObject Shell.Application; $s.Open($p); for($i=0;$i -lt 20;$i++){Start-Sleep -Milliseconds 150; foreach($w in @($s.Windows())){try{if($w.Document.Folder.Self.Path -eq $p){Write-Output 'verified'; exit 0}}catch{}}}; exit 2'''
        import os
        proc=await asyncio.create_subprocess_exec('powershell.exe','-NoProfile','-NonInteractive','-Command',script,env={**os.environ,'THIN_PROJECT_PATH':str(target)},stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
        out,_=await proc.communicate()
        if proc.returncode==0 and b'verified' in out: return f'Opened project {target.name}; Explorer location verified.'
        raise OutcomeUnknown('Project opening was requested but the Explorer location was not verified; not retried')
