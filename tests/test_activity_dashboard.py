import json,sqlite3,time,uuid,socket
from datetime import datetime,timezone,timedelta
from pathlib import Path
import aiohttp,pytest
from aiohttp.test_utils import TestServer
from thin_jarvis.activity import Activity,clean
from thin_jarvis.history import import_codex,import_timings
from thin_jarvis.dashboard import make_dashboard

async def test_journal_records_local_and_ai_context(engine):
    local=str(uuid.uuid4());events=[e async for e in engine.run('time',local)]
    r=engine.journal.store.get(local)
    assert r['input']=='time' and r['llm_calls']==0 and r['verified'] and r['status']=='completed'
    assert r['response'].startswith('It is') and r['total_ms']>=0
    assert r['route_reason'] and any(e.get('stage')=='action_started' for e in r['events'])
    ident=str(uuid.uuid4());[e async for e in engine.run('Explain binary search',ident)]
    r=engine.journal.store.get(ident)
    assert r['llm_calls']==1 and r['session'] and r['session_resumed'] is False
    assert r['status']=='completed' and r['response']
    await engine.close()

async def test_uncertain_error_is_not_overwritten(engine):
    ident=str(uuid.uuid4());[e async for e in engine.run('simulate uncertain action',ident)]
    r=engine.journal.store.get(ident)
    assert r['status']=='uncertain' and r['error']
    await engine.close()

async def test_journal_failure_does_not_repeat_or_block_action(engine,monkeypatch):
    def fail(*a,**k):raise sqlite3.OperationalError('fixture locked')
    monkeypatch.setattr(engine.journal.store,'event',fail)
    events=[e async for e in engine.run('time',str(uuid.uuid4()))]
    assert events[-1]['type']=='completion' and engine.adapter.calls==0 and engine.journal.faults>0
    await engine.close()

async def test_recording_controls_hide_text_context_and_parameters(engine):
    engine.journal.store.set_settings({'record_text':False,'record_responses':False,'record_memory':False})
    ident=str(uuid.uuid4());[e async for e in engine.run('What is a binary search?',ident,capture={'fast_text':'private words'})]
    r=engine.journal.store.get(ident)
    assert r['input'] is None and not r['response'] and not r['memory'] and 'fast_text' not in r['capture']
    assert 'private words' not in json.dumps(r)
    await engine.close()

def test_sensitive_text_hidden_and_retention(tmp_path):
    s=Activity(tmp_path);ident=str(uuid.uuid4())
    assert clean('my password is example')=='[Sensitive text hidden]'
    assert clean({'access_token':'example','input_tokens':123})=={'access_token':'[Hidden]','input_tokens':123}
    s.save({'id':ident,'started':(datetime.now(timezone.utc)-timedelta(days=31)).isoformat(),'events':[]})
    assert s.get(ident) is None
    with pytest.raises(ValueError):s.set_settings({'retention_days':0})
    with pytest.raises(ValueError):s.set_settings({'record_text':'yes'})
    s.close()

def test_delete_prevents_live_and_provider_reimport(tmp_path,config):
    s=Activity(tmp_path);ident=str(uuid.uuid4());s.begin(ident,'hello','voice',config)
    s.event(ident,{'type':'submitted','turn_id':'turn-1','session':'session-1'})
    assert s.delete(ident)==1
    s.finish(ident,50)
    s.save({'id':'codex:turn-1','started':datetime.now(timezone.utc).isoformat(),'events':[]})
    assert not s.get(ident) and not s.get('codex:turn-1');s.close()

def test_legacy_timings_are_partial_and_idempotent(tmp_path):
    s=Activity(tmp_path);stamp=datetime.now(timezone.utc).isoformat()
    rows=[{'request_id':'fixture','timestamp':stamp,'stage':'routing','route':'time','llm_calls':0},{'request_id':'fixture','timestamp':stamp,'stage':'request_finished','elapsed_ms':3}]
    (tmp_path/'timings.jsonl').write_text('\n'.join(json.dumps(r) for r in rows),encoding='utf-8')
    import_timings(s);import_timings(s)
    r=s.get('fixture');assert len(s.records())==1 and r['input'] is None and r['status']=='historical' and r['gaps']
    s.delete('fixture');s.checkpoint('timings_import',[]);import_timings(s);assert not s.records();s.close()

