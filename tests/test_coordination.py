import asyncio
import json
import threading
import time
from pathlib import Path

import pytest

from thin_jarvis.adapters.base import Event
from thin_jarvis.coordination import Coordinator,JobStore,collect_evidence
from thin_jarvis.memory import Memory


def ready(artifacts=None):
    return dict(status='ready',summary='Created the requested result.',question='',artifacts=artifacts or ['result.txt'],checks=['Inspected result.txt'])


def question(text='Which colour should I use?'):
    return dict(status='question',summary='Need a decision.',question=text,artifacts=[],checks=[])


def review(verdict='pass',feedback='',ids=None):
    return dict(verdict=verdict,summary='Inspected the actual result.',feedback=feedback,evidence_ids=ids if ids is not None else ['file:0'])


class ScriptedAdapter:
    def __init__(self,role,scripts,factory):
        self.role=role;self.scripts=scripts;self.factory=factory;self.output_schemas={};self.image_inputs={};self.closed=False
    async def start_session(self,resume=None,strict=False):
        self.session=resume or self.role+'-'+str(len(self.factory.instances));return self.session
    def set_request_context(self,*args,**kwargs):pass
    async def submit(self,session,prompt,memory):
        self.factory.prompts.append((self.role,session,prompt))
        item=self.scripts[self.role].pop(0)
        if isinstance(item,Exception):raise item
        if callable(item):item=await item(self)
        yield Event('submitted',data={'session':session,'turn_id':'turn'})
        yield Event('text',json.dumps(item))
        yield Event('completion',data={'status':'completed'})
    async def cancel(self,session):self.factory.cancelled.append(session)
    async def approve(self,*args):pass
    async def close(self):self.closed=True


class Factory:
    def __init__(self,**scripts):self.scripts=scripts;self.instances=[];self.prompts=[];self.cancelled=[]
    def __call__(self,role):
        adapter=ScriptedAdapter(role,self.scripts,self);self.instances.append(adapter);return adapter


@pytest.fixture
def setup(config):
    config['ai']['adapter']='codex';config['telegram']['enabled']=True
    root=Path(config['ai']['workspace']);root.mkdir();(root/'result.txt').write_text('The verified result.\n')
    memory=Memory(Path(config['service']['state_dir'])/'memory.sqlite3')
    yield config,memory
    memory.close()


async def delegate(coordinator,channel='voice',scope='personal',foreground='front'):
    return await coordinator.execute(dict(action='delegate',title='Fixture task',task='Create result.txt',criteria='File contains the verified result.'),
        'Create result.txt containing the verified result.',scope,channel,foreground)


async def finish(coordinator):
    while coordinator.tasks:await asyncio.gather(*list(coordinator.tasks.values()))


async def test_delegate_reviews_actual_file_and_notifies_both_channels(setup):
    config,memory=setup;factory=Factory(worker=[ready()],reviewer=[review()]);c=Coordinator(config,memory,adapter_factory=factory)
    try:
        accepted=await delegate(c);assert accepted['status']=='queued'
        await finish(c);job=c.store.get(accepted['id'])
        assert job['status']=='completed'
        evidence=json.loads(next(p for r,s,p in factory.prompts if r=='reviewer'))['runtime_evidence']
        assert evidence[0]['content'].splitlines()==['The verified result.'] and evidence[0]['sha256']
        assert c.store.claim_notice('telegram')['job_id']==job['id']
        assert c.store.claim_notice('voice')['job_id']==job['id']
        assert c.reference('front')['worker_thread_id']==job['worker_session']
        assert all(a.closed for a in factory.instances)
    finally:await c.close()


async def test_unknown_question_persists_and_telegram_answer_resumes_same_worker(setup):
    config,memory=setup;factory=Factory(worker=[question(),ready()],mediator=[dict(known=False,answer='',source_ids=[])],reviewer=[review()])
    c=Coordinator(config,memory,adapter_factory=factory)
    try:
        accepted=await delegate(c);await finish(c);job=c.store.get(accepted['id']);original=job['worker_session']
        assert job['status']=='awaiting_owner' and job['question']=='Which colour should I use?'
        await c.command('answer task '+job['id']+' blue','telegram','telegram');await finish(c)
        job=c.store.get(job['id']);assert job['status']=='completed' and job['worker_session']==original
        assert job['answers'][-1]['answer']=='blue' and job['answers'][-1]['source']=='owner'
        assert 'blue' in factory.prompts[-2][2]
    finally:await c.close()


async def test_known_answer_requires_real_owner_source(setup):
    config,memory=setup;memory.put('display colour','blue')
    factory=Factory(worker=[question(),ready()],mediator=[dict(known=True,answer='blue',source_ids=['memory:0'])],reviewer=[review()])
    c=Coordinator(config,memory,adapter_factory=factory)
    try:
        accepted=await delegate(c);await finish(c);job=c.store.get(accepted['id'])
        assert job['status']=='completed' and job['auto_answers']==1
        assert job['answers'][0]['source']=='known_owner_context'
    finally:await c.close()


