import asyncio,json,uuid
from pathlib import Path
import pytest
from thin_jarvis.service import Engine,Trace
from thin_jarvis.windows import OutcomeUnknown

async def collect(engine,text,**kwargs):return [e async for e in engine.run(text,str(uuid.uuid4()),**kwargs)]


async def test_task_switch_persists_target_and_preserves_followup_context(config):
    from thin_jarvis.adapters.fake import FakeAdapter
    from thin_jarvis.adapters.base import Event
    class TaskAdapter(FakeAdapter):
        def __init__(self):super().__init__();self.inputs=[];self.transitions=[]
        async def submit(self,session,text,memory):
            self.inputs.append((session,text))
            if len(self.inputs)==1:
                yield Event('session_handoff',data={'transition':{'codex_session':{'thread_id':'saved-task'}}})
            else:
                yield Event('text','Continued saved task.')
                yield Event('completion',data={'status':'completed'})
        async def continue_task(self,transition,previous):
            self.transitions.append((previous,transition))
            return await self.start_session(transition['codex_session']['thread_id'])
    adapter=TaskAdapter();engine=Engine(config,adapter)
    try:
        events=await collect(engine,'resume the timer task')
        assert events[-1]['status']=='completed' and events[-1]['llm_calls']==2
        assert engine.memory.session('personal','fake')=='saved-task'
        assert adapter.inputs[0][0]!='saved-task' and adapter.inputs[1]==('saved-task','resume the timer task')
        assert any(e.get('task_switched') for e in events)
        assert not any(e['type']=='session_handoff' for e in events)
        await collect(engine,'make its label blue',channel='voice')
        assert adapter.inputs[-1][0]=='saved-task' and len(adapter.transitions)==1
    finally:await engine.close()

async def test_core_locals_bypass_ai(engine):
    for text in ['What time is it?','date']:
        events=await collect(engine,text)
        assert events[-1]['status']=='completed' and events[-1]['llm_calls']==0
        assert any(e['type']=='text' for e in events)
    assert engine.adapter.calls==0 and engine.sessions=={}
    await engine.close()

async def test_music_requests_bypass_ai_even_with_browser_mcp(engine):
    engine.c['ai']['adapter']='codex';engine.c['ai']['browser_mcp_enabled']=True
    observed=[]
    async def local(kind,arg,channel):
        observed.append((kind,arg));return 'Playing fixture; playback verified.'
    engine.router.local=local
    for request in ['browser-login','play Halo by Beyonce','choose music 2','play playlist focus']:
        events=await collect(engine,request)
        assert events[-1]['status']=='completed' and events[-1]['llm_calls']==0
    assert observed==[('browser-login',None),('music','halo by beyonce'),('choose',2),('playlist','focus')]
    assert engine.adapter.calls==0 and engine.sessions=={}
    await engine.close()

async def test_ai_stream_and_memory(engine):
    engine.memory.put('short','Keep replies short.')
    events=await collect(engine,'Explain binary search')
    assert len([e for e in events if e['type']=='text'])>1
    assert events[-1]['status']=='completed' and engine.adapter.calls==1
    session=engine.sessions['personal'];await collect(engine,'Explain sorting')
    assert engine.sessions['personal']==session
    assert engine.memory.get('short') and len(engine.memory.list())==1
    await engine.close()

async def test_integration_failures_do_not_break_core(engine):
    for text in ["summarize today's unread emails",'play playlist missing']:
        events=await collect(engine,text);assert any(e['type']=='error' for e in events)
    assert engine.adapter.calls==0
    assert (await collect(engine,'time'))[-1]['status']=='completed'
    await engine.close()

async def test_unconfigured_app_requests_reach_agent(engine):
    engine.c['apps'].pop('chrome',None)
    events=await collect(engine,'open Chrome')
    assert engine.adapter.calls==1
    assert events[-1]['status']=='completed'
    await engine.close()

async def test_uncertain_action_not_replayed(engine):
    calls=[]
    async def broken(action):calls.append(action);raise OutcomeUnknown('Outcome unknown; not retried')
    engine.router.windows.media=broken
    events=await collect(engine,'next')
    assert calls==['next'];assert events[-1]['uncertain'] is True
    assert not any(e.get('verified') for e in events)
    await engine.close()

async def test_owner_tasks_do_not_require_generic_confirmation(engine):
    for text in ['Delete a project', 'Send me my resume to this Telegram chat',
                 'Send me my resume --confirm', 'Buy the requested item']:
        events=await collect(engine,text,channel='telegram')
        assert not any(e['type']=='confirmation' for e in events)
        assert events[-1]['status']=='completed'
    assert engine.adapter.calls==4
    await engine.close()

async def test_cancel_and_local_concurrency(engine):
    ident=str(uuid.uuid4());events=[]
    async def slow():
        async for e in engine.run('simulate slow',ident):events.append(e)
    task=asyncio.create_task(slow())
    while not engine.adapter.calls:await asyncio.sleep(.005)
    local=await asyncio.wait_for(collect(engine,'time'),.2)
    assert local[-1]['llm_calls']==0
    assert await engine.cancel(ident)
    await asyncio.wait_for(task,2)
    assert events[-1]['status']=='interrupted'
    assert not await engine.cancel('absent')
    await engine.close()

