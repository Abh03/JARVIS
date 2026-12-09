import asyncio
import os
from pathlib import Path
import subprocess
import sys
from types import SimpleNamespace

from thin_jarvis import __main__ as cli


def test_quiet_probe_handles_disconnected_service_without_stderr(config,monkeypatch,capsys):
    async def disconnected(*args):
        raise ConnectionError('service unavailable')
    monkeypatch.setattr(cli,'load',lambda path:config)
    monkeypatch.setattr(cli,'run',disconnected)
    monkeypatch.setattr(sys,'argv',['thin_jarvis','status','--quiet'])
    assert cli.main()==1
    output=capsys.readouterr()
    assert output.out==output.err==''


async def test_quiet_probe_success_prints_nothing(config,monkeypatch,capsys):
    class Connected:
        def __init__(self,c):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def request(self,*args):return {'service':'ready'}
    monkeypatch.setattr(cli,'Client',Connected)
    assert await cli.run(SimpleNamespace(command='status',quiet=True),config)==0
    assert capsys.readouterr().out==''


def test_windows_powershell_expected_probe_failure_does_not_abort(tmp_path):
    if os.name!='nt':
        import pytest
        pytest.skip('Windows PowerShell regression')
    # A missing config gives a deterministic failed probe without touching production.
    script="""$ErrorActionPreference='Stop'
& $env:JARVIS_PROBE_PYTHON -m thin_jarvis --config $env:JARVIS_PROBE_CONFIG status --quiet *> $null
$probeResult=$LASTEXITCODE
Write-Output "RECOVERY_REACHED:$probeResult"
exit 0
"""
    result=subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],
                          env={**os.environ,'JARVIS_PROBE_PYTHON':sys.executable,
                               'JARVIS_PROBE_CONFIG':str(tmp_path/'missing.toml')},
                          cwd=Path(__file__).resolve().parents[1],capture_output=True,text=True,timeout=30)
    assert result.returncode==0,result.stderr
    assert 'RECOVERY_REACHED:1' in result.stdout
    assert result.stderr==''
