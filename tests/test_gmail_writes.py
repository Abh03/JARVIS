import base64
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from email import policy
from email.parser import BytesParser
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from thin_jarvis.gmail import Gmail, SCOPES, WRITE_SCOPES, EMAIL_TOOL, execute_email
from thin_jarvis.windows import ActionError, OutcomeUnknown


class API:
    def __init__(self):
        self.calls=[];self.closed=False;self.failure=None;self.counter=0;self.raw=None
        self.reply_headers=[{'name':'Message-ID','value':'<original@example.com>'},{'name':'Subject','value':'Meeting'}]
    def users(self):return self
    def messages(self):return self
    def drafts(self):return self
    def labels(self):return self
    def get(self,**kwargs):
        self.calls.append(('get',kwargs))
        return SimpleNamespace(execute=lambda **kw:{'id':kwargs['id'],'threadId':'thread1',
            'labelIds':['INBOX','UNREAD'],'payload':{'headers':self.reply_headers}})
    def list(self,**kwargs):
        self.calls.append(('list',kwargs))
        return SimpleNamespace(execute=lambda **kw:{'labels':[{'id':'Label_1','name':'Work','type':'user'},{'id':'INBOX','name':'INBOX','type':'system'}]})
    def _write(self,method,kwargs):
        def execute(**opts):
            assert opts=={'num_retries':0}
            self.calls.append((method,kwargs));self.counter+=1
            if self.failure:raise self.failure
            if method=='send':self.raw=kwargs['body'];return {'id':'sent1','threadId':'thread1'}
            if method=='create':
                if 'message' in kwargs['body']:return {'id':'draft1','message':{'id':'draftmsg1'}}
                return {'id':'Label_new','name':kwargs['body']['name']}
            labels={'INBOX','UNREAD'}
            if method=='modify':
                labels.update(kwargs['body']['addLabelIds']);labels-=set(kwargs['body']['removeLabelIds'])
            if method=='trash':labels.add('TRASH')
            if method=='untrash':labels.discard('TRASH')
            return {'id':kwargs['id'],'labelIds':list(labels)}
        return SimpleNamespace(execute=execute)
    def send(self,**kw):return self._write('send',kw)
    def create(self,**kw):return self._write('create',kw)
    def modify(self,**kw):return self._write('modify',kw)
    def trash(self,**kw):return self._write('trash',kw)
    def untrash(self,**kw):return self._write('untrash',kw)
    def close(self):self.closed=True


@pytest.fixture
def integration(config,monkeypatch):
    config['gmail']['enabled']=True
    gmail=Gmail(config);api=API()
    gmail.store.save('work','work@example.com',json.dumps({'token':'fixture','scopes':WRITE_SCOPES}))
    gmail.store.save('personal','personal@example.com',json.dumps({'token':'fixture','scopes':SCOPES}))
    monkeypatch.setattr(gmail,'_api',lambda account:api)
    return gmail,api


def send_proposal(gmail,**kwargs):
    return execute_email(gmail,{'action':'prepare_send','account':'work','to':['friend@example.com'],
        'subject':'Hello','body':'Private Unicode body: नमस्ते',**kwargs})


def test_prepare_is_encrypted_and_never_sends_then_commit_once(integration):
    gmail,api=integration
    preview=send_proposal(gmail,cc=['copy@example.com'],bcc=['hidden@example.com'])
    ident=preview['operation_id']
    assert not api.calls and preview['preview']['email']=='work@example.com'
    assert preview['confirmation_command']=='confirm gmail '+ident
    assert 'Private Unicode body' not in gmail.writes.path.read_bytes().decode('latin1')
    result=gmail.writes.commit(ident)
    assert result['state']=='succeeded' and api.counter==1 and 'delivery not verified' in result['result']['status']
    decoded=BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(api.raw['raw']))
    assert decoded['From']=='work@example.com' and decoded['To']=='friend@example.com'
    assert decoded['Cc']=='copy@example.com' and decoded['Bcc']=='hidden@example.com'
    assert 'नमस्ते' in decoded.get_content()
    with pytest.raises(ActionError):gmail.writes.commit(ident)
    assert api.counter==1 and gmail.writes.status(ident)['state']=='succeeded'


