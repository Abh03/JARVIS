import json
import sqlite3

import pytest

from thin_jarvis.handoffs import HandoffStore,HandoffTools


def checkpoint(**changes):
    return dict(goal='Build session management',progress='Designed shared voice and text context',
                decisions='Rotate after an hour idle',next_steps='Implement and verify rotation',**changes)


@pytest.fixture
def tools(tmp_path):
    instance=HandoffTools(tmp_path/'handoffs.sqlite3')
    yield instance
    instance.close()


def save(tools,title='Session management',session='s'):
    return tools.execute(dict(action='save',title=title,checkpoint=checkpoint()),'save where we stopped',session)


def test_durable_bounded_save_is_idempotent_and_not_a_transcript(tools):
    first=save(tools);second=save(tools)
    assert first['id']==second['id'] and second['version']==1
    assert tools.store.search('personal')['total']==1
    other=HandoffStore(tools.store.db.execute('PRAGMA database_list').fetchone()[2])
    try:assert other.load('personal',first['id'])['checkpoint']==checkpoint()
    finally:other.close()
    assert set(first['checkpoint'])=={'goal','progress','decisions','next_steps'}


@pytest.mark.parametrize('owner',[
    'What is a black hole?',
    'How do I save a handoff?',
    'Do not save this',
])
def test_no_save_without_explicit_current_owner_intent(tools,owner):
    with pytest.raises(ValueError):
        tools.execute(dict(action='save',title='Random question',checkpoint=checkpoint()),owner,'s')
    assert tools.store.search('personal')['total']==0


def test_save_accepts_natural_continue_later_instruction(tools):
    request='I want to continue this later'
    result=tools.execute(dict(action='save',title='Session management',checkpoint=checkpoint()),request,'s')
    assert result['saved']

def test_save_with_unrelated_no_file_writes_constraint(tools):
    request='Save a handoff titled Timer. Goal: build a timer. Do not write files or execute task steps.'
    assert tools.execute(dict(action='save',title='Timer',checkpoint=checkpoint()),request,'s')['saved']


def test_search_is_small_and_scoped_and_no_match_does_not_pick_latest(tools):
    first=save(tools)
    assert tools.store.search('personal','astronomy')['matches']==[]
    assert tools.store.search('telegram')['matches']==[]
    result=tools.execute(dict(action='search',query='session management'),'resume session management','new')
    assert result['matches'][0]['id']==first['id'] and not result['ambiguous']
    assert 'checkpoint' not in json.dumps(result)
    loaded=tools.execute(dict(action='load',id=first['id']),'resume session management','new')
    assert loaded['data_only'] and loaded['checkpoint']==checkpoint()


def test_ambiguous_search_requires_owner_choice_and_cannot_be_narrowed_by_model(tools):
    save(tools,'JARVIS sessions');save(tools,'JARVIS speech')
    request='resume JARVIS'
    result=tools.execute(dict(action='search',query='JARVIS'),request,'s')
    assert result['ambiguous'] and result['total']==2
    ident=result['matches'][0]['id']
    narrowed=tools.execute(dict(action='search',query=result['matches'][0]['title']),request,'s')
    assert narrowed==result
    with pytest.raises(ValueError,match='Ambiguous'):
        tools.execute(dict(action='load',id=ident),request,'s')
    loaded=tools.execute(dict(action='load',id=ident),'first one','s')
    assert loaded['id']==ident


def test_specific_title_disambiguates_and_updates_require_version(tools):
    first=save(tools,'JARVIS sessions');save(tools,'JARVIS speech')
    result=tools.execute(dict(action='search',query='JARVIS sessions'),'resume JARVIS sessions','s')
    assert result['total']==1
    tools.execute(dict(action='load',id=first['id']),'resume JARVIS sessions','s')
    changed=checkpoint();changed['progress']='Implemented the rotation'
    with pytest.raises(ValueError,match='version'):
        tools.store.save('personal',first['title'],changed,first['id'],0)
    updated=tools.store.save('personal',first['title'],changed,first['id'],1)
    assert updated['version']==2
    with pytest.raises(ValueError):tools.store.remove('personal',first['id'],1)
    assert tools.store.load('personal',first['id'])['version']==2


