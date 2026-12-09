import asyncio,json,uuid
from pathlib import Path
import aiohttp
from aiohttp.test_utils import TestServer
from thin_jarvis.service import make_app
from thin_jarvis.client import Client

async def test_authenticated_service_client_and_duplicate_rejection(config,engine):
    app=make_app(config,engine,'a'*64)
    (Path(config['service']['state_dir'])/'client-token').write_text('a'*64)
    async with TestServer(app,host='127.0.0.1',port=config['service']['port']) as server:
        async with aiohttp.ClientSession() as raw:
            async with raw.get(server.make_url('/health')) as r:assert r.status==401
            async with raw.get(server.make_url('/health'),headers={'Authorization':'Bearer '+'a'*64,'Origin':'https://evil.example'}) as r:assert r.status==403
            async with raw.get(server.make_url('/health'),headers={'Authorization':'Bearer '+'a'*64,'Origin':'null'}) as r:assert r.status==403
            async with raw.get(server.make_url('/health'),headers={'Authorization':'Bearer '+'a'*64,'Host':'evil.example'}) as r:assert r.status==403
        async with Client(config) as client:
            ident=str(uuid.uuid4());events=[e async for e in client.ask('What time is it?',ident)]
            assert events[-1]['llm_calls']==0 and engine.adapter.calls==0
            health=await client.request('GET','/health');assert health['service']=='ready'
            await client.request('PUT','/memory',{'key':'alpha','value':'C:/alpha','kind':'project'})
            assert (await client.request('GET','/memory'))[0]['key']=='alpha'
            await client.request('DELETE','/memory',{'key':'alpha'})
            assert await client.request('GET','/memory')==[]
            async with client.session.post(client.url('/ask'),json={'text':'time','request_id':ident}) as r:assert r.status==409
            async with client.session.post(client.url('/ask'),json={'text':'time','channel':'untrusted'}) as r:assert r.status==400
            async with client.session.post(client.url('/ask'),json={'text':'time','confirmed':'true'}) as r:assert r.status==400
            assert (await client.request('POST','/shutdown',{}))['stopping']
