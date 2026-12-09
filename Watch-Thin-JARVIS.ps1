$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$state = Join-Path $root 'state'
$mutex = New-Object Threading.Mutex($false, 'Local\ThinJARVISRuntime')
if (-not $mutex.WaitOne(0)) { $mutex.Dispose(); return }
try {
    Remove-Item -LiteralPath (Join-Path $state 'runtime-stop') -ErrorAction SilentlyContinue
    if (-not (Test-Path -LiteralPath (Join-Path $state 'wake-disabled'))) {
        Remove-Item -LiteralPath (Join-Path $state 'voice-stop') -ErrorAction SilentlyContinue
    }
    while (-not (Test-Path -LiteralPath (Join-Path $state 'runtime-stop'))) {
        try {
            & (Join-Path $root 'Start-Thin-JARVIS.ps1') -ServiceOnly *> $null
            & (Join-Path $root 'Start-JARVIS-Mobile.ps1') *> $null
            $voiceEnabled = (& (Join-Path $root '.venv\Scripts\python.exe') -c "from thin_jarvis.config import load; print(int(load()['voice']['enabled']))").Trim()
            if ($voiceEnabled -eq '1' -and -not (Test-Path -LiteralPath (Join-Path $state 'wake-disabled')) -and
                -not (Test-Path -LiteralPath (Join-Path $state 'voice-stop'))) {
                & (Join-Path $root 'Start-Thin-JARVIS-Voice.ps1') -SkipServiceStart *> $null
            }
        } catch {
            Add-Content -LiteralPath (Join-Path $state 'startup.log') -Value ("$(Get-Date -Format o) Startup/readiness failed; retrying in 30 seconds. Type: " + $_.Exception.GetType().Name)
        }
        for ($i=0; $i -lt 30; $i++) {
            if (Test-Path -LiteralPath (Join-Path $state 'runtime-stop')) { break }
            Start-Sleep -Seconds 1
        }
    }
} finally { $mutex.ReleaseMutex(); $mutex.Dispose() }
