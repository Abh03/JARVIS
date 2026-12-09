$ErrorActionPreference = 'Stop'
$root = 'C:\Abhyudit_Files\JARVIS\thin_jarvis'
$statusPath = Join-Path $root 'state\voice-status.json'
[IO.File]::WriteAllText((Join-Path $root 'state\voice-stop'), 'stop')
if (-not (Test-Path -LiteralPath $statusPath)) { Write-Output 'Thin JARVIS voice is not running.'; return }
$state = Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json
$process = Get-CimInstance Win32_Process -Filter "ProcessId=$($state.pid)" -ErrorAction SilentlyContinue
if (-not $process -or $process.CommandLine -notmatch '(?i)-m thin_jarvis voice') { Write-Output 'Thin JARVIS voice is not running.'; return }
for ($i=0; $i -lt 60; $i++) {
    Start-Sleep -Milliseconds 200
    if (-not (Get-Process -Id $state.pid -ErrorAction SilentlyContinue)) { Write-Output 'Thin JARVIS voice stopped.'; return }
}
throw 'Voice stop was requested, but exit is not yet verified. No unrelated process was stopped.'
