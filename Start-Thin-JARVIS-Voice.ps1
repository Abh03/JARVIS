param([switch]$SkipServiceStart)
$ErrorActionPreference = 'Stop'
$root = 'C:\Abhyudit_Files\JARVIS\thin_jarvis'
$python = Join-Path $root '.venv\Scripts\python.exe'
$statusPath = Join-Path $root 'state\voice-status.json'
$stopPath = Join-Path $root 'state\voice-stop'
Remove-Item -LiteralPath (Join-Path $root 'state\wake-disabled') -ErrorAction SilentlyContinue
if (-not $SkipServiceStart) { & (Join-Path $root 'Start-Thin-JARVIS.ps1') -ServiceOnly }
if (Test-Path -LiteralPath $statusPath) {
    $existing = Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json
    $existingProcess = Get-CimInstance Win32_Process -Filter "ProcessId=$($existing.pid)" -ErrorAction SilentlyContinue
    if ($existingProcess -and $existingProcess.CommandLine -match '(?i)-m thin_jarvis voice' -and $existing.status -ne 'stopped') {
        Write-Output "Thin JARVIS voice is already running (PID $($existing.pid))."; return
    }
}
if (Test-Path -LiteralPath $stopPath) { Remove-Item -LiteralPath $stopPath }
$supervisorPath = Join-Path $root 'state\voice-supervisor.json'
$process = $null
if (Test-Path -LiteralPath $supervisorPath) {
    try {
        $savedSupervisor = Get-Content -LiteralPath $supervisorPath -Raw | ConvertFrom-Json
        $liveSupervisor = Get-CimInstance Win32_Process -Filter "ProcessId=$($savedSupervisor.pid)" -ErrorAction SilentlyContinue
        if ($liveSupervisor -and $liveSupervisor.CommandLine -match '(?i)-m thin_jarvis\.voice_supervisor') { $process = Get-Process -Id $savedSupervisor.pid }
    } catch { }
}
if (-not $process) {
    $process = Start-Process -FilePath $python -ArgumentList @('-m','thin_jarvis.voice_supervisor') -WorkingDirectory $root -WindowStyle Hidden -RedirectStandardOutput (Join-Path $root 'state\supervisor.stdout.log') -RedirectStandardError (Join-Path $root 'state\supervisor.stderr.log') -PassThru
}
for ($i=0; $i -lt 100; $i++) {
    Start-Sleep -Milliseconds 200
    if ($process.HasExited) { throw 'Thin voice exited. Inspect state\voice.stderr.log.' }
    try {
        $supervisor = Get-Content -LiteralPath $supervisorPath -Raw | ConvertFrom-Json
        if ($supervisor.pid -eq $process.Id -and $supervisor.status -eq 'paused_microphone' -and ([DateTimeOffset]::UtcNow - [DateTimeOffset]::Parse($supervisor.timestamp)).TotalSeconds -lt 5) {
            Write-Output 'Thin JARVIS wake listening enabled; auto-paused while another app uses the microphone.'; return
        }
    } catch { }
    if (Test-Path -LiteralPath $statusPath) {
        try { $state = Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json } catch { continue }
        $live = Get-CimInstance Win32_Process -Filter "ProcessId=$($state.pid)" -ErrorAction SilentlyContinue
        if ($live -and $live.CommandLine -match '(?i)-m thin_jarvis voice' -and $state.status -eq 'listening' -and $state.mic_frames -gt 0) {
            Write-Output "Thin JARVIS wake listener is ready (PID $($state.pid), microphone frames received)."; return
        }
    }
}
throw 'Thin voice readiness was not verified; inspect logs before retrying.'
