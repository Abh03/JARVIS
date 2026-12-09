import json,socket,sqlite3
from datetime import datetime,timezone,timedelta
import aiohttp
from aiohttp.test_utils import TestServer
from thin_jarvis.activity import Activity
from thin_jarvis.conversations import chats,chat_page
from thin_jarvis.dashboard import make_dashboard,STORE_KEY
from thin_jarvis.history import tracked_sessions


def turn(ident,session,minute,text):
    return {'id':ident,'session':session,'kind':'request','channel':'voice' if session=='voice-session' else 'local',
            'started':(datetime.now(timezone.utc)-timedelta(minutes=minute)).isoformat(),'status':'completed',
            'input':text,'response':'Answer to '+text,'model':'reported-model','source':'live','events':[]}


def test_sessions_do_not_merge_channels_or_guess_unknown_sessions():
    records=[turn('a','voice-session',3,'first voice message'),turn('b','text-session',2,'first text message'),turn('c','voice-session',1,'second voice message'),
             {'id':'old','kind':'request','started':datetime.now(timezone.utc).isoformat(),'input':'older timing entry'}]
    summaries=chats(records,[('voice','voice-session')])
    assert len(summaries)==2 and summaries[0]['id']=='voice-session' and summaries[0]['current']
    assert summaries[0]['turn_count']==2 and summaries[0]['channels']==['voice']
    assert [t['id'] for t in chat_page(records,'voice-session')['turns']]==['a','c']
    page=chat_page(records,'voice-session',limit=1)
    assert page['turns'][0]['id']=='c' and page['next_before']=='c'
    assert chat_page(records,'voice-session',before='c',limit=1)['turns'][0]['id']=='a'
    assert chats([], [('voice','empty')])[0]['turn_count']==0

def test_personal_session_is_visible_as_both_voice_and_text():
    summaries=chats([turn('a','shared-session',1,'hello')],[('personal','shared-session')])
    assert summaries[0]['channels']==['local','voice']
    assert summaries[0]['current'] and summaries[0]['turn_count']==1


def test_historical_session_ids_remain_known_when_current_channel_changes(tmp_path):
    store=Activity(tmp_path);store.save(turn('a','older-session',2,'old question'))
    db=sqlite3.connect(tmp_path/'memory.sqlite3');db.execute('CREATE TABLE sessions(channel,provider,session)')
    db.execute('INSERT INTO sessions VALUES(?,?,?)',('voice','codex','new-session'));db.commit();db.close()
    assert set(tracked_sessions(store))=={('local','older-session'),('voice','new-session')}
    store.delete('a')
    assert ('local','older-session') in tracked_sessions(store)
    store.close()


async def test_authenticated_chat_list_detail_search_pagination_and_scoped_export(config):
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    app=make_dashboard(config,port,auth='a'*64);origin=f'http://127.0.0.1:{port}'
    for r in [turn('a','voice-session',3,'voice question'),turn('b','text-session',2,'text question'),turn('c','voice-session',1,'follow-up question')]:app[STORE_KEY].save(r)
    async with TestServer(app,host='127.0.0.1',port=port) as server:
        async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as client:
            async with client.get(server.make_url('/api/conversations')) as response:assert response.status==401
            async with client.post(server.make_url('/launch'),headers={'Authorization':'Bearer '+'a'*64}) as response:code=(await response.json())['url'].split('#unlock=')[1]
            async with client.post(server.make_url('/api/unlock'),json={'code':code},headers={'Origin':origin}) as response:assert response.status==200
            async with client.get(server.make_url('/api/conversations')) as response:
                data=await response.json();assert {s['id'] for s in data['sessions']}=={'voice-session','text-session'}
            async with client.get(server.make_url('/api/conversations?q=follow-up')) as response:
                assert [s['id'] for s in (await response.json())['sessions']]==['voice-session']
            async with client.get(server.make_url('/api/conversations?channel=local')) as response:
                assert [s['id'] for s in (await response.json())['sessions']]==['text-session']
            async with client.get(server.make_url('/api/conversations/voice-session?limit=1')) as response:
                data=await response.json();assert [t['id'] for t in data['turns']]==['c'] and data['next_before']=='c'
            async with client.get(server.make_url('/api/conversations/voice-session?before=c')) as response:
                assert [t['id'] for t in (await response.json())['turns']]==['a']
            async with client.get(server.make_url('/api/conversations/not-a-session')) as response:assert response.status==404
            async with client.get(server.make_url('/api/export?session=voice-session')) as response:
                assert {t['id'] for t in (await response.json())['records']}=={'a','c'}
            async with client.get(server.make_url('/chats.js')) as response:assert response.status==200
import pytest


