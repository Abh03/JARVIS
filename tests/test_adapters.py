import asyncio
import pytest
from thin_jarvis.adapters.codex import CodexAdapter

async def stream_fixture(config,messages,role='foreground'):
    a=CodexAdapter(config,role=role);a.queues['session']=asyncio.Queue();a.proc=object()
    a.sent=[]
    async def send(message):a.sent.append(message)
    a._send=send
    async def rpc(method,params):return {'turn':{'id':'turn'}}
    a._rpc=rpc
    for message in messages:await a.queues['session'].put(message)
    # submit drains stale events before starting; feed after turn/start.
    async def rpc(method,params):
        for message in messages:await a.queues['session'].put(message)
        return {'turn':{'id':'turn'}}
    a._rpc=rpc
    return a,[e async for e in a.submit('session','hello',[])]

def note(method,**params):return {'method':method,'params':params}

async def test_codex_normalizes_final_only_and_usage(config):
    a,events=await stream_fixture(config,[
        note('item/started',item={'type':'reasoning','id':'r'}),
        note('item/reasoning/textDelta',itemId='r',delta='PRIVATE THOUGHT'),
        note('item/started',item={'type':'agentMessage','id':'c','phase':'commentary'}),
        note('item/agentMessage/delta',itemId='c',delta='internal planning'),
        note('item/started',item={'type':'commandExecution','id':'cmd'}),
        note('item/completed',item={'type':'commandExecution','id':'cmd','exitCode':0}),
        note('item/started',item={'type':'agentMessage','id':'f','phase':'final_answer'}),
        note('item/agentMessage/delta',itemId='f',delta='Done.'),
        note('item/completed',item={'type':'agentMessage','id':'f','phase':'final_answer','text':'Done.'}),
        note('thread/tokenUsage/updated',tokenUsage={'total':{'totalTokens':42}}),
        note('turn/completed',turn={'id':'turn','status':'completed'})])
    assert ''.join(e.text for e in events if e.type=='text')=='Done.'
    assert [e.type for e in events].count('tool')==2
    assert a.usage('session')['total']['totalTokens']==42
    assert events[-1].data['status']=='completed'
    assert not a.capabilities.browser and not a.capabilities.desktop

async def test_codex_disconnection_not_replayed(config):
    a,events=await stream_fixture(config,[note('transport/closed')])
    assert events[-1].type=='error' and events[-1].data['uncertain']

async def test_codex_failure_and_unknown_approval(config):
    a,events=await stream_fixture(config,[note('turn/completed',turn={'id':'turn','status':'failed'})])
    assert any(e.type=='error' for e in events)
    with pytest.raises(ValueError):await a.approve('absent',True)

async def test_codex_cancel_uses_interrupt(config):
    a=CodexAdapter(config);a.active['s']='t';calls=[]
    async def rpc(m,p):calls.append((m,p));return {}
    a._rpc=rpc;await a.cancel('s')
    assert calls==[('turn/interrupt',{'threadId':'s','turnId':'t'})]

async def test_codex_approval_is_explicit_and_one_use(config):
    a=CodexAdapter(config);a.approvals['5']=(5,'s');sent=[]
    async def send(m):sent.append(m)
    a._send=send;await a.approve('5',False)
    assert sent==[{'id':5,'result':{'decision':'decline'}}]
    with pytest.raises(ValueError):await a.approve('5',True)
async def test_codex_deadline_cancels_without_replay(config):
    config['ai']['timeout_seconds']=.02
    a=CodexAdapter(config);a.queues['s']=asyncio.Queue();calls=[]
    async def rpc(method,params):
        calls.append(method)
        return {'turn':{'id':'t'}} if method=='turn/start' else {}
    a._rpc=rpc
    events=[e async for e in a.submit('s','hello',[])]
    assert calls==['turn/start','turn/interrupt']
    assert events[-1].type=='error' and events[-1].data['uncertain']

async def test_codex_cancel_during_submit_rpc_is_retained(config):
    a=CodexAdapter(config);a.queues['s']=asyncio.Queue();entered=asyncio.Event();release=asyncio.Event();calls=[]
    async def rpc(method,params):
        calls.append(method)
        if method=='turn/start':
            entered.set();await release.wait()
            return {'turn':{'id':'t'}}
        await a.queues['s'].put(note('turn/completed',turn={'id':'t','status':'interrupted'}))
        return {}
    a._rpc=rpc
    async def collect():return [e async for e in a.submit('s','hello',[])]
    task=asyncio.create_task(collect());await entered.wait();await a.cancel('s');release.set()
    events=await asyncio.wait_for(task,1)
    assert calls==['turn/start','turn/interrupt'] and events[-1].data['status']=='interrupted'
