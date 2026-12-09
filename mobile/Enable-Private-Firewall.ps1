$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$tailscale = 'C:\Program Files\Tailscale\tailscale.exe'
$tailAddress = (& $tailscale ip -4).Trim()
$parsed = $null
if (-not [Net.IPAddress]::TryParse($tailAddress,[ref]$parsed)) { throw 'Tailscale is not connected.' }
$octets = $parsed.GetAddressBytes()
if ($octets.Length -ne 4 -or $octets[0] -ne 100 -or $octets[1] -lt 64 -or $octets[1] -gt 127) { throw 'Only a Tailscale IPv4 address may be used.' }
$python = (& (Join-Path $root '.venv\Scripts\python.exe') -c 'import sys; print(sys._base_executable)').Trim()
if (-not (Test-Path -LiteralPath $python)) { throw 'The Python runtime is unavailable.' }
$ruleName = 'ThinJARVISMobileTailnet'
Get-NetFirewallRule -Name $ruleName -ErrorAction SilentlyContinue | Remove-NetFirewallRule
New-NetFirewallRule -Name $ruleName -DisplayName 'JARVIS Mobile (Tailscale only)' -Direction Inbound -Action Allow -Profile Any -Protocol TCP -LocalPort 18797 -LocalAddress $tailAddress -RemoteAddress '100.64.0.0/10' -Program $python | Out-Null
Write-Output 'Allowed JARVIS Mobile only on the private Tailscale address, TCP 18797.'