def test_delete_entire_session_preserves_other_chats_and_blocks_reimport(tmp_path):
    store=Activity(tmp_path);other_connection=Activity(tmp_path)
    first=turn('delete-a','voice-session',3,'old voice question');first['turn_id']='provider-turn'
    second=turn('delete-b','voice-session',2,'old follow-up')
    alias={**first,'id':'codex:provider-turn','source':'Codex history'}
    unrelated=turn('keep','text-session',1,'keep this')
    for record in (first,second,alias,unrelated):store.save(record)
    assert store.delete_session('voice-session')==3
    assert [r['id'] for r in store.records()]==['keep']
    assert store.get('delete-a') is None
    # An already-open journal connection also respects the deletion marker.
    other_connection.save(second)
    store.save(alias)
    store.save({**turn('unseen-import','voice-session',-1,'provider history must not return'),'source':'Codex history'})
    assert [r['id'] for r in store.records()]==['keep']
    assert [s['id'] for s in chats(store.records(),[('voice','voice-session')],store.deleted_sessions())]==['text-session']
    assert store.db.execute('SELECT 1 FROM deleted WHERE id=?',('codex:provider-turn',)).fetchone()
    # The same provider context can continue, but only fresh live history appears.
    fresh=turn('fresh','voice-session',-1,'new request after deletion')
    store.save(fresh)
    summary=next(s for s in chats(store.records(),[('voice','voice-session')],store.deleted_sessions()) if s['id']=='voice-session')
    assert summary['turn_count']==1 and summary['title']=='new request after deletion' and summary['current']
    assert [t['id'] for t in chat_page(store.records(),'voice-session')['turns']]==['fresh']
    store.close();other_connection.close()


def test_session_deletion_is_atomic_on_failure(tmp_path,monkeypatch):
    store=Activity(tmp_path);store.save(turn('keep-on-failure','voice-session',1,'original'))
    def fail(ids):raise RuntimeError('fixture write failure')
    monkeypatch.setattr(store,'_delete_ids',fail)
    with pytest.raises(RuntimeError):store.delete_session('voice-session')
    assert store.get('keep-on-failure') and not store.deleted_sessions()
    store.close()


async def test_delete_session_api_requires_auth_confirmation_and_hides_empty_current(config,monkeypatch):
    async def reset(c,session):return {'reset':True,'session':session}
    monkeypatch.setattr('thin_jarvis.dashboard.reset_provider_conversation',reset)
    monkeypatch.setattr('thin_jarvis.dashboard.mapped_sessions',lambda store:[('voice','voice-session')])
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    app=make_dashboard(config,port,auth='a'*64);origin=f'http://127.0.0.1:{port}'
    for r in [turn('voice-delete','voice-session',2,'voice'),turn('text-keep','text-session',1,'text')]:app[STORE_KEY].save(r)
    async with TestServer(app,host='127.0.0.1',port=port) as server:
        async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as client:
            endpoint=server.make_url('/api/conversations/voice-session/delete')
            async with client.post(endpoint,json={'confirm':'RESET_AND_DELETE'},headers={'Origin':origin}) as response:assert response.status==401
            async with client.post(server.make_url('/launch'),headers={'Authorization':'Bearer '+'a'*64}) as response:code=(await response.json())['url'].split('#unlock=')[1]
            async with client.post(server.make_url('/api/unlock'),json={'code':code},headers={'Origin':origin}) as response:assert response.status==200
            async with client.post(endpoint,json={'confirm':'RESET_AND_DELETE'},headers={'Origin':'https://evil.example'}) as response:assert response.status==403
            async with client.post(endpoint,json={'confirm':'RESET_AND_DELETE'}) as response:assert response.status==403
            async with client.post(endpoint,json={'confirm':'NO'},headers={'Origin':origin}) as response:assert response.status==400
            assert app[STORE_KEY].get('voice-delete')
            async with client.post(endpoint,json={'confirm':'RESET_AND_DELETE'},headers={'Origin':origin}) as response:
                result=await response.json();assert response.status==200 and result['deleted']==1 and result['context_reset'] is True
            async with client.get(server.make_url('/api/conversations')) as response:
                assert [r['id'] for r in (await response.json())['sessions']]==['text-session']
            async with client.get(server.make_url('/api/conversations/voice-session')) as response:assert response.status==404
            async with client.get(server.make_url('/api/export?session=voice-session')) as response:assert (await response.json())['records']==[]
            async with client.get(server.make_url('/api/activity/voice-delete')) as response:assert response.status==404
            assert app[STORE_KEY].get('text-keep')
            async with client.post(endpoint,json={'confirm':'RESET_AND_DELETE'},headers={'Origin':origin}) as response:assert response.status==404


async def test_current_session_cannot_be_deleted_during_active_request(config,monkeypatch):
    monkeypatch.setattr('thin_jarvis.dashboard.mapped_sessions',lambda store:[('voice','voice-session')])
    class ActiveClient:
        def __init__(self,*args):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def request(self,*args):return {'service':'ready','active_requests':['active-request']}
    monkeypatch.setattr('thin_jarvis.dashboard.Client',ActiveClient)
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    app=make_dashboard(config,port,auth='a'*64);origin=f'http://127.0.0.1:{port}'
    app[STORE_KEY].save(turn('active-request','voice-session',0,'in progress'))
    async with TestServer(app,host='127.0.0.1',port=port) as server:
        async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as client:
            async with client.post(server.make_url('/launch'),headers={'Authorization':'Bearer '+'a'*64}) as response:code=(await response.json())['url'].split('#unlock=')[1]
            async with client.post(server.make_url('/api/unlock'),json={'code':code},headers={'Origin':origin}) as response:assert response.status==200
            async with client.post(server.make_url('/api/conversations/voice-session/delete'),json={'confirm':'RESET_AND_DELETE'},headers={'Origin':origin}) as response:
                assert response.status==409 and 'finish' in await response.text()
            assert app[STORE_KEY].get('active-request') and not app[STORE_KEY].deleted_sessions()