def test_expiry_scope_binding_and_cancel(integration):
    gmail,api=integration;ident=send_proposal(gmail)['operation_id']
    with pytest.raises(ActionError):gmail.writes.commit(ident,'telegram')
    assert gmail.writes.status(ident)['state']=='pending'
    gmail.writes.cancel(ident)
    with pytest.raises(ActionError):gmail.writes.commit(ident)
    ident=send_proposal(gmail)['operation_id']
    with gmail.writes.db() as db:db.execute('UPDATE operations SET expires=0 WHERE id=?',(ident,))
    with pytest.raises(ActionError):gmail.writes.commit(ident)
    assert gmail.writes.status(ident)['state']=='expired' and api.counter==0


def test_writes_reject_readonly_ambiguous_and_all_accounts(integration):
    gmail,api=integration
    for account in ('personal','','all'):
        with pytest.raises(ActionError):send_proposal(gmail,account=account)
    assert not api.calls
    assert 'commit' not in EMAIL_TOOL['inputSchema']['properties']['action']['enum']
    with pytest.raises(ActionError):execute_email(gmail,{'action':'commit','id':'a'*32})


@pytest.mark.parametrize('changes',[
    {'to':[]},{'to':['victim@example.com\r\nBcc: hidden@example.com']},
    {'to':['Name <friend@example.com>']},{'to':['not-an-address']},
    {'subject':'hi\nBcc: x@example.com'},{'body':''},{'body':'x'*100001}])
def test_message_validation_before_write(integration,changes):
    gmail,api=integration
    with pytest.raises(ActionError):send_proposal(gmail,**changes)
    assert api.counter==0


def test_reply_thread_headers_and_draft_creation(integration):
    gmail,api=integration
    preview=send_proposal(gmail,action='prepare_draft',reply_to_id='original1',subject='')
    assert api.counter==0 and preview['preview']['subject']=='Re: Meeting'
    raw=gmail.writes._raw(preview['preview'])
    decoded=BytesParser(policy=policy.default).parsebytes(base64.urlsafe_b64decode(raw['raw']))
    assert raw['threadId']=='thread1' and decoded['In-Reply-To']=='<original@example.com>'
    assert decoded['References']=='<original@example.com>'
    result=gmail.writes.commit(preview['operation_id'])
    assert result['result']['id']=='draft1' and api.counter==1


@pytest.mark.parametrize('operation',['archive','unarchive','mark_read','mark_unread','star','unstar','trash','untrash','add_label','remove_label'])
def test_mailbox_operations_are_preflighted_exact_and_verified(integration,operation):
    gmail,api=integration
    arguments={'action':'prepare_modify','account':'work','operation':operation,'message_ids':['first','second']}
    if operation in {'add_label','remove_label'}:arguments['label_ids']=['Label_1']
    preview=execute_email(gmail,arguments)
    assert api.counter==0 and [m['id'] for m in preview['preview']['targets']]==['first','second']
    result=gmail.writes.commit(preview['operation_id'])
    assert result['result']['completed_message_ids']==['first','second'] and api.counter==2


def test_label_creation_and_reject_system_labels(integration):
    gmail,api=integration
    preview=execute_email(gmail,{'action':'prepare_label','account':'work','label_name':'Projects/JARVIS'})
    assert api.counter==0
    assert gmail.writes.commit(preview['operation_id'])['result']['id']=='Label_new'
    with pytest.raises(ActionError):execute_email(gmail,{'action':'prepare_modify','account':'work',
        'operation':'add_label','message_ids':['first'],'label_ids':['INBOX']})


def test_timeout_is_consumed_and_survives_process_restart(integration,config):
    gmail,api=integration;ident=send_proposal(gmail)['operation_id']
    api.failure=TimeoutError('private transport detail')
    with pytest.raises(OutcomeUnknown,match='uncertain'):gmail.writes.commit(ident)
    assert api.counter==1 and gmail.writes.status(ident)['state']=='uncertain'
    restarted=Gmail(config)
    with pytest.raises(ActionError):restarted.writes.commit(ident)
    assert api.counter==1
    assert 'private transport detail' not in json.dumps(gmail.writes.status(ident))


