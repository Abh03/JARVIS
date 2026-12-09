"""Windows controls with bounded subprocesses and no arbitrary shell commands."""
import asyncio
import ctypes
from ctypes import wintypes
from datetime import datetime
import json
import os
from pathlib import Path
import platform
import subprocess
import time
import uuid

from .windows import ActionError, OutcomeUnknown

def powershell(script, values=None):
    env = {**os.environ, **(values or {})}
    result = subprocess.run(
        ['powershell.exe', '-NoProfile', '-NonInteractive', '-Command', "$ErrorActionPreference='Stop'; " + script],
        env=env, capture_output=True, text=True, timeout=20, creationflags=subprocess.CREATE_NO_WINDOW)
    if result.returncode: raise ActionError('Windows could not complete this control; no automatic retry.')
    return result.stdout.strip()

def user32():
    api = ctypes.WinDLL('user32', use_last_error=True)
    api.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
    api.PostMessageW.restype = wintypes.BOOL
    api.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
    api.IsWindowVisible.argtypes = [wintypes.HWND]
    api.IsWindow.argtypes = [wintypes.HWND]
    return api

class DesktopControls:
    def __init__(self, config):
        self.c = config
        self.power_task = None
        self.power_state = 'No device power action scheduled.'

    def desktop(self, action):
        if action == 'lock':
            if not user32().LockWorkStation(): raise ActionError('Windows declined the screen-lock request.')
            return 'Screen lock requested.'
        if action == 'show':
            # MinimizeAll is one-way; Win+D would toggle and could restore windows.
            powershell('(New-Object -ComObject Shell.Application).MinimizeAll()')
            return 'Show desktop requested.'
        if action == 'screenshot':
            from PIL import ImageGrab, Image
            from .security import secure_directory
            destination = self.c.get('controls', {}).get('screenshots_dir')
            if destination:
                folder = Path(destination)
                # Preserve inherited permissions and OneDrive's folder settings.
                folder.mkdir(parents=True, exist_ok=True)
            else:
                folder = secure_directory(Path(self.c['service']['state_dir']) / 'screenshots')
            path = folder / (datetime.now().strftime('%Y%m%d-%H%M%S-') + uuid.uuid4().hex[:8] + '.png')
            image = ImageGrab.grab(all_screens=True)
            image.save(path)
            with Image.open(path) as saved:
                saved.verify()
            return f'Screenshot saved locally: {path}'
        raise ActionError('Unsupported desktop command.')

    def brightness(self, action, value=None):
        if action not in {'read', 'set', 'step'}: raise ActionError('Unsupported brightness command.')
        if action == 'set' and (not isinstance(value, int) or not 0 <= value <= 100):
            raise ActionError('Brightness must be 0 through 100.')
        script = """
$monitors=@(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness | Where-Object Active)
if(-not $monitors.Count){throw 'No supported monitor'}
$methods=@(Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightnessMethods | Where-Object Active)
$results=@()
foreach($monitor in $monitors){
 $target=[int]$monitor.CurrentBrightness
 if($env:JARVIS_ACTION -ne 'read'){
  if($env:JARVIS_ACTION -eq 'step'){$target=[Math]::Max(0,[Math]::Min(100,$target+[int]$env:JARVIS_VALUE))}else{$target=[int]$env:JARVIS_VALUE}
  $method=$methods | Where-Object InstanceName -eq $monitor.InstanceName
  if(-not $method){throw 'No matching brightness controller'}
  $result=Invoke-CimMethod -InputObject $method -MethodName WmiSetBrightness -Arguments @{Timeout=[uint32]1;Brightness=[byte]$target}
  if($result.ReturnValue -ne 0){throw 'Brightness request declined'}
  Start-Sleep -Milliseconds 150
 }
 $actual=Get-CimInstance -Namespace root/wmi -ClassName WmiMonitorBrightness | Where-Object InstanceName -eq $monitor.InstanceName
 if($env:JARVIS_ACTION -ne 'read' -and [Math]::Abs([int]$actual.CurrentBrightness-$target) -gt 1){throw 'Brightness readback mismatch'}
 $results += [int]$actual.CurrentBrightness
}
ConvertTo-Json -InputObject $results -Compress
"""
        try: values = json.loads(powershell(script, {'JARVIS_ACTION': action, 'JARVIS_VALUE': str(value or 0)}))
        except (ActionError, ValueError) as error:
            raise OutcomeUnknown('Brightness unavailable or not verified. This display may not support Windows brightness control; no retry.') from error
        return 'Brightness: ' + ', '.join(f'{v}%' for v in values) + '.'

    def system(self, kind):
        import psutil
        if kind == 'battery':
            battery = psutil.sensors_battery()
            if battery is None: return 'No battery is reported by Windows.'
            state = 'plugged in' if battery.power_plugged else 'on battery'
            remaining = ''
            if not battery.power_plugged and battery.secsleft >= 0:
                remaining = f', approximately {round(battery.secsleft/60)} minutes remaining'
            return f'Battery {round(battery.percent)}%, {state}{remaining}.'
        if kind == 'cpu': return f'CPU usage: {psutil.cpu_percent(interval=0.25):.0f}%.'
        if kind == 'memory':
            mem = psutil.virtual_memory()
            return f'RAM: {mem.percent:.0f}% used, {mem.available/2**30:.1f} GB available of {mem.total/2**30:.1f} GB.'
        if kind == 'disk':
            disk = psutil.disk_usage(Path(os.environ.get('SystemRoot', 'C:\\Windows')).anchor)
            return f'System drive: {disk.free/2**30:.1f} GB free of {disk.total/2**30:.1f} GB.'
        if kind == 'uptime': return f'System uptime: {(time.time()-psutil.boot_time())/3600:.1f} hours.'
        if kind == 'info':
            return f'{platform.system()} version {platform.version()}, {platform.machine()}, {psutil.cpu_count(logical=True)} logical CPUs. ' + ' '.join(self.system(k) for k in ('cpu', 'memory', 'disk', 'uptime', 'battery'))
        raise ActionError('Unsupported system information request.')

    async def vscode(self, name):
        if name not in self.c['projects']: raise ActionError('Unknown project. Configured names: ' + ', '.join(self.c['projects']))
        path = Path(self.c['projects'][name])
        exe = Path(self.c.get('controls', {}).get('vscode_executable', ''))
        if not path.is_dir(): raise ActionError('Configured project directory does not exist.')
        if not exe.is_file(): raise ActionError('Configure controls.vscode_executable with the full path to Code.exe.')
        process = subprocess.Popen([str(exe), '--new-window', str(path)], shell=False)
        await asyncio.sleep(.4)
        if process.poll() not in {None, 0}: raise ActionError('VS Code declined the project launch.')
        return f'VS Code launch requested for {name}: {path}'

    def close_app(self, name):
        import psutil
        configured = self.c['apps'].get(name)
        if not configured: raise ActionError('Unknown application. Configured names: ' + ', '.join(self.c['apps']))
        target = Path(configured).resolve()
        # Shell/system windows are not application-close targets.
        if target.name.casefold() in {'explorer.exe', 'cmd.exe', 'powershell.exe', 'python.exe', 'pythonw.exe'}:
            raise ActionError('Closing this system application is not supported.')
        api = user32()
        windows = []
        callback_type = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        def visit(hwnd, _):
            if not api.IsWindowVisible(hwnd): return True
            pid = wintypes.DWORD()
            api.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
            try:
                actual=Path(psutil.Process(pid.value).exe()).resolve()
                packaged=(target.name.casefold()=='calc.exe' and actual.name.casefold()=='calculatorapp.exe') or (target.name.casefold()=='notepad.exe' and actual.name.casefold()=='notepad.exe')
                if actual == target or packaged: windows.append(hwnd)
            except (psutil.Error, OSError): pass
            return True
        callback = callback_type(visit)
        api.EnumWindows.argtypes = [callback_type, wintypes.LPARAM]
        if not api.EnumWindows(callback, 0): raise ActionError('Could not enumerate application windows.')
        if not windows: return f'No visible windows found for {name}.'
        for hwnd in windows:
            if not api.PostMessageW(hwnd, 0x0010, 0, 0):
                raise OutcomeUnknown('Some close requests may have been sent; no retry.')
        return f'Close requested for {len(windows)} {name} window(s). Any save prompts remain for you to answer.'

    @staticmethod
    def timer_alert(ident):
        import winsound
        for _ in range(3): winsound.Beep(880, 400)
        # Offline speech only: timer completion never calls an LLM or cloud TTS.
        powershell('$speaker=New-Object -ComObject SAPI.SpVoice; [void]$speaker.Speak("Timer " + $env:JARVIS_TIMER + " finished.")', {'JARVIS_TIMER': str(ident)})

    async def power(self, action):
        if action == 'status': return self.power_state
        if action == 'cancel':
            if not self.power_task or self.power_task.done(): return 'No pending device power action.'
            self.power_task.cancel()
            await asyncio.gather(self.power_task, return_exceptions=True)
            self.power_state = 'Pending device power action cancelled.'
            return self.power_state
        if action not in {'restart', 'shutdown','sleep'}: raise ActionError('Unsupported power action.')
        if self.power_task and not self.power_task.done(): raise ActionError('A device power action is already pending. Cancel it first.')
        self.power_state = f'Device {action} scheduled in 30 seconds. Say cancel device {action}. Keep me running until then.'
        self.power_task = asyncio.create_task(self._power_after_delay(action))
        return self.power_state

    async def _power_after_delay(self, action):
        await asyncio.sleep(30)
        # /t > 0 implies /f in shutdown.exe. Delay here, then use /t 0 without /f,
        # allowing Windows applications to block shutdown for unsaved work.
        try:
            if action=='sleep':
                from .extended_controls import suspend_system
                await asyncio.to_thread(suspend_system)
                self.power_state='Windows sleep request completed.'
                return
            result = await asyncio.to_thread(subprocess.run,
                [str(Path(os.environ.get('SystemRoot', 'C:\\Windows')) / 'System32' / 'shutdown.exe'),
                 '/r' if action == 'restart' else '/s', '/t', '0'],
                capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
            self.power_state = f'Windows {action} requested.' if result.returncode == 0 else f'Windows declined the {action} request.'
        except Exception:
            self.power_state = f'Device {action} outcome unknown; no retry.'

    async def close(self):
        if self.power_task and not self.power_task.done():
            self.power_task.cancel()
            await asyncio.gather(self.power_task, return_exceptions=True)
