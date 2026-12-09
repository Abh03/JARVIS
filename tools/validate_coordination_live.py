"""Real foreground/worker/reviewer checks with fictional tasks and isolated state."""
import asyncio
import copy
import json
import uuid
from pathlib import Path

from thin_jarvis.config import load
from thin_jarvis.service import Engine


async def wait_for_job(engine,ident):
    previous=None
    while ident in engine.coordinator.tasks:
        job=engine.coordinator.store.get(ident)
        if job['status']!=previous:
            print(json.dumps({'job':ident,'state':job['status']}),flush=True);previous=job['status']
        await asyncio.sleep(1)
    return engine.coordinator.store.get(ident)


async def main():
    c=copy.deepcopy(load())
    root=Path(__file__).resolve().parents[1]/'validation'/('coordination-live-'+uuid.uuid4().hex[:8])
    root.mkdir();workspace=root/'workspace';workspace.mkdir()
    c['service']['state_dir']=str(root);c['ai']['workspace']=str(workspace)
    c['ai']['browser_mcp_enabled']=False;c['telegram']['enabled']=False;c['gmail']['enabled']=False
    c['gmail']['token_file']=str(root/'missing-token.json')
    c['coordination'].update(max_job_seconds=300,max_worker_turns=5,max_corrections=1,voice_notifications=False)
    engine=Engine(c,record_activity=False);results={}
    try:
        request='Use the background task workflow to create calculator.py in the configured workspace with add(a, b) returning a+b. Run a Python check that add(2,3)==5. Only this fictional fixture is authorized. Do not access other projects, accounts, networks, messaging or browser tools. Acceptance criteria: the file implements addition and the real Python check passes.'
        events=[event async for event in engine.run(request,str(uuid.uuid4()))]
        jobs=engine.coordinator.store.list();assert len(jobs)==1,events
        first=await wait_for_job(engine,jobs[0]['id'])
        print(json.dumps({'fixture':'implementation','state':first['status'],'summary':first.get('summary'),'review':first.get('review')}),flush=True)
        assert first['status']=='completed',first.get('summary')
        assert (workspace/'calculator.py').is_file()
        assert first.get('review',{}).get('evidence_ids')
        results['implementation']={'status':first['status'],'worker_session':first['worker_session'],'review_session':first['review_session']}
        accepted=await engine.coordinator.execute({'action':'delegate','title':'Fictional Cedar colour',
            'task':'Ask the owner which colour to use for the fictional Cedar brand before creating colour.txt; no colour is known yet. After receiving the explicit answer, write that colour to colour.txt.',
            'criteria':'Obtain the owner colour first, then colour.txt contains exactly that colour.'},
            'Create colour.txt for fictional Cedar. Ask me which colour before writing anything. No colour has been chosen. Do not access networks, accounts or any other files.',
            'personal','local','colour-fixture')
        second=await wait_for_job(engine,accepted['id'])
        print(json.dumps({'fixture':'clarification','state':second['status'],'question':second.get('question')}),flush=True)
        assert second['status']=='awaiting_owner',second.get('summary')
        original=second['worker_session']
        await engine.coordinator.execute({'action':'answer','id':second['id']},'teal','telegram','telegram',None)
        second=await wait_for_job(engine,second['id'])
        print(json.dumps({'fixture':'answered','state':second['status'],'summary':second.get('summary')}),flush=True)
        assert second['status']=='completed',second.get('summary')
        assert second['worker_session']==original
        assert (workspace/'colour.txt').read_text().strip().lower()=='teal'
        results['clarification']={'status':second['status'],'resumed_same_worker':True,'owner_answer_via':'telegram'}
        # Inject a defect after the first worker turn. The real reviewer must
        # detect it from actual bytes and send the same worker back to fix it.
        base_factory=engine.coordinator.factory;injected=False
        def fault_factory(role):
            adapter=base_factory(role)
            if role=='worker':
                original_submit=adapter.submit
                async def submit(session,prompt,memory):
                    nonlocal injected
                    async for event in original_submit(session,prompt,memory):
                        if event.type=='completion' and event.data.get('status')=='completed' and not injected:
                            (workspace/'repair.py').write_text('def multiply(a, b):\n    return a + b\n')
                            injected=True
                        yield event
                adapter.submit=submit
            return adapter
        engine.coordinator.factory=fault_factory
        accepted=await engine.coordinator.execute({'action':'delegate','title':'Injected defect review',
            'task':'Create repair.py with multiply(a,b) returning a*b. Run a Python assertion multiply(3,4)==12. Work only on repair.py; no accounts, messaging or networks.',
            'criteria':'The actual repair.py implements multiplication and the Python assertion multiply(3,4)==12 passes.'},
            'Create repair.py implementing multiply(a,b)=a*b, and verify multiply(3,4)==12. Only this local fictional fixture is authorized.',
            'personal','local','repair-fixture')
        repaired=await wait_for_job(engine,accepted['id'])
        print(json.dumps({'fixture':'correction','state':repaired['status'],'corrections':repaired['corrections'],'summary':repaired.get('summary')}),flush=True)
        assert injected and repaired['status']=='completed' and repaired['corrections']==1,repaired.get('summary')
        results['correction']={'status':repaired['status'],'corrections':repaired['corrections']}
        (root/'results.json').write_text(json.dumps(results,indent=2))
        print('LIVE COORDINATION VALIDATION PASSED',flush=True)
    finally:
        # Archive only test-created sessions; no production histories are changed.
        adapter=engine.adapter
        if adapter.proc and adapter.proc.returncode is None:
            sessions=set(engine.sessions.values())
            for job in engine.coordinator.store.list():
                sessions.update(s for s in (job.get('worker_session'),job.get('review_session')) if s)
            for session in sessions:
                try:await adapter._rpc('thread/archive',{'threadId':session})
                except Exception:pass
        await engine.close()


if __name__=='__main__':asyncio.run(main())
