$ErrorActionPreference = 'Stop'
$installer = Join-Path $PSScriptRoot 'installers\tailscale-setup-1.104.7-amd64.msi'
if (-not (Test-Path -LiteralPath $installer)) { throw 'The staged Tailscale installer is missing.' }
$signature = Get-AuthenticodeSignature -LiteralPath $installer
if ($signature.Status -ne 'Valid' -or $signature.SignerCertificate.Subject -notmatch 'Tailscale') { throw 'Tailscale publisher signature verification failed.' }
$installProcess = Start-Process -FilePath 'msiexec.exe' -ArgumentList @('/i',('"' + $installer + '"')) -Verb RunAs -PassThru -Wait
if ($installProcess.ExitCode -notin @(0,3010)) { throw "Installation did not complete (code $($installProcess.ExitCode))." }
Write-Output 'Open Tailscale and sign in using the same account you will use on the phone. Then run Pair-JARVIS-Mobile.ps1.'
