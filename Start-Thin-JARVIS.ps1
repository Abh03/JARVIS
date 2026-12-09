param([switch]$ServiceOnly)
$ErrorActionPreference = 'Stop'
$root = 'C:\Abhyudit_Files\JARVIS\thin_jarvis'
$python = Join-Path $root '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $python)) { throw 'Install the virtual environment first; see README.' }
Push-Location -LiteralPath $root
try {
    & $python -m thin_jarvis status --quiet *> $null
    if ($LASTEXITCODE -eq 0) { Write-Output 'Thin JARVIS service is already running.' }
    else {
        & $python -m thin_jarvis doctor *> $null
        if ($LASTEXITCODE -ne 0) { throw 'Doctor failed.' }
        $process = Start-Process -FilePath $python -ArgumentList @('-m','thin_jarvis','serve') -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $root 'state\service.stdout.log') -RedirectStandardError (Join-Path $root 'state\service.stderr.log') -PassThru
        $ready = $false
        for ($i=0; $i -lt 30; $i++) {
            Start-Sleep -Milliseconds 300
            & $python -m thin_jarvis status --quiet *> $null
            if ($LASTEXITCODE -eq 0) { $ready = $true; break }
            if ($process.HasExited) { throw 'Service exited; inspect state\service.stderr.log.' }
        }
        if (-not $ready) { throw 'Service readiness was not verified; inspect logs before retrying.' }
        Write-Output 'Thin JARVIS service is ready.'
    }
    if (-not $ServiceOnly) {
        $voiceEnabled = (& $python -c "from thin_jarvis.config import load; print(int(load()['voice']['enabled']))").Trim()
        if ($voiceEnabled -eq '1' -and -not (Test-Path -LiteralPath (Join-Path $root 'state\wake-disabled'))) { & (Join-Path $root 'Start-Thin-JARVIS-Voice.ps1') -SkipServiceStart }
    }
} finally { Pop-Location }