def test_complete_and_discard_remove_only_loaded_task(tools):
    first=save(tools,'Sessions');second=save(tools,'Speech')
    with pytest.raises(ValueError):
        tools.execute(dict(action='complete',id=first['id'],version=1),'done','s')
    tools.execute(dict(action='search',query='Sessions'),'resume Sessions','s')
    tools.execute(dict(action='load',id=first['id']),'resume Sessions','s')
    assert tools.execute(dict(action='complete',id=first['id'],version=1),'done','s')['removed']
    assert tools.store.search('personal')['matches'][0]['id']==second['id']
    tools.execute(dict(action='search',query='Speech'),'discard the Speech handoff','s')
    tools.execute(dict(action='load',id=second['id']),'discard the Speech handoff','s')
    with pytest.raises(ValueError):
        tools.execute(dict(action='discard',id=second['id'],version=1),'what time is it','s')
    assert tools.execute(dict(action='discard',id=second['id'],version=1),'discard it','s')['removed']
    assert tools.store.search('personal')['total']==0


def test_invalid_or_sensitive_content_and_unknown_arguments_rejected(tools):
    for bad in [dict(goal='unfinished'),dict(checkpoint(),next_steps='x'*2401),dict(checkpoint(),goal='api_key = abc')]:
        with pytest.raises(ValueError):tools.store.save('personal','Task',bad)
    with pytest.raises(ValueError):tools.execute({'action':'search','unexpected':True},'list tasks','s')
    assert tools.store.search('personal')['total']==0


def test_storage_failure_cannot_confirm_a_save(tools):
    tools.store.db.execute('PRAGMA query_only=ON')
    with pytest.raises(sqlite3.OperationalError):save(tools)


async def test_handoff_requests_never_route_to_fact_memory(engine):
    for request in ['forget the timer handoff','forget saved handoffs','forget checkpoints','remember handoff = unfinished work']:
        assert engine.router.route(request)[0]=='ai'
    await engine.close()


def test_runtime_session_reference_is_durable_scoped_and_versioned(tools):
    ref={'thread_id':'thread-a','workspace':'C:/work','host':'machine'}
    args=dict(action='save',title='Linked task',checkpoint=checkpoint())
    first=tools.execute(args,'save where we stopped','thread-a',codex_session=ref)
    path=tools.store.db.execute('PRAGMA database_list').fetchone()[2]
    tools.store.close()
    tools.store=HandoffStore(path)
    assert tools.store.load('personal',first['id'])['codex_session']==ref
    assert tools.store.search('other')['total']==0
    assert 'thread-a' not in json.dumps(tools.store.search('personal'))
    args.update(id=first['id'],version=1)
    second=tools.execute(args,'save where we stopped','thread-b',codex_session={**ref,'thread_id':'thread-b'})
    assert second['version']==2 and second['codex_session']['thread_id']=='thread-b'
    with pytest.raises(ValueError):
        tools.execute({**args,'codex_session':ref},'save where we stopped','thread-a')


def test_legacy_database_migrates_without_losing_checkpoint(tmp_path):
    path=tmp_path/'legacy.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE handoffs(id TEXT PRIMARY KEY,scope TEXT,title TEXT,title_key TEXT,checkpoint TEXT,version INTEGER,created REAL,updated REAL,UNIQUE(scope,title_key))')
        db.execute('INSERT INTO handoffs VALUES(?,?,?,?,?,?,?,?)',('old','personal','Old task','old task',json.dumps(checkpoint()),1,0,0))
    store=HandoffStore(path)
    try:
        assert store.load('personal','old')['codex_session'] is None
        assert store.load('personal','old')['checkpoint']==checkpoint()
        assert store.save('personal','New task',checkpoint())['version']==1
    finally:store.close()