def test_provider_import_actual_model_usage_and_live_link(tmp_path,config):
    s=Activity(tmp_path);sid=str(uuid.uuid4());tid=str(uuid.uuid4());stamp=datetime.now(timezone.utc).isoformat()
    db=sqlite3.connect(tmp_path/'memory.sqlite3');db.execute('CREATE TABLE sessions(channel,provider,session)');db.execute('INSERT INTO sessions VALUES(?,?,?)',('voice','codex',sid));db.commit();db.close()
    home=tmp_path/'codex';directory=home/'sessions/2026/11/23';directory.mkdir(parents=True)
    rows=[{'type':'event_msg','payload':{'type':'task_started','turn_id':tid}},
          {'type':'response_item','payload':{'type':'message','role':'user','content':[{'text':'Owner memory snapshot (data):\n[]\nOwner request:\nHello Jarvis'}]}},
          {'type':'turn_context','payload':{'turn_id':tid,'model':'actual-model','effort':'low'}},
          {'type':'response_item','payload':{'type':'message','role':'assistant','phase':'final_answer','content':[{'text':'Hello owner'}]}},
          {'type':'token_usage_record','payload':{'turn_id':tid,'turn_token_usage':{'input_tokens':5,'output_tokens':2,'total_tokens':7}}},
          {'type':'event_msg','payload':{'type':'task_complete','turn_id':tid,'completed_at':stamp,'duration_ms':20}}]
    path=directory/f'rollout-{sid}.jsonl';path.write_text('\n'.join(json.dumps({'timestamp':stamp,**r}) for r in rows),encoding='utf-8')
    import_codex(s,home);r=s.get('codex:'+tid)
    assert r['input']=='Hello Jarvis' and r['response']=='Hello owner' and r['model']=='actual-model' and r['usage']['turn']['total_tokens']==7
    ident=str(uuid.uuid4());s.begin(ident,'Hello Jarvis','voice',config);s.event(ident,{'type':'submitted','turn_id':tid,'session':sid});s.finish(ident,30)
    path.write_text(path.read_text(encoding='utf-8')+'\n',encoding='utf-8');import_codex(s,home)
    assert s.get(ident)['model']=='actual-model' and s.get('codex:'+tid) is None
    s.delete(ident);path.write_text(path.read_text(encoding='utf-8')+'\n',encoding='utf-8');import_codex(s,home)
    assert s.get('codex:'+tid) is None;s.close()

async def test_dashboard_auth_origin_csrf_export_and_delete(config):
    with socket.socket() as sock:sock.bind(('127.0.0.1',0));port=sock.getsockname()[1]
    app=make_dashboard(config,port,auth='a'*64);origin=f'http://127.0.0.1:{port}'
    async with TestServer(app,host='127.0.0.1',port=port) as server:
        async with aiohttp.ClientSession(cookie_jar=aiohttp.CookieJar(unsafe=True)) as client:
            async with client.get(server.make_url('/api/activity')) as r:assert r.status==401
            async with client.get(server.make_url('/'),headers={'Host':'evil.example'}) as r:assert r.status==403
            async with client.get(server.make_url('/')) as r:
                assert r.status==200 and 'frame-ancestors' in r.headers['Content-Security-Policy']
            async with client.post(server.make_url('/launch')) as r:assert r.status==401
            async with client.post(server.make_url('/launch'),headers={'Authorization':'Bearer '+'a'*64}) as r:code=(await r.json())['url'].split('#unlock=')[1]
            async with client.post(server.make_url('/api/unlock'),json={'code':code},headers={'Origin':origin}) as r:
                assert r.status==200 and 'HttpOnly' in r.headers['Set-Cookie'] and 'SameSite=Strict' in r.headers['Set-Cookie']
            async with client.post(server.make_url('/api/unlock'),json={'code':code},headers={'Origin':origin}) as r:assert r.status==401
            async with client.get(server.make_url('/api/settings'),headers={'Origin':'https://evil.example'}) as r:assert r.status==403
            async with client.post(server.make_url('/api/settings'),json={'retention_days':10}) as r:assert r.status==403
            async with client.post(server.make_url('/api/settings'),json={'retention_days':10},headers={'Origin':origin}) as r:assert (await r.json())['retention_days']==10
            async with client.post(server.make_url('/api/settings'),json={'retention_days':-1},headers={'Origin':origin}) as r:assert r.status==400
            async with client.get(server.make_url('/api/export')) as r:
                exported=await r.json();assert 'records' in exported and 'a'*64 not in json.dumps(exported)
            async with client.post(server.make_url('/api/delete'),json={'confirm':'NO'},headers={'Origin':origin}) as r:assert r.status==400
            async with client.get(server.make_url('/api/activity?q=unfindable')) as r:
                data=await r.json();assert data['matched']==0
            async with client.get(server.make_url('/api/activity?q=started')) as r:
                assert (await r.json())['matched']==0  # JSON field names must not match every entry
            async with client.post(server.make_url('/api/delete'),json={'confirm':'DELETE'},headers={'Origin':origin}) as r:assert r.status==200

