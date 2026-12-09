$ErrorActionPreference = 'Stop'
$root = $PSScriptRoot
$state = Join-Path $root 'state\mobile'
if (-not (Test-Path -LiteralPath (Join-Path $state 'enabled'))) { return }
if (Test-Path -LiteralPath (Join-Path $root 'state\runtime-stop')) { return }
$python = Join-Path $root '.venv\Scripts\python.exe'
& $python -m thin_jarvis.mobile status *> $null
if ($LASTEXITCODE -ne 0) { return } # Fail closed until Tailscale is connected.
$pidfile = Join-Path $state 'bridge.pid'
if (Test-Path -LiteralPath $pidfile) {
    $bridgePid = [int](Get-Content -LiteralPath $pidfile -Raw)
    $bridgeProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$bridgePid" -ErrorAction SilentlyContinue
    if ($bridgeProcess -and $bridgeProcess.Name -eq 'python.exe' -and $bridgeProcess.CommandLine -match '\-m\s+thin_jarvis\.mobile\s+serve') { return }
}
Start-Process -FilePath $python -ArgumentList @('-m','thin_jarvis.mobile','serve') -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $state 'bridge.stdout.log') -RedirectStandardError (Join-Path $state 'bridge.stderr.log') | Out-Null