async def test_codex_interrupt_not_yet_active_is_safe_to_retry(config):
    from thin_jarvis.adapters.codex import CodexRPCError
    a=CodexAdapter(config);a.active['s']='t';calls=[]
    async def rpc(method,params):
        calls.append(method)
        if len(calls)==1:raise CodexRPCError({'code':-32600,'message':'no active turn to interrupt'})
        return {}
    a._rpc=rpc;await a.cancel('s')
    assert calls==['turn/interrupt','turn/interrupt']

async def test_codex_finished_turn_is_not_interrupted(config):
    a=CodexAdapter(config);a.active['s']='t';a.finished.append(('s','t'))
    async def rpc(*args):raise AssertionError('Finished turn must not be interrupted')
    a._rpc=rpc;await a.cancel('s')

async def test_native_handoff_tool_dispatch_returns_real_storage_result(config):
    request={'id':42,'method':'item/tool/call','params':{
        'threadId':'session','turnId':'turn','callId':'call','tool':'jarvis_handoff',
        'arguments':{'action':'search','query':'missing task'}}}
    a,events=await stream_fixture(config,[request,
        note('item/started',item={'type':'agentMessage','id':'f','phase':'final_answer'}),
        note('item/agentMessage/delta',itemId='f',delta='No saved task matches.'),
        note('turn/completed',turn={'id':'turn','status':'completed'})])
    assert a.sent[0]['result']['success']
    import json
    assert json.loads(a.sent[0]['result']['contentItems'][0]['text'])['total']==0
    assert any(e.data.get('name')=='jarvis_handoff' and e.data.get('verified') for e in events)
    assert next(e for e in events if e.type=='text').data['handoff_response']
    a.handoffs.close()

async def test_native_tool_denies_unknown_and_wrong_turn_calls(config):
    wrong={'id':1,'method':'item/tool/call','params':{'threadId':'session','turnId':'other','tool':'jarvis_handoff','arguments':{'action':'search'}}}
    unknown={'id':2,'method':'item/tool/call','params':{'threadId':'session','turnId':'turn','tool':'invented','arguments':{}}}
    a,events=await stream_fixture(config,[wrong,unknown,note('turn/completed',turn={'id':'turn','status':'completed'})])
    assert a.sent[0]['error']['code']==-32602
    assert not a.sent[1]['result']['success']
    assert not a.handoff_path.exists()

async def test_new_sessions_register_handoff_schema_and_resume_keeps_native_tools(config):
    a=CodexAdapter(config);calls=[]
    async def connect():pass
    async def rpc(method,params):calls.append((method,params));return {'thread':{'id':'s'}}
    a._connect=connect;a._rpc=rpc
    await a.start_session()
    assert calls[0][0]=='thread/start'
    assert calls[0][1]['dynamicTools'][0]['name']=='jarvis_handoff'
    assert 'TASK HANDOFFS' in calls[0][1]['developerInstructions']
    await a.start_session('s')
    assert calls[1][0]=='thread/resume' and 'dynamicTools' not in calls[1][1]

async def test_owner_access_policy_applies_to_new_and_resumed_sessions(config):
    config['ai'].update(sandbox='danger-full-access',approval_policy='never',web_search='live')
    a=CodexAdapter(config);calls=[]
    async def connect():pass
    async def rpc(method,params):calls.append(params);return {'thread':{'id':'s'}}
    a._connect=connect;a._rpc=rpc
    await a.start_session();await a.start_session('s')
    for params in calls:
        assert params['sandbox']=='danger-full-access'
        assert params['approvalPolicy']=='never'
        assert params['config']['web_search']=='live'
        assert 'integration are not supplied' not in params['developerInstructions']

async def test_capability_discovery_paginates_and_does_not_invent_tools(config):
    a=CodexAdapter(config);calls=[]
    async def rpc(method,params):
        calls.append((method,params))
        if 'cursor' not in params:return {'data':[{'name':'cua_repl','tools':{'js':{}},'toolsError':'offline'}],'nextCursor':'next'}
        return {'data':[{'name':'codex_apps','tools':{'search_service.web_run':{}}}],'nextCursor':None}
    a._rpc=rpc;await a.discover_capabilities()
    assert not a.capabilities.desktop and not a.capabilities.browser
    assert calls[1][1]['cursor']=='next'
    async def online(method,params):return {'data':[{'name':'node_repl','tools':{'js':{}}},{'name':'jarvis_browser','tools':{'browser_navigate':{}}}]}
    a._rpc=online;await a.discover_capabilities()
    assert a.capabilities.desktop and a.capabilities.browser


