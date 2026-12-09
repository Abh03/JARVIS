"""Synthetic speech -> loopback mobile bridge -> real JARVIS clock command.

Never records a microphone, sends a Telegram message, or opens a remote listener.
"""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import uuid

import aiohttp
from aiohttp.test_utils import TestServer
from thin_jarvis.config import load
from thin_jarvis.mobile import PORT, make_app


async def main():
    c=load()
    report={'synthetic_audio':True,'microphone_recorded':False,'public_listener':False}
    with tempfile.TemporaryDirectory(prefix='jarvis-mobile-check-') as directory:
        output=Path(directory)/'clock.wav'
        script="""Add-Type -AssemblyName System.Speech
$voice=New-Object System.Speech.Synthesis.SpeechSynthesizer
$format=New-Object System.Speech.AudioFormat.SpeechAudioFormatInfo(16000,[System.Speech.AudioFormat.AudioBitsPerSample]::Sixteen,[System.Speech.AudioFormat.AudioChannel]::Mono)
$voice.SetOutputToWaveFile($env:JARVIS_SYNTHETIC_WAV,$format)
$voice.Speak('What time is it?')
$voice.Dispose()
"""
        subprocess.run(['powershell.exe','-NoProfile','-NonInteractive','-Command',script],
                       env={**os.environ,'JARVIS_SYNTHETIC_WAV':str(output)},check=True,
                       creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        isolated={**c,'service':{**c['service'],'state_dir':str(Path(directory)/'state')}}
        # Keep authentication to the existing core while isolating bridge state/ledger.
        from thin_jarvis.client import Client
        class CoreClient(Client):
            def __init__(self,_):super().__init__(c)
        app=make_app(isolated,'127.0.0.1','s'*64,client_factory=CoreClient,test_loopback=True)
        async with TestServer(app) as server,aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=180)) as session:
            headers={'Authorization':'Bearer '+'s'*64,'Host':f'127.0.0.1:{PORT}',
                     'X-Request-ID':str(uuid.uuid4()),'Content-Type':'audio/wav'}
            async with session.post(server.make_url('/voice'),headers=headers,data=output.read_bytes()) as response:
                result=await response.json()
                report.update(http=response.status,status=result.get('status'),heard=result.get('heard'),reply=result.get('text'))
                assert response.status==200 and result['status']=='completed',report
                assert 'time' in result.get('heard','').lower(),report
    destination=Path(__file__).resolve().parents[1]/'mobile'/'dist'/'pipeline-validation.json'
    destination.write_text(json.dumps(report,indent=2)+'\n')
    print(json.dumps(report,indent=2))


if __name__=='__main__':asyncio.run(main())
