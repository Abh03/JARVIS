import asyncio,copy,socket,uuid
from pathlib import Path
from unittest.mock import AsyncMock
import aiohttp,pytest
from aiohttp.test_utils import TestServer
from thin_jarvis.service import Engine,make_app
from thin_jarvis.memory import Memory
from thin_jarvis.adapters.fake import FakeAdapter
from thin_jarvis.adapters.codex import CodexAdapter
from thin_jarvis.activity import Activity
from thin_jarvis.dashboard import make_dashboard,STORE_KEY

async def ask_engine(engine,text='Explain a binary search',channel='local'):
    return [e async for e in engine.run(text,str(uuid.uuid4()),channel=channel)]

async def test_reset_clears_cached_and_persisted_shared_context_but_keeps_memory(config):
    engine=Engine(config,FakeAdapter());engine.memory.put('owner_preference','Keep answers short')
    await ask_engine(engine);old=engine.sessions['personal']
    engine.memory.save_session('legacy','fake',old)
    engine.memory.save_session('mobile','fake','unrelated-session')
    result=await engine.reset_conversation(old)
    assert result['reset'] and 'personal' not in engine.sessions
    assert engine.memory.session('personal','fake') is None and engine.memory.session('legacy','fake') is None
    assert engine.memory.session('mobile','fake')=='unrelated-session'
    assert engine.memory.get('owner_preference')['value']=='Keep answers short'
    assert (await engine.reset_conversation(old))['already_reset']
    await ask_engine(engine,channel='voice');assert engine.sessions['personal']!=old
    await engine.close()
    # A restarted service cannot load the old session from its durable mappings.
    second=Engine(config,FakeAdapter());await ask_engine(second)
    assert second.sessions['personal']!=old and second.memory.session_is_reset(old)
    await second.close()

async def test_reset_refuses_active_ai_and_unknown_sessions(config):
    engine=Engine(config,FakeAdapter());await ask_engine(engine);old=engine.sessions['personal']
    from aiohttp import web
    async with engine.ai_lock:
        with pytest.raises(web.HTTPConflict):await engine.reset_conversation(old)
    assert engine.sessions['personal']==old and not engine.memory.session_is_reset(old)
    with pytest.raises(web.HTTPNotFound):await engine.reset_conversation('unknown')
    await engine.close()

async def test_deleted_history_from_old_version_is_retired_on_service_start(config):
    state=Path(config['service']['state_dir']);store=Activity(state)
    store.delete_session('previously-deleted');store.close()
    memory=Memory(state/'memory.sqlite3');memory.save_session('personal','fake','previously-deleted');memory.close()
    engine=Engine(config,FakeAdapter())
    assert engine.memory.session('personal','fake') is None and engine.memory.session_is_reset('previously-deleted')
    await ask_engine(engine);assert engine.sessions['personal']!='previously-deleted'
    await engine.close()

async def test_codex_cannot_strict_resume_reset_thread_and_normal_resume_starts_fresh(config,monkeypatch):
    state=Path(config['service']['state_dir']);memory=Memory(state/'memory.sqlite3');memory.reset_session('retired');memory.close()
    adapter=CodexAdapter(config);connect=AsyncMock();monkeypatch.setattr(adapter,'_connect',connect)
    with pytest.raises(ValueError,match='reset'):await adapter.start_session('retired',strict=True)
    assert connect.await_count==0
    calls=[]
    async def rpc(method,params):
        calls.append((method,params));return {'thread':{'id':'new-thread'},'model':'test'}
    monkeypatch.setattr(adapter,'_rpc',rpc)
    assert await adapter.start_session('retired')=='new-thread'
    assert calls[0][0]=='thread/start' and 'threadId' not in calls[0][1]
    await adapter.close()

async def test_dashboard_delete_resets_real_service_before_removing_history(config):
    engine=Engine(config,FakeAdapter());await ask_engine(engine);old=engine.sessions['personal']
    (Path(config['service']['state_dir'])/'client-token').write_text('a'*64)
    service=make_app(config,engine,auth='a'*64)
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    dashboard=make_dashboard(config,port,auth='a'*64);origin=f'http://127.0.0.1:{port}'
    async with TestServer(service,host='127.0.0.1',port=config['service']['port']),TestServer(dashboard,host='127.0.0.1',port=port) as server:
        async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as client:
            async with client.post(server.make_url('/launch'),headers={'Authorization':'Bearer '+'a'*64}) as response:code=(await response.json())['url'].split('#unlock=')[1]
            async with client.post(server.make_url('/api/unlock'),json={'code':code},headers={'Origin':origin}) as response:assert response.status==200
            url=server.make_url('/api/conversations/'+old+'/delete')
            async with client.post(url,json={'confirm':'DELETE'},headers={'Origin':origin}) as response:assert response.status==409
            assert engine.sessions['personal']==old  # An old cached confirmation cannot reset context.
            async with client.post(url,json={'confirm':'RESET_AND_DELETE'},headers={'Origin':origin}) as response:
                result=await response.json();assert response.status==200 and result['context_reset'] and result['deleted']==1
            assert engine.memory.session_is_reset(old) and 'personal' not in engine.sessions
            assert not [r for r in dashboard[STORE_KEY].records() if r.get('session')==old and r.get('kind')=='request']
            await ask_engine(engine,channel='voice');assert engine.sessions['personal']!=old

async def test_no_history_deletion_when_context_reset_unavailable(config,monkeypatch):
    from aiohttp import web
    async def fail(*args):raise web.HTTPServiceUnavailable(text='Reset unavailable')
    monkeypatch.setattr('thin_jarvis.dashboard.reset_provider_conversation',fail)
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    app=make_dashboard(config,port,auth='a'*64);origin=f'http://127.0.0.1:{port}'
    from datetime import datetime,timezone
    app[STORE_KEY].save({'id':'keep','kind':'request','started':datetime.now(timezone.utc).isoformat(),'session':'session','source':'live','input':'kept','events':[]})
    async with TestServer(app,host='127.0.0.1',port=port) as server:
        async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as client:
            async with client.post(server.make_url('/launch'),headers={'Authorization':'Bearer '+'a'*64}) as response:code=(await response.json())['url'].split('#unlock=')[1]
            async with client.post(server.make_url('/api/unlock'),json={'code':code},headers={'Origin':origin}) as response:assert response.status==200
            async with client.post(server.make_url('/api/conversations/session/delete'),json={'confirm':'RESET_AND_DELETE'},headers={'Origin':origin}) as response:assert response.status==503
            assert app[STORE_KEY].get('keep') and not app[STORE_KEY].deleted_sessions()
