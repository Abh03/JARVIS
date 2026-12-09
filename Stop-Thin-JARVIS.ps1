$ErrorActionPreference = 'Stop'
$root = 'C:\Abhyudit_Files\JARVIS\thin_jarvis'
$python = Join-Path $root '.venv\Scripts\python.exe'
[IO.File]::WriteAllText((Join-Path $root 'state\runtime-stop'), 'stop')
& (Join-Path $root 'Stop-Thin-JARVIS-Voice.ps1')
Push-Location -LiteralPath $root
try {
    & $python -m thin_jarvis stop
    if ($LASTEXITCODE -ne 0) { throw 'Authenticated shutdown failed. No other process was stopped.' }
    for ($i=0; $i -lt 40; $i++) {
        Start-Sleep -Milliseconds 200
        & $python -m thin_jarvis status --quiet *> $null
        if ($LASTEXITCODE -ne 0) { Write-Output 'Thin JARVIS stopped.'; return }
    }
    throw 'Shutdown requested; exit is not yet verified. No process was force-killed.'
} finally { Pop-Location }

