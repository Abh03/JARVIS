import asyncio
from pathlib import Path
import socket
import aiohttp
from aiohttp.test_utils import TestServer
from thin_jarvis.dashboard import make_dashboard


async def test_stop_listening_local_engine_disables_only_voice(engine):
    events=[event async for event in engine.run('stop listening','disable-wake')]
    assert events[-1]['llm_calls']==0 and engine.adapter.calls==0
    assert (Path(engine.c['service']['state_dir'])/'wake-disabled').exists()
    assert not (Path(engine.c['service']['state_dir'])/'runtime-stop').exists()
    followup=[event async for event in engine.run('time','clock-after-voice-off')]
    assert followup[-1]['status']=='completed'
    await engine.close()


async def test_wake_requires_session_origin_boolean_and_reports_script_failure(config, monkeypatch):
    calls=[]
    class Process:
        async def wait(self):return 1
    async def spawn(*args,**kwargs):
        calls.append(args)
        return Process()
    monkeypatch.setattr(asyncio,'create_subprocess_exec',spawn)
    with socket.socket() as sock:
        sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    app=make_dashboard(config,port,auth='a'*64)
    origin=f'http://127.0.0.1:{port}'
    async with TestServer(app,host='127.0.0.1',port=port):
        async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as client:
            async with client.post(origin+'/api/wake',json={'enabled':False}) as r:assert r.status==401
            async with client.post(origin+'/launch',headers={'Authorization':'Bearer '+'a'*64}) as r:
                code=(await r.json())['url'].split('#unlock=')[1]
            async with client.post(origin+'/api/unlock',json={'code':code},headers={'Origin':origin}) as r:assert r.status==200
            async with client.post(origin+'/api/wake',json={'enabled':False}) as r:assert r.status==403
            for value in ['false',0,None]:
                async with client.post(origin+'/api/wake',json={'enabled':value},headers={'Origin':origin}) as r:assert r.status==400
            assert not calls
            async with client.post(origin+'/api/wake',json={'enabled':False},headers={'Origin':origin}) as r:assert r.status==503
            assert (Path(config['service']['state_dir'])/'wake-disabled').exists()
            assert calls[-1][-1].endswith('Stop-Thin-JARVIS-Voice.ps1')
            async with client.post(origin+'/api/wake',json={'enabled':True},headers={'Origin':origin}) as r:assert r.status==503
            assert calls[-1][-1].endswith('Start-Thin-JARVIS-Voice.ps1')