async def test_owner_revisions_use_same_worker_and_update_authorization(setup):
    config,memory=setup;factory=Factory(worker=[ready(),ready()],reviewer=[review(),review()])
    c=Coordinator(config,memory,adapter_factory=factory)
    try:
        accepted=await delegate(c);await finish(c);original=c.store.get(accepted['id'])['worker_session']
        await c.execute({'action':'revise','id':accepted['id']},'Also add a heading.','telegram','telegram',None);await finish(c)
        job=c.store.get(accepted['id'])
        assert job['status']=='completed' and job['worker_session']==original
        assert 'Also add a heading.' in job['owner_request'] and 'Also add a heading.' in job['criteria']
    finally:await c.close()


async def test_existing_output_can_be_reviewed_after_work_budget_without_replay(setup):
    config,memory=setup;factory=Factory(worker=[ready()],reviewer=[review(),review()]);c=Coordinator(config,memory,adapter_factory=factory)
    try:
        accepted=await delegate(c);await finish(c);job=c.store.get(accepted['id'])
        worker=job['worker_session'];job.update(status='needs_attention',total_tokens=999999)
        c.store.save(job)
        await c.execute({'action':'review','id':job['id'],'artifacts':['result.txt']},'Review the existing result without replaying work.','personal','local',None)
        await finish(c);job=c.store.get(job['id'])
        assert job['status']=='completed' and job['worker_session']==worker
        assert len([p for role,s,p in factory.prompts if role=='worker'])==1
        assert job['report']['source']=='owner_requested_recovery_review'
    finally:await c.close()


async def test_malformed_worker_question_preserves_real_reason(setup):
    config,memory=setup;c=Coordinator(config,memory,adapter_factory=Factory(worker=[dict(status='question',summary='A worker capability is unavailable.',question='',artifacts=[],checks=[])]))
    try:
        accepted=await delegate(c);await finish(c);job=c.store.get(accepted['id'])
        assert job['status']=='needs_attention' and 'capability is unavailable' in job['summary']
        assert job['report']['question']==''
    finally:await c.close()


async def test_mediator_failure_escalates_instead_of_guessing(setup):
    config,memory=setup;c=Coordinator(config,memory,adapter_factory=Factory(worker=[question()],mediator=[RuntimeError('offline')]))
    try:
        accepted=await delegate(c);await finish(c)
        assert c.store.get(accepted['id'])['status']=='awaiting_owner'
    finally:await c.close()


async def test_job_time_limit_stops_work_without_retry(setup):
    config,memory=setup;config['coordination']['max_job_seconds']=.02
    async def slow(adapter):await asyncio.Event().wait()
    factory=Factory(worker=[slow]);c=Coordinator(config,memory,adapter_factory=factory)
    try:
        accepted=await delegate(c);await finish(c);job=c.store.get(accepted['id'])
        assert job['status']=='needs_attention' and 'time limit' in job['summary']
        assert len(factory.prompts)==1
    finally:await c.close()


async def test_token_budget_stops_work_without_review(setup):
    config,memory=setup;config['coordination']['max_total_tokens']=1000
    class BudgetAdapter(ScriptedAdapter):
        async def submit(self,session,prompt,memory):
            yield Event('usage',data={'usage':{'total':{'totalTokens':1001}}})
            raise AssertionError('Budget-exhausted work must stop before continuing')
    class BudgetFactory(Factory):
        def __call__(self,role):
            adapter=BudgetAdapter(role,self.scripts,self);self.instances.append(adapter);return adapter
    factory=BudgetFactory();c=Coordinator(config,memory,adapter_factory=factory)
    try:
        accepted=await delegate(c);await finish(c);job=c.store.get(accepted['id'])
        assert job['status']=='needs_attention' and 'token budget' in job['summary']
        assert factory.cancelled and len(factory.instances)==1
    finally:await c.close()


async def test_question_survives_restart_and_answer_keeps_worker(setup):
    config,memory=setup;c=Coordinator(config,memory,adapter_factory=Factory(worker=[question()],mediator=[dict(known=False,answer='',source_ids=[])]))
    accepted=await delegate(c);await finish(c);original=c.store.get(accepted['id'])['worker_session'];await c.close()
    restored=Coordinator(config,memory,adapter_factory=Factory(worker=[ready()],reviewer=[review()]))
    try:
        assert restored.store.get(accepted['id'])['status']=='awaiting_owner'
        await restored.command('answer task '+accepted['id']+' blue','personal','voice');await finish(restored)
        assert restored.store.get(accepted['id'])['worker_session']==original
        assert restored.store.get(accepted['id'])['status']=='completed'
    finally:await restored.close()