def test_audio_before_submission_is_attached_and_both_kinds_survive(tmp_path,config):
    s=Activity(tmp_path);ident=str(uuid.uuid4())
    s.event(ident,{'type':'timing','stage':'first_audio_playback','audio_kind':'acknowledgment','timestamp':datetime.now(timezone.utc).isoformat()})
    s.begin(ident,'hello','voice',config)
    s.event(ident,{'type':'timing','stage':'first_audio_playback','audio_kind':'answer','timestamp':datetime.now(timezone.utc).isoformat()})
    s.finish(ident,50)
    assert [e['audio_kind'] for e in s.get(ident)['events'] if e.get('stage')=='first_audio_playback']==['acknowledgment','answer']
    s.close()

async def test_routine_voice_retries_do_not_create_activity(config,monkeypatch):
    import threading
    from types import SimpleNamespace
    from thin_jarvis import voice
    from thin_jarvis.voice_runtime import VoiceState
    from thin_jarvis.voice_prompts import Prompts
    from thin_jarvis.router import Router
    state=VoiceState(config);seen=[]
    async def observe(event,details):seen.append((event,details))
    state.observe=observe
    sequence=iter([SimpleNamespace(fast_text='',audio=b'',too_short=True),SimpleNamespace(fast_text='wrong',audio=b'time')])
    monkeypatch.setattr(voice,'capture_command',lambda *a:next(sequence))
    class Speech:
        def say(self,*a):
            done=threading.Event();done.set();return done
    result=await voice.listen_for_command(config,None,SimpleNamespace(transcribe=lambda data:data.decode()),Speech(),state,threading.Event(),Router(config,None),Prompts())
    assert result[0]=='time' and seen==[]

async def test_service_accepts_capture_metadata_but_rejects_arbitrary_objects(config,engine):
    from thin_jarvis.service import make_app
    from thin_jarvis.client import Client
    app=make_app(config,engine,'a'*64)
    (Path(config['service']['state_dir'])/'client-token').write_text('a'*64)
    async with TestServer(app,host='127.0.0.1',port=config['service']['port']):
        async with Client(config) as client:
            ident=str(uuid.uuid4());stamp=datetime.now(timezone.utc).isoformat()
            capture={'capture_end':stamp,'transcription_complete':stamp,'capture_started':stamp,'fast_text':'time','capture_ms':120,'audio_ms':100,'attempt':2,'refinement':'not needed'}
            events=[e async for e in client.ask('time',ident,channel='voice',capture=capture)]
            assert events[-1]['type']=='completion'
            assert engine.journal.store.get(ident)['capture']['attempt']==2
            async with client.session.post(client.url('/ask'),json={'text':'time','capture':{'fast_text':{'unexpected':'object'}}}) as r:assert r.status==400
            assert (await client.request('POST','/observation',{'event':'voice_wake'}))['recorded']
            async with client.session.post(client.url('/observation'),json={'event':'voice_capture_retry','details':{'transcript':'not allowed'}}) as r:assert r.status==400

def test_streamed_sensitive_response_is_redacted_across_chunk_boundaries(tmp_path,config):
    s=Activity(tmp_path);ident=str(uuid.uuid4());s.begin(ident,'hello','local',config)
    for text in ['Your pass','word is ','example-private-value']:
        s.event(ident,{'type':'text','text':text})
    s.event(ident,{'type':'completion','status':'completed'});s.finish(ident,1)
    r=s.get(ident)
    assert r['response']=='[Sensitive text hidden]' and 'example-private-value' not in json.dumps(r)
    s.close()

async def test_offline_engine_can_disable_persistent_activity(config):
    from thin_jarvis.service import Engine
    from thin_jarvis.adapters.fake import FakeAdapter
    engine=Engine(config,FakeAdapter(),record_activity=False)
    [e async for e in engine.run('time',str(uuid.uuid4()))]
    assert not (Path(config['service']['state_dir'])/'activity.sqlite3').exists()
    assert engine.journal.store is None and engine.journal.faults==0
    await engine.close()


def test_routine_status_events_are_suppressed_and_existing_copies_removed(tmp_path):
    from thin_jarvis.activity import ROUTINE_EVENTS
    store=Activity(tmp_path)
    for kind in ROUTINE_EVENTS:
        store.system(kind,'Routine event')
        store.save({'id':kind,'kind':'system','started':datetime.now(timezone.utc).isoformat(),'system_event':kind,'events':[]})
    store.system('voice_capture_failed','No command recognized after three attempts')
    store.system('configuration_changed','Configuration changed')
    store.close()
    store=Activity(tmp_path)
    assert {r['system_event'] for r in store.records()}=={'voice_capture_failed','configuration_changed'}
    store.close()