def test_concurrent_confirmations_never_duplicate_send(integration):
    gmail,api=integration;ident=send_proposal(gmail)['operation_id'];barrier=threading.Barrier(2)
    def commit():
        barrier.wait()
        try:return gmail.writes.commit(ident)['state']
        except ActionError:return 'blocked'
    with ThreadPoolExecutor(max_workers=2) as pool:results=list(pool.map(lambda _:commit(),range(2)))
    assert sorted(results)==['blocked','succeeded'] and api.counter==1


def test_disconnected_mailbox_cannot_execute_old_proposal(integration):
    gmail,api=integration;ident=send_proposal(gmail)['operation_id']
    gmail.store.disconnect('work')
    with pytest.raises(ActionError):gmail.writes.commit(ident)
    assert api.counter==0 and gmail.writes.status(ident)['state']=='failed'


def test_partial_batch_records_completed_messages_without_replay(integration):
    gmail,api=integration
    proposal=execute_email(gmail,{'action':'prepare_modify','account':'work','operation':'archive','message_ids':['first','second']})
    original=api.modify
    def modify(**kwargs):
        if kwargs['id']=='second':return SimpleNamespace(execute=lambda **kw:(_ for _ in ()).throw(TimeoutError()))
        return original(**kwargs)
    api.modify=modify
    with pytest.raises(OutcomeUnknown):gmail.writes.commit(proposal['operation_id'])
    result=gmail.writes.status(proposal['operation_id'])
    assert result['state']=='uncertain' and result['result']['completed_message_ids']==['first']
    with pytest.raises(ActionError):gmail.writes.commit(proposal['operation_id'])
    assert api.counter==1


def test_native_transport_disables_retries_and_redirects(config,monkeypatch):
    from google.auth.transport.requests import AuthorizedSession
    from google.oauth2.credentials import Credentials
    calls=[]
    def request(self,method,url,**kwargs):
        calls.append(kwargs)
        assert self._max_refresh_attempts==0
        assert self.get_adapter(url).max_retries.total==0
        return SimpleNamespace(headers={},status_code=200,content=b'{"id":"fixture"}')
    monkeypatch.setattr(AuthorizedSession,'request',request)
    api=Gmail(config)._api_for_credentials(Credentials('fixture-token'))
    try:
        assert api.users().messages().send(userId='me',body={'raw':'fixture'}).execute(num_retries=0)['id']=='fixture'
        assert len(calls)==1 and calls[0]['timeout']==20 and calls[0]['allow_redirects'] is False
    finally:api.close()


async def test_confirmation_is_local_and_not_synthesized_by_alias(engine):
    calls=[]
    def commit(ident,scope):calls.append((ident,scope));return {'state':'succeeded'}
    engine.router.gmail.writes.commit=commit
    ident='a'*32
    engine.c['aliases']['do it']='confirm gmail '+ident
    assert engine.router.route('do it')[0]!='gmail-commit'
    events=[e async for e in engine.run('confirm gmail '+ident,'owner-confirm',channel='voice')]
    assert calls==[(ident,'personal')] and engine.adapter.calls==0
    assert events[-1]['status']=='completed'
    await engine.close()


async def test_send_request_prepares_without_generic_confirmation(engine):
    events=[e async for e in engine.run('Send an email from work to friend@example.com','prepare-request')]
    assert not any(e['type']=='confirmation' for e in events) and engine.adapter.calls==1
    events=[e async for e in engine.run('Send an email and delete files','mixed')]
    assert not any(e['type']=='confirmation' for e in events) and engine.adapter.calls==2
    events=[e async for e in engine.run('Send a message via Telegram','other-service')]
    assert not any(e['type']=='confirmation' for e in events) and engine.adapter.calls==3
    await engine.close()


