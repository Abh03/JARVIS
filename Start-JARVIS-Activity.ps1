$ErrorActionPreference = 'Stop'
$root = 'C:\Abhyudit_Files\JARVIS\thin_jarvis'
$python = Join-Path $root '.venv\Scripts\pythonw.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'JARVIS Python environment is missing. See README.md.' }
Start-Process -FilePath $python -ArgumentList @('-m','thin_jarvis.dashboard','--open') -WorkingDirectory $root -WindowStyle Hidden