async def test_mediator_cannot_cite_invented_sources(setup):
    config,memory=setup;factory=Factory(worker=[question()],mediator=[dict(known=True,answer='purple',source_ids=['invented'])])
    c=Coordinator(config,memory,adapter_factory=factory)
    try:
        accepted=await delegate(c);await finish(c)
        assert c.store.get(accepted['id'])['status']=='awaiting_owner'
    finally:await c.close()


async def test_approval_question_is_never_answered_from_memory(setup):
    config,memory=setup;factory=Factory(worker=[question('Do you approve sending this message?')])
    c=Coordinator(config,memory,adapter_factory=factory)
    try:
        accepted=await delegate(c);await finish(c)
        assert c.store.get(accepted['id'])['status']=='awaiting_owner'
        assert all(a.role!='mediator' for a in factory.instances)
    finally:await c.close()


async def test_review_defects_return_to_original_worker_and_stop_at_limit(setup):
    config,memory=setup;config['coordination']['max_corrections']=1
    factory=Factory(worker=[ready(),ready()],reviewer=[review('revise','Fix the missing heading.'),review('revise','Heading still missing.')])
    c=Coordinator(config,memory,adapter_factory=factory)
    try:
        accepted=await delegate(c);await finish(c);job=c.store.get(accepted['id'])
        assert job['status']=='needs_attention' and job['corrections']==1 and job['turns']==2
        assert 'Fix the missing heading.' in [p for r,s,p in factory.prompts if r=='worker'][1]
        assert len({s for r,s,p in factory.prompts if r=='worker'})==1
    finally:await c.close()


@pytest.mark.parametrize('report,verdict',[(ready(['missing.txt']),review()),(ready(),review(ids=[])),(ready(),review(ids=['invented']))])
async def test_unbacked_pass_is_never_completion(setup,report,verdict):
    config,memory=setup;c=Coordinator(config,memory,adapter_factory=Factory(worker=[report],reviewer=[verdict]))
    try:
        accepted=await delegate(c);await finish(c)
        assert c.store.get(accepted['id'])['status']=='awaiting_owner'
    finally:await c.close()


async def test_file_changed_during_review_requires_reinspection(setup):
    config,memory=setup;config['coordination']['max_corrections']=0
    async def changed(adapter):
        (Path(config['ai']['workspace'])/'result.txt').write_text('Replaced during review.')
        return review()
    c=Coordinator(config,memory,adapter_factory=Factory(worker=[ready()],reviewer=[changed]))
    try:
        accepted=await delegate(c);await finish(c)
        assert c.store.get(accepted['id'])['status']=='needs_attention'
    finally:await c.close()


async def test_binary_artifact_requires_inspectable_preview_before_pass(setup):
    config,memory=setup;root=Path(config['ai']['workspace'])
    (root/'report.pdf').write_bytes(b'%PDF binary fixture\xff')
    (root/'report-preview.txt').write_text('Rendered document text for review.')
    factory=Factory(worker=[ready(['report.pdf']),ready(['report.pdf','report-preview.txt'])],
        reviewer=[review(ids=['file:0']),review(ids=['file:1'])])
    c=Coordinator(config,memory,adapter_factory=factory)
    try:
        accepted=await delegate(c);await finish(c);job=c.store.get(accepted['id'])
        assert job['status']=='completed' and job['corrections']==1
        assert 'previews' in [p for r,s,p in factory.prompts if r=='worker'][1]
    finally:await c.close()


def test_evidence_bounds_and_workspace_escape(config,tmp_path):
    root=Path(config['ai']['workspace']);root.mkdir()
    (root/'huge.txt').write_text('x'*65000);outside=tmp_path/'outside.txt';outside.write_text('do not read')
    evidence=collect_evidence({'report':{'artifacts':['huge.txt',str(outside)]}},root)
    assert evidence[0]['truncated'] and len(evidence[0]['content'])==64000
    assert evidence[1]['error']=='Outside the authorized workspace' and 'content' not in evidence[1]


async def test_restart_marks_running_job_uncertain_without_replaying(setup):
    config,memory=setup;c=Coordinator(config,memory,adapter_factory=Factory())
    job={'id':'fixture','scope':'personal','channel':'voice','status':'working','title':'In-flight','worker_session':'original','summary':''}
    c.store.save(job);await c.close()
    restored=Coordinator(config,memory,adapter_factory=Factory())
    try:
        assert restored.store.get('fixture')['status']=='interrupted' and not restored.tasks
        assert restored.store.claim_notice('telegram')
    finally:await restored.close()


