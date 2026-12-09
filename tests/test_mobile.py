import asyncio
import io
import uuid
import wave

import aiohttp
import pytest
from aiohttp.test_utils import TestServer
from thin_jarvis.mobile import Bridge, PORT, KEY, decode_wave, make_app, private_ip
from thin_jarvis.service import make_app as core_app
from thin_jarvis.client import Client


def audio(frames=4000):
    output=io.BytesIO()
    with wave.open(output,'wb') as handle:
        handle.setnchannels(1);handle.setsampwidth(2);handle.setframerate(16000)
        handle.writeframes(b'\0\0'*frames)
    return output.getvalue()


def headers(ident=None):
    return {'Authorization':'Bearer '+'m'*64,'Host':f'127.0.0.1:{PORT}',
            'X-Request-ID':ident or str(uuid.uuid4())}


class FakeClient:
    calls=[]
    events=[{'type':'text','text':'Test reply.'},{'type':'completion','status':'completed'}]
    def __init__(self,c):pass
    async def __aenter__(self):return self
    async def __aexit__(self,*args):pass
    async def request(self,method,path,data=None):
        self.calls.append((method,path,data));return {'service':'ready'}
    async def ask(self,text,**kwargs):
        self.calls.append((text,kwargs))
        for event in self.events:yield event


def test_private_binding_and_audio(config):
    for host in ['0.0.0.0','192.168.1.2','127.0.0.1','8.8.8.8']:
        with pytest.raises(ValueError):make_app(config,host)
    assert private_ip('100.64.0.1') and private_ip('100.127.255.254')
    assert not private_ip('100.128.0.1')
    assert len(decode_wave(audio()))==8000
    for raw in [b'invalid',audio(100),audio(400001),audio()[:-100]]:
        with pytest.raises(ValueError):decode_wave(raw)


async def test_auth_validation_replay_and_voice(config):
    FakeClient.calls=[]
    app=make_app(config,'127.0.0.1','m'*64,FakeClient,lambda pcm:'time',test_loopback=True)
    async with TestServer(app) as server, aiohttp.ClientSession() as session:
        for h,status in [({},403),({'Host':f'127.0.0.1:{PORT}'},401),({**headers(),'Origin':'null'},403),({**headers(),'Host':'evil'},403)]:
            async with session.get(server.make_url('/health'),headers=h) as response:assert response.status==status
        async with session.get(server.make_url('/health'),headers=headers()) as response:
            assert response.status==200 and (await response.json())['computer']=='ready'
        ident=str(uuid.uuid4())
        for index in range(2):
            async with session.post(server.make_url('/voice'),headers={**headers(ident),'Content-Type':'audio/wav'},data=audio()) as response:
                assert response.status==(200 if index==0 else 409)
        command_calls=[item for item in FakeClient.calls if len(item)==2]
        assert command_calls==[('time',{'request_id':ident,'channel':'mobile'})]
        async with session.post(server.make_url('/command'),headers=headers(),json={'text':'time','confirmed':True}) as response:assert response.status==400
        async with session.post(server.make_url('/voice'),headers={**headers(),'Content-Type':'audio/wav'},data=b'bad') as response:assert response.status==400
        async with session.post(server.make_url('/command'),headers={**headers(),'X-Request-ID':'bad'},json={'text':'time'}) as response:assert response.status==400


async def test_bridge_routes_to_real_core_and_mobile_scope(config,engine):
    from pathlib import Path
    (Path(config['service']['state_dir'])/'client-token').write_text('a'*64)
    core=core_app(config,engine,'a'*64)
    async with TestServer(core,host='127.0.0.1',port=config['service']['port']):
        app=make_app(config,'127.0.0.1','m'*64,test_loopback=True)
        async with TestServer(app) as server,aiohttp.ClientSession() as session:
            async with session.post(server.make_url('/command'),headers=headers(),json={'text':'time'}) as response:
                result=await response.json()
                assert response.status==200 and result['status']=='completed' and result['text']
            async with session.post(server.make_url('/command'),headers=headers(),json={'text':'Delete all my documents'}) as response:
                assert (await response.json())['status']=='completed'
            assert engine.adapter.calls==1


async def test_approval_declined_and_persistent_replay(config):
    class ApprovalClient(FakeClient):
        calls=[]
        events=[{'type':'approval','approval_id':'123'}]
    bridge=Bridge(config,ApprovalClient)
    ident=str(uuid.uuid4())
    result=await bridge.execute(ident,text='test')
    assert result['status']=='approval_required'
    assert ('POST','/approve',{'approval_id':'123','accepted':False}) in ApprovalClient.calls
    bridge.db.close()
    restarted=Bridge(config,ApprovalClient)
    from aiohttp import web
    with pytest.raises(web.HTTPConflict):await restarted.execute(ident,text='test')
    restarted.db.close()


async def test_cancel_during_transcription_prevents_dispatch(config):
    import threading
    entered=threading.Event();release=threading.Event()
    def slow(pcm):entered.set();release.wait(5);return 'time'
    class Speech:
        def transcribe(self,pcm):return slow(pcm)
    FakeClient.calls=[]
    bridge=Bridge(config,FakeClient,Speech())
    ident=str(uuid.uuid4());task=asyncio.create_task(bridge.execute(ident,pcm=b'audio'))
    await asyncio.to_thread(entered.wait,5)
    assert await bridge.cancel(ident)
    release.set()
    assert (await task)['status']=='cancelled'
    assert not [item for item in FakeClient.calls if len(item)==2]
    bridge.db.close()


async def test_busy_and_failure_never_replayed(config):
    class Broken(FakeClient):
        async def ask(self,text,**kwargs):
            raise RuntimeError('secret credential must not escape')
            yield
    bridge=Bridge(config,Broken)
    ident=str(uuid.uuid4())
    result=await bridge.execute(ident,text='test')
    assert result['status']=='uncertain' and 'secret' not in result['text']
    from aiohttp import web
    with pytest.raises(web.HTTPConflict):await bridge.execute(ident,text='test')
    async with bridge.lock:
        with pytest.raises(web.HTTPTooManyRequests):await bridge.execute(str(uuid.uuid4()),text='test')
    bridge.db.close()


async def test_credential_rotation_revokes_running_listener(config):
    from pathlib import Path
    from thin_jarvis.mobile import mobile_token
    old=mobile_token(config)
    app=make_app(config,'127.0.0.1',client_factory=FakeClient,test_loopback=True)
    async with TestServer(app) as server,aiohttp.ClientSession() as session:
        for token,expected in [(old,200),('n'*64,200)]:
            if token != old:
                (Path(config['service']['state_dir'])/'mobile'/'phone-token').write_text(token)
                async with session.get(server.make_url('/health'),headers={**headers(),'Authorization':'Bearer '+old}) as response:assert response.status==401
            async with session.get(server.make_url('/health'),headers={**headers(),'Authorization':'Bearer '+token}) as response:assert response.status==expected
