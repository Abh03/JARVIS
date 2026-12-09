import asyncio
import json
import sqlite3
from pathlib import Path

import pytest

from thin_jarvis.telegram_delivery import TelegramDelivery,MAX_DOCUMENT_BYTES
from thin_jarvis.windows import ActionError,OutcomeUnknown


@pytest.fixture
def delivery(config,tmp_path,monkeypatch):
    config['telegram'].update(enabled=True,owner_chat_id='123')
    (Path(config['service']['state_dir'])/'telegram-token').write_text('fixture-token')
    document=tmp_path/'My Resume.pdf';document.write_bytes(b'%PDF-fixture')
    calls=[];answer={'status':200,'body':{'ok':True,'result':{
        'message_id':42,'chat':{'id':123},'document':{'file_id':'uploaded'}}}}
    class Response:
        async def __aenter__(self):
            if answer.get('failure'):raise answer['failure']
            return self
        async def __aexit__(self,*args):pass
        @property
        def status(self):return answer['status']
        async def json(self):return answer['body']
    class Http:
        def __init__(self,**kwargs):assert kwargs['trust_env'] is False
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        def post(self,url,data):
            fields={field[0]['name']:field for field in data._fields}
            uploaded=fields['document']
            calls.append({'url':url,'chat_id':fields['chat_id'][2],
                'filename':uploaded[0]['filename'],'bytes':uploaded[2].read()})
            return Response()
    monkeypatch.setattr('thin_jarvis.telegram_delivery.aiohttp.ClientSession',Http)
    return TelegramDelivery(config),document,calls,answer


async def test_uploads_actual_document_to_fixed_owner_and_replay_returns_receipt(delivery):
    sender,path,calls,_=delivery
    args={'action':'send_document','path':str(path)}
    result=await sender.execute(args,'request:tool1')
    assert result=={'state':'sent','filename':'My Resume.pdf','message_id':42,
        'bytes':12,'destination':'owner private Telegram chat'}
    assert calls[0]['url'].endswith('/sendDocument')
    assert calls[0]['chat_id']=='123' and calls[0]['bytes']==path.read_bytes()
    assert calls[0]['filename']=='My Resume.pdf'
    assert await TelegramDelivery(sender.c).execute(args,'request:tool1')==result
    assert len(calls)==1 and 'fixture-token' not in json.dumps(result)


@pytest.mark.parametrize('failure',[TimeoutError('https://api.telegram.org/botfixture-token'),asyncio.CancelledError()])
async def test_uncertain_upload_is_not_retried_or_leaked(delivery,failure):
    sender,path,calls,answer=delivery;answer['failure']=failure
    args={'action':'send_document','path':str(path)}
    expected=asyncio.CancelledError if isinstance(failure,asyncio.CancelledError) else OutcomeUnknown
    with pytest.raises(expected) as error:await sender.execute(args,'one-attempt')
    assert 'fixture-token' not in str(error.value)
    with pytest.raises(OutcomeUnknown):await sender.execute(args,'one-attempt')
    assert len(calls)==1


@pytest.mark.parametrize('body',[
    {'ok':False},
    {'ok':True,'result':{'message_id':42,'chat':{'id':999},'document':{'file_id':'wrong-chat'}}},
    {'ok':True,'result':{'message_id':42,'chat':{'id':123}}},
])
async def test_success_requires_matching_document_receipt(delivery,body):
    sender,path,calls,answer=delivery;answer['body']=body
    with pytest.raises(OutcomeUnknown):await sender.execute({'action':'send_document','path':str(path)},'bad-receipt')
    assert len(calls)==1


async def test_preflight_rejects_missing_files_and_arbitrary_destinations(delivery):
    sender,path,calls,_=delivery
    for args in [
        {'action':'send_document','path':str(path),'chat_id':'999'},
        {'action':'send_document','path':'relative.pdf'},
        {'action':'send_document','path':str(path.parent)},
        {'action':'send_document','path':str(path)+'missing'},
        {'action':'send_document','path':str(path),'caption':'x'*1025},
    ]:
        with pytest.raises(ActionError):await sender.execute(args,'rejected')
    sender.c['telegram']['enabled']=False
    with pytest.raises(ActionError):await sender.execute({'action':'send_document','path':str(path)},'disabled')
    assert calls==[]


async def test_adapter_dispatches_native_telegram_tool(config,monkeypatch):
    from test_adapters import stream_fixture,note
    calls=[]
    async def execute(self,args,key):
        calls.append((args,key));return {'state':'sent','message_id':42}
    monkeypatch.setattr(TelegramDelivery,'execute',execute)
    args={'action':'send_document','path':'C:\\Documents\\CV.pdf'}
    call={'id':77,'method':'item/tool/call','params':{'threadId':'session','turnId':'turn',
        'tool':'jarvis_telegram','arguments':args}}
    adapter,events=await stream_fixture(config,[call,note('turn/completed',turn={'id':'turn','status':'completed'})])
    assert calls==[(args,'session:turn:77')]
    assert adapter.sent[0]['result']['success']
    assert any(e.type=='tool' and e.data['name']=='jarvis_telegram' and e.data['verified'] for e in events)


async def test_old_chat_gets_upload_tool_and_keeps_recent_file_context(config):
    from thin_jarvis.adapters.codex import CodexAdapter
    adapter=CodexAdapter(config);calls=[]
    async def connect():pass
    async def rpc(method,params):
        calls.append((method,params))
        if method=='thread/read':return {'thread':{'turns':[{'items':[
            {'type':'userMessage','content':[{'type':'text','text':'Find my CV'}]},
            {'type':'agentMessage','text':'Found C:\\Documents\\CV.pdf'}]}]}}
        return {'thread':{'id':'upgraded'}}
    adapter._connect=connect;adapter._rpc=rpc
    state=Path(config['service']['state_dir'])
    with sqlite3.connect(state/'native-tool-sessions.sqlite3') as db:
        db.execute('CREATE TABLE coordination_sessions_v1(session TEXT PRIMARY KEY)')
        db.execute("INSERT INTO coordination_sessions_v1 VALUES('old-chat')")
    assert await adapter.start_session('old-chat')=='upgraded'
    assert [m for m,p in calls]==['thread/read','thread/start']
    assert 'jarvis_telegram' in [t['name'] for t in calls[-1][1]['dynamicTools']]
    assert 'CV.pdf' in adapter.migrated_history['upgraded']
    await adapter.start_session('upgraded')
    assert calls[-1][0]=='thread/resume'