def test_readwrite_and_readonly_authorization_scopes(config,monkeypatch,tmp_path):
    # The setup defaults to modify; explicitly read-only accounts remain supported.
    gmail=Gmail(config)
    gmail.store.save('work','work@example.com',json.dumps({'scopes':WRITE_SCOPES}))
    gmail.store.save('personal','personal@example.com',json.dumps({'scopes':SCOPES}))
    accounts=gmail.accounts()['accounts']
    assert {a['alias']:a['write_access'] for a in accounts}=={'personal':False,'work':True}
    assert gmail.accounts()['authorization_access']=='read-write'


def test_account_registry_migrates_existing_schema(config):
    import sqlite3
    from thin_jarvis.gmail_store import AccountStore,protect
    path=Path(config['service']['state_dir'])/'gmail-accounts.sqlite3'
    with sqlite3.connect(path) as db:
        db.execute('CREATE TABLE accounts(id TEXT PRIMARY KEY,alias TEXT UNIQUE,email TEXT UNIQUE,token BLOB,status TEXT)')
        db.execute('INSERT INTO accounts VALUES(?,?,?,?,?)',('existing','work','work@example.com',protect(json.dumps({'scopes':SCOPES}).encode()),'connected'))
    store=AccountStore(config['service']['state_dir'])
    assert store.resolve('work')['id']=='existing'
    assert store.credentials('existing')['scopes']==SCOPES
    store.update('existing',json.dumps({'scopes':WRITE_SCOPES}))
    assert store.resolve('work')['scopes']==WRITE_SCOPES


def test_expanded_scope_saved_only_when_exactly_granted(config,monkeypatch):
    gmail=Gmail(config);api=Mock()
    api.users.return_value.getProfile.return_value.execute.return_value={'emailAddress':'work@example.com'}
    monkeypatch.setattr(gmail,'_api_for_credentials',lambda c:api)
    creds=Mock(scopes=WRITE_SCOPES,granted_scopes=WRITE_SCOPES,refresh_token='fixture')
    creds.to_json.return_value=json.dumps({'scopes':WRITE_SCOPES,'token':'fixture'})
    account=gmail._save_authorization('work',creds)
    assert account['scopes']==WRITE_SCOPES
    creds.granted_scopes=['https://mail.google.com/']
    with pytest.raises(ActionError):gmail._save_authorization('work',creds)


def test_crash_after_claim_is_never_replayed(integration):
    gmail,api=integration;ident=send_proposal(gmail)['operation_id']
    with gmail.writes.db() as db:db.execute("UPDATE operations SET state='executing' WHERE id=?",(ident,))
    with pytest.raises(ActionError):gmail.writes.commit(ident)
    assert api.counter==0 and gmail.writes.status(ident)['state']=='executing'


def test_rejected_write_records_failure_without_retry(integration):
    from googleapiclient.errors import HttpError
    import httplib2
    gmail,api=integration;ident=send_proposal(gmail)['operation_id']
    api.failure=HttpError(httplib2.Response({'status':'403'}),b'{"error":{"message":"fixture"}}')
    with pytest.raises(ActionError):gmail.writes.commit(ident)
    assert gmail.writes.status(ident)['state']=='failed' and api.counter==1
    with pytest.raises(ActionError):gmail.writes.commit(ident)
    assert api.counter==1


def test_empty_label_response_uses_readback_without_rewriting(integration):
    gmail,api=integration
    preview=execute_email(gmail,{'action':'prepare_modify','account':'work','operation':'archive','message_ids':['first']})
    api.modify=lambda **kw:SimpleNamespace(execute=lambda **kw:{'id':'first'})
    reads=[]
    def get(**kw):
        reads.append(kw)
        return SimpleNamespace(execute=lambda **kw:{'id':'first'})
    api.get=get
    assert gmail.writes.commit(preview['operation_id'])['state']=='succeeded'
    assert len(reads)==1 and reads[0]['fields']=='id,labelIds'