def test_notifications_commit_before_delivery_and_never_replay(tmp_path):
    path=tmp_path/'jobs.sqlite3';store=JobStore(path)
    store.notify({'id':'job'},'telegram','result')
    notice=store.claim_notice('telegram');assert notice
    store.close();store=JobStore(path)
    try:
        store.recover();assert store.claim_notice('telegram') is None
        assert store.db.execute('SELECT state FROM job_notifications').fetchone()[0]=='uncertain'
    finally:store.close()


async def test_failure_is_not_retried_and_unrelated_requests_are_scoped(setup):
    config,memory=setup;factory=Factory(worker=[RuntimeError('disconnected')]);c=Coordinator(config,memory,adapter_factory=factory)
    try:
        accepted=await delegate(c);await finish(c)
        assert c.store.get(accepted['id'])['status']=='needs_attention'
        assert len(factory.prompts)==1
        with pytest.raises(ValueError,match='scope'):
            await c.execute({'action':'status','id':accepted['id']},'status','mobile','mobile',None)
        with pytest.raises(ValueError,match='explicit'):
            await c.execute({'action':'resume','id':accepted['id']},'what happened','personal','local',None)
    finally:await c.close()


async def test_foreground_is_free_while_worker_runs_and_cancel_stops_job(setup):
    config,memory=setup;entered=asyncio.Event();release=asyncio.Event()
    async def slow(adapter):entered.set();await release.wait();return ready()
    c=Coordinator(config,memory,adapter_factory=Factory(worker=[slow]))
    try:
        accepted=await delegate(c);await entered.wait()
        status=await c.execute({'action':'status','id':accepted['id']},'status','telegram','telegram',None)
        assert status['status']=='working'
        await c.execute({'action':'cancel','id':accepted['id']},'cancel','personal','voice',None)
        await finish(c);assert c.store.get(accepted['id'])['status']=='cancelled'
    finally:await c.close()


async def test_authenticated_job_routes_and_plain_status(config,engine):
    import aiohttp
    from aiohttp.test_utils import TestServer
    from thin_jarvis.service import make_app
    engine.coordinator.enabled=True
    engine.coordinator.store.save({'id':'a'*36,'scope':'personal','channel':'voice','title':'Saved task','status':'awaiting_owner','summary':'Need a colour.','question':'Which colour?'})
    app=make_app(config,engine,'a'*64)
    async with TestServer(app,host='127.0.0.1',port=config['service']['port']) as server:
        async with aiohttp.ClientSession() as client:
            async with client.get(server.make_url('/jobs')) as response:assert response.status==401
            headers={'Authorization':'Bearer '+'a'*64}
            async with client.get(server.make_url('/jobs?channel=telegram'),headers=headers) as response:
                assert (await response.json())['jobs'][0]['title']=='Saved task'
            async with client.get(server.make_url('/jobs?channel=mobile'),headers=headers) as response:
                assert not (await response.json())['jobs']
            async with client.post(server.make_url('/jobs/notifications/claim'),json={'channel':'invalid'},headers=headers) as response:assert response.status==400


async def test_voice_notices_wait_for_idle_and_acknowledge_playback(monkeypatch):
    from thin_jarvis import voice
    closing=threading.Event();calls=[];played=[];idle=False
    class Client:
        async def request(self,method,path,data):
            calls.append((path,data))
            return {'notification':{'id':'notice','text':'Finished.'}} if path.endswith('claim') else {}
    async def sleep(seconds):
        nonlocal idle
        if idle:closing.set()
        else:idle=True
    async def deliver(text):played.append(text);return True
    monkeypatch.setattr(voice.asyncio,'sleep',sleep)
    await voice.watch_job_notifications(Client(),closing,lambda:idle,deliver)
    assert played==['Finished.'] and calls[-1][1]['state']=='delivered'


async def test_telegram_uncertain_delivery_is_not_retried(config,tmp_path,monkeypatch):
    from thin_jarvis import telegram
    store=JobStore(tmp_path/'notices.sqlite3');store.notify({'id':'job'},'telegram','Task complete.')
    Path(config['service']['state_dir'],'telegram-token').write_text('fixture');config['telegram']['owner_chat_id']='123'
    posts=[]
    class Response:
        async def __aenter__(self):raise OSError('uncertain delivery')
        async def __aexit__(self,*args):pass
    class Http:
        def __init__(self,**kwargs):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        def post(self,*args,**kwargs):posts.append(kwargs['json']);return Response()
    async def sleep(seconds):raise asyncio.CancelledError()
    monkeypatch.setattr(telegram.aiohttp,'ClientSession',Http);monkeypatch.setattr(telegram.asyncio,'sleep',sleep)
    try:
        with pytest.raises(asyncio.CancelledError):await telegram.deliver_job_notifications(config,store)
        assert len(posts)==1 and posts[0]['chat_id']=='123'
        assert store.db.execute('SELECT state FROM job_notifications').fetchone()[0]=='uncertain'
    finally:store.close()
