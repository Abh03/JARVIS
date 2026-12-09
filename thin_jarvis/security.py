from __future__ import annotations
import os, secrets, subprocess
from pathlib import Path

def secure_directory(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True)
    if os.name == 'nt':
        # No credentials are passed to PowerShell. Replace the DACL, including inherited ACEs.
        script = '''$p=$args[0]; $id=[System.Security.Principal.WindowsIdentity]::GetCurrent().User; $acl=New-Object System.Security.AccessControl.DirectorySecurity; $acl.SetOwner($id); $acl.SetAccessRuleProtection($true,$false); $r=New-Object System.Security.AccessControl.FileSystemAccessRule($id,'FullControl','ContainerInherit,ObjectInherit','None','Allow'); $acl.AddAccessRule($r); [System.IO.Directory]::SetAccessControl($p,$acl)'''
        # Use environment for a literal path without interpolating shell code.
        script=script.replace('$p=$args[0]', '$p=$env:THIN_PRIVATE_DIR')
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],env={**os.environ,'THIN_PRIVATE_DIR':str(path)},check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=subprocess.CREATE_NO_WINDOW)
    else:
        path.chmod(0o700)
    return path

def token(state):
    path=Path(state)/'client-token'
    if not path.exists():
        with path.open('x',encoding='ascii') as f: f.write(secrets.token_urlsafe(48))
        if os.name != 'nt': path.chmod(0o600)
    value=path.read_text(encoding='ascii').strip()
    if len(value)<40: raise ValueError('Invalid local authentication token')
    return value