def test_failed_readback_after_write_stays_uncertain(integration):
    from googleapiclient.errors import HttpError
    import httplib2
    gmail,api=integration
    preview=execute_email(gmail,{'action':'prepare_modify','account':'work','operation':'archive','message_ids':['first']})
    api.modify=lambda **kw:SimpleNamespace(execute=lambda **kw:{'id':'first'})
    error=HttpError(httplib2.Response({'status':'404'}),b'{}')
    api.get=lambda **kw:SimpleNamespace(execute=lambda **kw:(_ for _ in ()).throw(error))
    with pytest.raises(OutcomeUnknown):gmail.writes.commit(preview['operation_id'])
    assert gmail.writes.status(preview['operation_id'])['state']=='uncertain'


async def test_short_confirmation_requires_delivered_preview_and_sends_once(engine,integration):
    from thin_jarvis.adapters.base import Event
    gmail,api=integration;engine.router.gmail=gmail
    async def submit(session,text,memory):
        proposal=execute_email(gmail,{'action':'prepare_send','account':'work',
            'to':['friend@example.com'],'cc':['copy@example.com'],'bcc':['hidden@example.com'],
            'subject':'Reviewed subject','body':'Complete reviewed body'},'telegram')
        yield Event('gmail_send_preview',data={'operation_id':proposal['operation_id']})
        yield Event('completion',data={'status':'completed'})
    engine.adapter.submit=submit
    try:
        events=[e async for e in engine.run('Send an email --confirm','draft',channel='telegram',confirmed=True)]
        assert api.counter==0
        preview=next(e for e in events if e.get('email_review_id'))
        assert all(value in preview['text'] for value in ['work@example.com','friend@example.com',
            'copy@example.com','hidden@example.com','Reviewed subject','Complete reviewed body','--confirm'])
        events=[e async for e in engine.run('--confirm','undelivered',channel='telegram')]
        assert any(e['type']=='error' for e in events) and api.counter==0
        gmail.writes.mark_reviewed(preview['email_review_id'],'telegram')
        events=[e async for e in engine.run('--confirm','wrong-channel',channel='local')]
        assert any(e['type']=='error' for e in events) and api.counter==0
        events=[e async for e in engine.run('--confirm','send',channel='telegram')]
        assert events[-1]['status']=='completed' and api.counter==1
        events=[e async for e in engine.run('--confirm','repeat',channel='telegram')]
        assert any(e['type']=='error' for e in events) and api.counter==1
    finally:await engine.close()


def test_short_confirmation_is_invalidated_by_edit_expiry_and_cancel(integration):
    import time
    gmail,api=integration
    first=send_proposal(gmail)['operation_id'];gmail.writes.mark_reviewed(first)
    second=send_proposal(gmail,body='Edited body')['operation_id']
    with pytest.raises(ActionError):gmail.writes.confirm_reviewed()
    gmail.writes.mark_reviewed(second)
    with gmail.writes.db() as db:db.execute('UPDATE operations SET expires=? WHERE id=?',(time.time()-1,second))
    with pytest.raises(ActionError):gmail.writes.confirm_reviewed()
    third=send_proposal(gmail)['operation_id'];gmail.writes.mark_reviewed(third);gmail.writes.cancel(third)
    with pytest.raises(ActionError):gmail.writes.confirm_reviewed()
    assert api.counter==0


@pytest.mark.parametrize('arguments',[
    {'action':'prepare_draft','to':['friend@example.com'],'subject':'Saved draft','body':'Draft body'},
    {'action':'prepare_label','label_name':'Requested label'},
    {'action':'prepare_modify','operation':'archive','message_ids':['first']},
])
def test_non_send_gmail_actions_execute_without_confirmation(integration,arguments):
    gmail,api=integration
    result=execute_email(gmail,{'account':'work',**arguments},auto_apply=True)
    assert result['state']=='succeeded' and api.counter==1
    assert result['result']['kind']!='send'


def test_auto_apply_never_sends_email(integration):
    gmail,api=integration
    result=execute_email(gmail,{'action':'prepare_send','account':'work','to':['friend@example.com'],
        'subject':'Hello','body':'Needs review'},auto_apply=True)
    assert result['state']=='pending_owner_confirmation' and api.counter==0
    with pytest.raises(ActionError):gmail.writes.confirm_reviewed()
