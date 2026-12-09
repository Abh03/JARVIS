"""Opt-in real provider smoke test using fabricated tasks and isolated local storage."""
import asyncio
import copy
import json
import uuid
from pathlib import Path

from thin_jarvis.adapters.codex import CodexAdapter
from thin_jarvis.config import load
from thin_jarvis.handoffs import HandoffStore


async def main():
    config=copy.deepcopy(load())
    root=Path(__file__).resolve().parents[1]/'validation'/('handoff-live-'+uuid.uuid4().hex[:8])
    root.mkdir(parents=True,exist_ok=True)
    config['service']['state_dir']=str(root)
    workspace=root/'workspace';workspace.mkdir(exist_ok=True)
    config['ai']['workspace']=str(workspace)
    adapter=CodexAdapter(config);sessions=[];results=[]

    async def start(resume=None):
        sid=await adapter.start_session(resume)
        if sid not in sessions:sessions.append(sid)
        return sid

    async def ask(sid,text,expected_action=None):
        adapter.set_request_context(sid,'personal',text)
        events=[]
        for attempt in range(2):
            transition=None
            async for event in adapter.submit(sid,text,[]):
                events.append(event)
                if event.type=='approval':await adapter.approve(event.data['approval_id'],False)
                if event.type=='session_handoff':transition=event.data['transition']
            if not transition:break
            assert attempt==0,'Repeated routing'
            sid=await adapter.continue_task(transition,sid)
            if sid not in sessions:sessions.append(sid)
            adapter.set_request_context(sid,'personal',text)
        tools=[e.data for e in events if e.type=='tool' and e.data.get('name')=='jarvis_handoff']
        response=''.join(e.text for e in events if e.type=='text')
        result={'request':text,'session':sid,'tools':tools,'response':response,'completed':any(e.type=='completion' and e.data.get('status')=='completed' for e in events)}
        results.append(result);print(json.dumps(result,ensure_ascii=False),flush=True)
        assert result['completed'],result
        if expected_action:assert any(t.get('action')==expected_action and t.get('verified') for t in tools),result
        if expected_action and expected_action!='new_task':assert all(e.data.get('handoff_response') for e in events if e.type=='text'),result
        return result

    try:
        sid=await start()
        await ask(sid,'What is 17 plus 25? Answer briefly. Do not use tools.')
        assert not (root/'handoffs.sqlite3').exists()
        await ask(sid,'We are planning a fictional Lantern timer. Goal: build a kitchen timer. Progress: chosen a 25 minute interval. Decision: use a blue display. Next step: decide the alarm sound. Acknowledge briefly. Do not write files, save anything, or execute any task steps.')
        await ask(sid,'Save where we stopped. Title the handoff Lantern timer.','save')
        await ask(sid,'Save where we stopped again, updating the existing Lantern timer handoff.','save')
        await adapter.close()
        adapter=CodexAdapter(config)
        # Real provider resume must retain native dynamic-tool registration.
        sid=await start(sid)
        await ask(sid,'List my saved handoffs.','search')
        fresh=await start()
        result=await ask(fresh,'Resume the Lantern timer work. Only tell me where we stopped; do not execute pending steps.','load')
        assert result['session']==sid,'Saved task must resume its original thread'
        fresh=result['session']
        assert 'blue' in result['response'].casefold() or 'alarm' in result['response'].casefold()
        await ask(fresh,'Save a handoff titled Lantern lighting. Goal: design fictional room lighting. Progress: selected warm lights. Decision: use a dimmer. Next step: choose the switch position. Do not execute any steps.','save')
        ambiguous=await start()
        result=await ask(ambiguous,'Resume Lantern.','search')
        assert not any(t.get('action')=='load' and t.get('verified') for t in result['tools']),result
        result=await ask(ambiguous,'2','load');ambiguous=result['session']
        await ask(ambiguous,'The Lantern timer task is finished. Clear its saved handoff.','complete')
        await ask(ambiguous,'Discard the Lantern lighting handoff.','discard')
        store=HandoffStore(root/'handoffs.sqlite3')
        try:assert store.search('personal')['total']==0
        finally:store.close()
        new_task=await ask(ambiguous,'New unrelated task: suggest one name for a fictional garden planner. Do not write files or save a handoff.','new_task')
        assert new_task['session']!=ambiguous,'Unrelated work must use a new thread'
        (root/'results.json').write_text(json.dumps(results,indent=2,ensure_ascii=False),encoding='utf-8')
        print('LIVE HANDOFF VALIDATION PASSED',flush=True)
    finally:
        # Only archive the fabricated test conversations created by this script.
        if adapter.proc and adapter.proc.returncode is None:
            for sid in sessions:
                try:await adapter._rpc('thread/archive',{'threadId':sid})
                except Exception:pass
        await adapter.close()


if __name__=='__main__':asyncio.run(main())