async def test_task_load_stops_routing_turn_and_suppresses_old_thread_actions(config):
    from thin_jarvis.handoffs import HandoffTools
    from test_handoffs import checkpoint
    a=CodexAdapter(config);a.queues['routing']=asyncio.Queue();a.sent=[]
    a.handoffs=HandoffTools(a.handoff_path)
    saved=a.handoffs.execute(dict(action='save',title='Timer',checkpoint=checkpoint()),'save where we stopped','old',codex_session=a.session_reference('old'))
    a.set_request_context('routing','personal','resume Timer')
    def call(ident,tool,args):return {'id':ident,'method':'item/tool/call','params':{'threadId':'routing','turnId':'turn','tool':tool,'arguments':args}}
    messages=[call(1,'jarvis_handoff',{'action':'search','query':'Timer'}),call(2,'jarvis_handoff',{'action':'load','id':saved['id']}),
        call(3,'jarvis_gmail',{'action':'accounts'}),note('item/started',item={'type':'agentMessage','id':'f','phase':'final_answer'}),
        note('item/agentMessage/delta',itemId='f',delta='Do not speak this'),note('turn/completed',turn={'id':'turn','status':'interrupted'})]
    calls=[]
    async def rpc(method,params):
        calls.append(method)
        if method=='turn/start':
            for message in messages:await a.queues['routing'].put(message)
            return {'turn':{'id':'turn'}}
        return {}
    async def send(message):a.sent.append(message)
    a._rpc=rpc;a._send=send
    events=[e async for e in a.submit('routing','resume Timer',[])]
    assert calls==['turn/start','turn/interrupt']
    assert events[-1].type=='session_handoff' and events[-1].data['transition']['id']==saved['id']
    assert not any(e.type=='text' for e in events)
    assert a.sent[-1]['error']['code']==-32600
    a.handoffs.close()


async def test_task_resume_uses_exact_thread_and_transfers_loaded_version(config):
    from thin_jarvis.handoffs import HandoffTools
    a=CodexAdapter(config);a.handoffs=HandoffTools(a.handoff_path);calls=[]
    async def connect():pass
    async def rpc(method,params):
        calls.append((method,params));return {'thread':{'id':params.get('threadId','fresh')}}
    a._connect=connect;a._rpc=rpc
    transition={'id':'handoff','version':3,'codex_session':a.session_reference('saved')}
    assert await a.continue_task(transition,'routing')=='saved'
    assert calls[0][0]=='thread/resume' and calls[0][1]['threadId']=='saved'
    assert a.handoffs.loaded['saved']==('handoff',3)
    assert await a.continue_task({'new_task':True},'saved')=='fresh'
    assert calls[1][0]=='thread/start'
    with pytest.raises(ValueError,match='another host'):
        await a.continue_task({'codex_session':{**a.session_reference('saved'),'host':'different-host'}},'fresh')
    assert len(calls)==2
    a.handoffs.close()


async def test_new_task_routes_with_optional_schema_fields(config):
    request={'id':42,'method':'item/tool/call','params':{'threadId':'session','turnId':'turn','tool':'jarvis_handoff','arguments':{'action':'new_task','title':'Garden planner'}}}
    a,events=await stream_fixture(config,[request,note('turn/completed',turn={'id':'turn','status':'interrupted'})])
    assert a.sent[0]['result']['success']
    assert events[-1].type=='session_handoff' and events[-1].data['transition']['new_task']
    a.handoffs.close()


async def test_native_worker_question_ends_turn_for_owner_mediation(config):
    request={'id':9,'method':'item/tool/requestUserInput','params':{'threadId':'session','turnId':'turn',
        'questions':[{'id':'colour','question':'Which colour?','options':[{'label':'Blue'},{'label':'Green'}]}]}}
    a,events=await stream_fixture(config,[request,note('turn/completed',turn={'id':'turn','status':'interrupted'})],role='worker')
    assert a.sent[0]=={'id':9,'result':{'answers':{}}}
    assert next(e for e in events if e.type=='worker_question').data['question']=='Which colour? Options: Blue, Green'
    assert events[-1].data['status']=='interrupted'
