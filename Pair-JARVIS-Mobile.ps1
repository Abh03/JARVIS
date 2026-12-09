$ErrorActionPreference = 'Stop'
Push-Location -LiteralPath $PSScriptRoot
try {
    $tailscale = 'C:\Program Files\Tailscale\tailscale.exe'
    if (-not (Test-Path -LiteralPath $tailscale)) { throw 'Install Tailscale first using mobile\Install-Tailscale.ps1, then sign in on the PC and phone.' }
    $python = Join-Path $PSScriptRoot '.venv\Scripts\python.exe'
    $connectionStatus = & $python -m thin_jarvis.mobile status 2>&1
    if ($LASTEXITCODE -ne 0) { throw 'Tailscale is not connected on this laptop. Open Tailscale, sign in with the same account as your phone, then try pairing again.' }
    & (Join-Path $PSScriptRoot '.venv\Scripts\python.exe') -m thin_jarvis.mobile pair
    if ($LASTEXITCODE -ne 0) { throw 'Connect Tailscale before pairing.' }
    $firewallScript = Join-Path $PSScriptRoot 'mobile\Enable-Private-Firewall.ps1'
    $firewallProcess = Start-Process -FilePath 'powershell.exe' -ArgumentList @('-NoProfile','-ExecutionPolicy','Bypass','-File',('"' + $firewallScript + '"')) -Verb RunAs -Wait -PassThru
    if ($firewallProcess.ExitCode -ne 0) { throw 'The private firewall rule was not created. Pairing has been saved; run this script again after resolving the firewall setup.' }
    Remove-Item -LiteralPath (Join-Path $PSScriptRoot 'state\runtime-stop') -ErrorAction SilentlyContinue
    & (Join-Path $PSScriptRoot 'Start-Thin-JARVIS.ps1') -ServiceOnly
    & (Join-Path $PSScriptRoot 'Start-JARVIS-Mobile.ps1')
    Write-Output 'Save these two values in JARVIS Mobile on your phone, then tap Test computer connection.'
    Write-Output 'The token grants access to your computer assistant. Keep it private.'
} catch {
    Write-Host ''
    Write-Host $_.Exception.Message -ForegroundColor Red
} finally {
    Pop-Location
    Write-Host ''
    Read-Host 'Press Enter to close' | Out-Null
}