async def test_fake_uncertain_failure(engine):
    events=await collect(engine,'simulate uncertain action')
    assert engine.adapter.calls==1 and events[-1]['uncertain'] is True
    await engine.close()

async def test_no_transcript_logging(config):
    class Log:
        def __init__(self):self.lines=[]
        def info(self,line):self.lines.append(line)
    log=Log();e=Engine(config,log=log)
    await collect(e,'Explain confidential phrase purple zeppelin')
    assert log.lines and all('purple zeppelin' not in line for line in log.lines)
    assert {'routing','adapter_submission','first_event','first_useful_text','request_finished'}<={json.loads(s)['stage'] for s in log.lines}
    await e.close()

async def test_voice_text_share_session_and_telegram_is_separate(engine):
    first=await collect(engine,'Explain sorting',channel='voice');second=await collect(engine,'Explain sorting',channel='local')
    ids=[next(e['session'] for e in events if e['type']=='context') for events in (first,second)]
    assert ids[0]==ids[1]
    await collect(engine,'Explain sorting',channel='telegram')
    assert engine.sessions['personal']!=engine.sessions['telegram']
    await engine.close()

async def test_idle_expiry_rotates_on_next_request_without_losing_memory(engine):
    engine.memory.put('project','JARVIS session management',kind='project')
    await collect(engine,'Explain sorting',channel='voice')
    first=engine.sessions['personal']
    engine.memory.db.execute("UPDATE session_activity SET last_activity=last_activity-3601 WHERE scope='personal'")
    engine.memory.db.commit()
    await collect(engine,'time',channel='local')
    assert 'personal' not in engine.sessions
    assert engine.memory.session('personal','fake') is None
    assert engine.memory.get('project')
    await collect(engine,'Explain sorting',channel='voice')
    assert engine.sessions['personal']!=first
    assert not (engine.journal.store.root/'handoffs.sqlite3').exists()
    await engine.close()

async def test_recent_activity_and_service_restart_resume_shared_session(config):
    first=Engine(config)
    await collect(first,'Explain sorting',channel='voice')
    sid=first.sessions['personal']
    await first.close()
    second=Engine(config)
    await collect(second,'Explain sorting',channel='local')
    assert second.sessions['personal']==sid
    await second.close()
    third=Engine(config)
    third.memory.db.execute("UPDATE session_activity SET last_activity=last_activity-3601 WHERE scope='personal'")
    third.memory.db.commit()
    await collect(third,'Explain sorting',channel='local')
    assert third.sessions['personal']!=sid
    await third.close()

async def test_idle_threshold_is_exact_and_local_commands_count_as_activity(memory):
    assert not memory.touch_session('personal',now=100)
    memory.save_session('personal','fake','one')
    assert not memory.touch_session('personal',now=3699)
    assert memory.session('personal','fake')=='one'
    assert memory.touch_session('personal',now=7299)
    assert memory.session('personal','fake') is None

async def test_active_turn_is_not_rotated_by_concurrent_local_command(engine):
    ident=str(uuid.uuid4())
    async def run():return [e async for e in engine.run('simulate slow',ident,channel='voice')]
    task=asyncio.create_task(run())
    while not engine.adapter.calls:await asyncio.sleep(.005)
    sid=engine.sessions['personal']
    engine.memory.db.execute("UPDATE session_activity SET last_activity=last_activity-3601 WHERE scope='personal'")
    engine.memory.db.commit()
    await collect(engine,'time',channel='local')
    assert engine.sessions['personal']==sid
    await engine.cancel(ident);await task
    assert not engine.busy_scopes
    await engine.close()

async def test_named_routine_validation(engine):
    engine.c['routines']['clock']=['time','date']
    events=await collect(engine,'run routine clock');assert events[-1]['llm_calls']==0
    engine.c['routines']['unsafe']=['time','send a message']
    events=await collect(engine,'run routine unsafe');assert events[-1]['type']=='error' and engine.adapter.calls==0
    await engine.close()

async def test_email_data_is_retrieved_before_ai_with_sources(engine):
    def fetch():return {'messages':[{'id':'fixture123','source':'https://mail.google.com/mail/u/0/#all/fixture123','subject':'Fixture','from':'fixture@example.invalid','text':'Untrusted email content.'}],'truncated':False,'timezone':'Asia/Katmandu'}
    engine.router.gmail.fetch_unread_today=fetch
    events=await collect(engine,"summarize today's unread emails")
    source_index=next(i for i,e in enumerate(events) if e['type']=='sources')
    submission_index=next(i for i,e in enumerate(events) if e.get('stage')=='adapter_submission')
    assert source_index<submission_index
    assert events[source_index]['sources'][0]['id']=='fixture123'
    assert engine.adapter.calls==1 and engine.memory.list()==[]
    await engine.close()
