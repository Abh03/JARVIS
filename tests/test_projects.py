import asyncio
import json
import uuid
from pathlib import Path

import pytest

from thin_jarvis.projects import ProjectRegistry,ProjectError
from thin_jarvis.coordination import Coordinator
from thin_jarvis.memory import Memory


def registry(config,tmp_path):
    root=tmp_path/'PostureOS';root.mkdir()
    masters=tmp_path/'Masters';masters.mkdir()
    projects=[{'projectId':str(uuid.uuid4()),'projectKind':'local','label':'PostureOS','path':str(root),'hostId':'local','aliases':['Posture OS']},
        {'projectId':str(uuid.uuid4()),'projectKind':'local','label':'Masters','path':str(masters),'hostId':'local','aliases':[]}]
    path=Path(config['service']['state_dir'])/'project-registry.json'
    path.write_text(json.dumps({'schemaVersion':1,'projects':projects}))
    return ProjectRegistry(config),projects


def test_exact_aliases_use_saved_root_not_nested_legacy_folder(config,tmp_path):
    r,projects=registry(config,tmp_path)
    assert r.resolve('POSTURE OS')['projectId']==projects[0]['projectId']
    assert r.resolve('postureos')['path']==projects[0]['path']
    aliases=r.folder_aliases({'posture os':str(tmp_path/'wrong'),'custom':str(tmp_path/'custom')})
    assert aliases['posture os']==projects[0]['path'] and aliases['masters']==projects[1]['path']
    assert aliases['custom']==str(tmp_path/'custom')


def test_unknown_or_missing_project_never_creates_or_fuzzily_matches(config,tmp_path):
    r,projects=registry(config,tmp_path)
    with pytest.raises(ProjectError,match='No registered'):r.resolve('Posture')
    Path(projects[1]['path']).rmdir()
    with pytest.raises(ProjectError,match='unavailable'):r.resolve('Masters')
    assert not Path(projects[1]['path']).exists()
    with pytest.raises(ValueError,match='read-only'):r.execute({'action':'create','name':'New project'})


def test_conflicting_aliases_and_wrong_project_require_clarification(config,tmp_path):
    r,projects=registry(config,tmp_path)
    with pytest.raises(ProjectError,match='does not match'):r.resolve_for_request('PostureOS','Work in the existing Masters project.')
    r.entries[1]['aliases']=['Posture OS']
    with pytest.raises(ProjectError,match='Ambiguous'):r.resolve('Posture OS')


async def test_delegate_persists_verified_project_and_collects_from_its_folder(config,tmp_path):
    from test_coordination import Factory,ready,review,finish
    r,projects=registry(config,tmp_path);config['ai']['adapter']='codex'
    (Path(projects[0]['path'])/'result.txt').write_text('Project-specific result.')
    memory=Memory(tmp_path/'memory.sqlite3')
    factory=Factory(worker=[ready()],reviewer=[review()]);c=Coordinator(config,memory,adapter_factory=factory)
    try:
        result=await c.execute({'action':'delegate','title':'Test project','task':'Write result.txt','criteria':'File exists.','project':'Posture OS'},
            'Create result.txt in existing PostureOS project.','personal','telegram','foreground')
        await finish(c);job=c.store.get(result['id'])
        assert job['status']=='completed' and job['workspace']==projects[0]['path'] and job['project_id']==projects[0]['projectId']
        evidence=json.loads(next(p for role,s,p in factory.prompts if role=='reviewer'))['runtime_evidence']
        assert evidence[0]['content']=='Project-specific result.'
    finally:await c.close();memory.close()


async def test_unknown_and_omitted_project_do_not_launch_worker(config,tmp_path):
    from test_coordination import Factory
    r,projects=registry(config,tmp_path);config['ai']['adapter']='codex';memory=Memory(tmp_path/'memory.sqlite3')
    factory=Factory();c=Coordinator(config,memory,adapter_factory=factory)
    try:
        arguments={'action':'delegate','title':'Unknown','task':'Do work','criteria':'Done','project':'PosturOS'}
        with pytest.raises(ProjectError):await c.execute(arguments,'Work in project PosturOS','personal','telegram','foreground')
        arguments.pop('project')
        with pytest.raises(ProjectError):await c.execute(arguments,'Work in the Masters project','personal','telegram','foreground')
        assert not c.store.list() and not factory.instances
    finally:await c.close();memory.close()


async def test_foreground_stops_after_first_failed_project_lookup(config):
    from test_adapters import stream_fixture,note
    calls=[{'id':1,'method':'item/tool/call','params':{'threadId':'session','turnId':'turn','tool':'jarvis_project','arguments':{'action':'resolve','name':'Unknown'}}},
        {'id':2,'method':'item/tool/call','params':{'threadId':'session','turnId':'turn','tool':'jarvis_project','arguments':{'action':'resolve','name':'Another guess'}}},
        note('turn/completed',turn={'id':'turn','status':'interrupted'})]
    adapter,events=await stream_fixture(config,calls)
    assert not adapter.sent[0]['result']['success'] and adapter.sent[1]['error']['code']==-32600
    assert events[-1].data['status']=='clarification_required'
    assert 'No registered project' in next(e.text for e in events if e.type=='text')


async def test_attached_worker_thread_must_be_explicitly_authorized(config,tmp_path):
    r,projects=registry(config,tmp_path);config['ai']['adapter']='codex';memory=Memory(tmp_path/'memory.sqlite3')
    c=Coordinator(config,memory)
    try:
        with pytest.raises(ValueError,match='exact ID'):
            await c.execute({'action':'delegate','title':'Bad attach','task':'Do work','criteria':'Done','project':'Masters','worker_session':str(uuid.uuid4())},
                'Work in Masters project','personal','telegram','foreground')
        assert not c.store.list()
    finally:await c.close();memory.close()


async def test_existing_thread_wrong_folder_is_not_resumed(config,tmp_path):
    from thin_jarvis.adapters.codex import CodexAdapter
    adapter=CodexAdapter(config,role='worker');calls=[]
    async def connect():pass
    async def rpc(method,params):
        calls.append(method);return {'thread':{'cwd':str(tmp_path/'another-project')}}
    adapter._connect=connect;adapter._rpc=rpc
    with pytest.raises(ValueError,match='another project'):
        await adapter.validate_existing_session(str(uuid.uuid4()),str(tmp_path/'intended-project'))
    assert calls==['thread/read']


async def test_active_desktop_writer_does_not_cause_replacement_thread(config):
    from thin_jarvis.adapters.codex import CodexAdapter,CodexRPCError
    adapter=CodexAdapter(config,role='worker');calls=[]
    async def connect():pass
    async def rpc(method,params):
        calls.append(method)
        raise CodexRPCError({'code':-32600,'message':'thread test already has an active writer'})
    adapter._connect=connect;adapter._rpc=rpc
    with pytest.raises(ValueError,match='another open client'):
        await adapter.start_session(str(uuid.uuid4()),strict=True)
    assert calls==['thread/resume']
