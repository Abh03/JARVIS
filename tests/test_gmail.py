import base64
import json
import os
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from thin_jarvis.gmail import Gmail, SCOPES, execute_email, extract
from thin_jarvis.gmail_store import AccountStore, protect
from thin_jarvis.windows import ActionError


def message(ident='same', text='hello', **extra):
    return {'id':ident,'threadId':'thread1','internalDate':'100000',
            'payload':{'mimeType':'text/plain','headers':[{'name':'Subject','value':'Fixture'}],
                       'body':{'data':base64.urlsafe_b64encode(text.encode()).decode()}},**extra}


class API:
    def __init__(self, pages=None, messages=None, error=None):
        self.pages=pages or [{}];self.data=messages or {};self.error=error
        self.calls=[];self.closed=False
    def users(self):return self
    def messages(self):return self
    def threads(self):return self
    def list(self,**kw):
        self.calls.append(('list',kw));return SimpleNamespace(execute=lambda **_:self.pages.pop(0))
    def get(self,**kw):
        self.calls.append(('get',kw))
        def execute(**_):
            if self.error:raise self.error
            return self.data[kw['id']]
        return SimpleNamespace(execute=execute)
    def close(self):self.closed=True


@pytest.fixture
def gmail(config):
    config['gmail']['enabled']=True
    gmail=Gmail(config)
    for alias in ('personal','work'):
        gmail.store.save(alias,alias+'@example.com',json.dumps({'token':'fixture','scopes':SCOPES}))
    return gmail


@pytest.mark.skipif(os.name!='nt',reason='Windows credential protection')
def test_dpapi_registry_roundtrip_and_disconnect(config):
    raw=b'fixture-refresh-token-never-log'
    encrypted=protect(raw)
    assert raw not in encrypted and protect(encrypted,True)==raw
    store=AccountStore(config['service']['state_dir'])
    a=store.save('personal','Person@example.com',json.dumps({'refresh_token':raw.decode()}))
    assert store.credentials(a['id'])['refresh_token']==raw.decode()
    assert raw not in store.path.read_bytes()
    assert 'token' not in store.accounts()[0]
    assert store.resolve('PERSON@example.com')['id']==a['id']
    assert not store.disconnect('personal')['provider_revoked']
    assert not store.accounts()


def test_alias_and_mailbox_collisions_preserve_connections(gmail):
    original=gmail.store.resolve('work')
    with pytest.raises(ActionError):gmail.store.save('work','someoneelse@example.com','{}')
    with pytest.raises(ActionError):gmail.store.save('another','work@example.com','{}')
    with pytest.raises(ActionError):gmail.store.save('../escape','x@example.com','{}')
    with pytest.raises(ActionError):gmail.store.save('all','x@example.com','{}')
    assert gmail.store.resolve('work')==original


def test_search_requires_account_and_read_never_accepts_all(gmail):
    with pytest.raises(ActionError,match='Choose one'):gmail.search()
    with pytest.raises(ActionError):gmail.read('all','same')
    with pytest.raises(ActionError):gmail.read('personal','../bad')
    for invalid in (0,101,True,'5'):
        with pytest.raises(ActionError):gmail.search('personal',limit=invalid)
    for invalid in ({'action':'send'},{'action':'search','account':[]},{'action':'accounts','token':'bad'}):
        with pytest.raises(ActionError):execute_email(gmail,invalid)


def test_search_pagination_limits_sources_and_isolation(gmail,monkeypatch):
    api=API([{'messages':[{'id':'same'}],'nextPageToken':'next'},
             {'messages':[{'id':'two'},{'id':'three'}]}],
            {'same':message(),'two':message('two'),'three':message('three')})
    monkeypatch.setattr(gmail,'_api',lambda a:api)
    result=gmail.search('work','from:bank newer_than:7d',2)
    assert result['truncated'] and len(result['messages'])==2
    assert api.calls[2][1]['pageToken']=='next' and api.closed
    assert all(m['account']=='work' and 'authuser=work%40example.com' in m['source'] for m in result['messages'])
    assert result['messages'][0]['reference']==gmail.store.resolve('work')['id']+':same'


def test_cross_account_search_preserves_duplicate_message_ids_and_partial_errors(gmail,monkeypatch):
    def api(a):return API([{'messages':[{'id':'same'}]}],{'same':message(text=a['alias'])})
    monkeypatch.setattr(gmail,'_api',api)
    result=gmail.search('all','is:unread')
    assert len({m['reference'] for m in result['messages']})==2
    def partial(a):
        if a['alias']=='work':raise RuntimeError('secret-provider-error')
        return api(a)
    monkeypatch.setattr(gmail,'_api',partial)
    result=gmail.search('all','is:unread')
    assert result['partial'] and len(result['messages'])==1 and result['errors'][0]['account']=='work'
    assert 'secret-provider-error' not in json.dumps(result)


def test_total_body_budget_and_thread_truncation(gmail,monkeypatch):
    messages={str(i):message(str(i),'x'*6000) for i in range(6)}
    api=API([{'messages':[{'id':i} for i in messages]}],messages)
    monkeypatch.setattr(gmail,'_api',lambda a:api)
    result=gmail.search('personal')
    assert sum(len(m['text']) for m in result['messages'])==20000 and result['truncated']
    api=API(messages={'thread1':{'messages':list(messages.values())}})
    result=gmail.read('work','thread1',thread=True,limit=2)
    assert len(result['messages'])==2 and result['truncated'] and api.closed


def test_attachments_excluded_and_html_fallback():
    def part(mime,text,**kwargs):return {'mimeType':mime,'body':{'data':base64.urlsafe_b64encode(text.encode()).decode()},**kwargs}
    assert extract({'parts':[part('text/plain','attachment',filename='a.txt'),part('text/html','<p>Body</p><script>hidden</script>')]})=='Body'


def test_expired_token_refresh_persists_encrypted_and_reconnect_status(gmail,monkeypatch):
    from google.oauth2.credentials import Credentials
    from google.auth.exceptions import RefreshError
    creds=Mock(expired=True,refresh_token='fixture-refresh',valid=True,granted_scopes=SCOPES)
    creds.to_json.return_value=json.dumps({'token':'new-fixture','scopes':SCOPES})
    monkeypatch.setattr(Credentials,'from_authorized_user_info',lambda *a:creds)
    api=API();monkeypatch.setattr(gmail,'_api_for_credentials',lambda c:api)
    account=gmail.store.resolve('work')
    assert gmail._api(account) is api and creds.refresh.call_count==1
    assert gmail.store.credentials(account['id'])['token']=='new-fixture'
    creds.refresh.side_effect=RefreshError('private-response')
    result=gmail.search('work')
    assert result['errors'] and 'private-response' not in json.dumps(result)
    assert gmail.store.resolve('work')['status']=='reconnect required'


def test_scope_mismatch_fails_before_api_call(gmail,monkeypatch):
    gmail.store.save('work','work@example.com',json.dumps({'scopes':['https://mail.google.com/']}))
    monkeypatch.setattr(gmail,'_api_for_credentials',lambda c:pytest.fail('Must not call Gmail'))
    result=gmail.search('work')
    assert 'readonly' in result['errors'][0]['error']


def test_oauth_callback_state_origin_pkce_and_account_picker(config,monkeypatch,tmp_path):
    import wsgiref.simple_server
    from google_auth_oauthlib.flow import InstalledAppFlow
    client=tmp_path/'client.json';client.write_text('{}');config['gmail']['client_file']=str(client)
    gmail=Gmail(config);flow=Mock();flow.authorization_url.return_value=('https://accounts.google.com/fixture','expected')
    options={};outcomes=[]
    def create(*a,**kw):options.update(kw);return flow
    monkeypatch.setattr(InstalledAppFlow,'from_client_secrets_file',create)
    monkeypatch.setattr('thin_jarvis.gmail.webbrowser.open',lambda url:True)
    class Server:
        server_port=12345
        def __enter__(self):return self
        def __exit__(self,*a):pass
        def handle_request(self):
            for query,origin,status in [('state=wrong&code=bad',None,'403'),('state=expected&code=bad','http://bad','403'),('state=expected&code=good',None,'200')]:
                env={'QUERY_STRING':query,'PATH_INFO':'/','REQUEST_METHOD':'GET'}
                if origin:env['HTTP_ORIGIN']=origin
                callback(env,lambda s,h:outcomes.append(s))
                assert outcomes[-1].startswith(status)
    def server(host,port,app,handler_class):
        nonlocal callback
        assert host=='127.0.0.1' and port==0
        callback=app;return Server()
    callback=None
    monkeypatch.setattr(wsgiref.simple_server,'make_server',server)
    monkeypatch.setattr(gmail,'_save_authorization',lambda alias,creds:{'alias':alias,'email':'work@example.com'})
    assert 'work@example.com' in gmail.authorize('work')
    assert options['autogenerate_code_verifier'] is True
    assert flow.authorization_url.call_args.kwargs['prompt']=='consent select_account'
    flow.fetch_token.assert_called_once_with(code='good',timeout=20)


async def test_native_email_dispatch_and_tool_registration(config):
    from test_adapters import stream_fixture,note
    request={'id':43,'method':'item/tool/call','params':{'threadId':'session','turnId':'turn',
        'tool':'jarvis_gmail','arguments':{'action':'accounts'}}}
    adapter,events=await stream_fixture(config,[request,note('turn/completed',turn={'id':'turn','status':'completed'})])
    assert adapter.sent[0]['result']['success']
    result=json.loads(adapter.sent[0]['result']['contentItems'][0]['text'])
    assert result['accounts']==[] and not {'token','refresh_token','client_secret'} & result.keys()
    assert any(e.data.get('name')=='jarvis_gmail' for e in events)


async def test_old_sessions_rotate_once_for_gmail_tool(config):
    from thin_jarvis.adapters.codex import CodexAdapter
    adapter=CodexAdapter(config);calls=[]
    async def connect():pass
    async def rpc(method,params):calls.append((method,params));return {'thread':{'id':'new'}}
    adapter._connect=connect;adapter._rpc=rpc
    await adapter.start_session('old')
    assert calls[0][0]=='thread/start'
    assert 'jarvis_gmail' in [t['name'] for t in calls[0][1]['dynamicTools']]
    await adapter.start_session('new')
    assert calls[1][0]=='thread/resume'


async def test_failed_legacy_summary_is_not_reported_as_empty_mailbox(engine):
    engine.router.gmail.fetch_unread_today=lambda:{'messages':[],'truncated':False,'errors':[{'account':'work','error':'Reconnect required.'}]}
    events=[e async for e in engine.run("summarize today's unread emails",'failed-gmail')]
    assert events[-1]['type']=='error' and engine.adapter.calls==0
    assert not any('No unread' in e.get('text','') for e in events)
    await engine.close()


@pytest.mark.parametrize('text,allowed',[
    ('Read the email from work',True),('Find a message in my inbox',True),
    ('Read the email and send a reply',False),('Delete the message',False),
    ('Send an email to Bob',False),('Read a message then buy the item',False)])
def test_read_requests_do_not_require_send_confirmation(text,allowed):
    from thin_jarvis.router import readonly_email_request
    assert readonly_email_request(text)==allowed


async def test_read_email_request_reaches_agent(engine):
    events=[e async for e in engine.run('Read the email from work','read-email')]
    assert not any(e['type']=='confirmation' for e in events)
    assert engine.adapter.calls==1
    await engine.close()


def test_real_oauth_library_generates_pkce():
    from google_auth_oauthlib.flow import InstalledAppFlow
    from urllib.parse import parse_qs,urlsplit
    flow=InstalledAppFlow.from_client_config({'installed':{
        'client_id':'fixture.apps.googleusercontent.com','client_secret':'fixture',
        'auth_uri':'https://accounts.google.com/o/oauth2/auth','token_uri':'https://oauth2.googleapis.com/token',
        'redirect_uris':['http://localhost']}},SCOPES,autogenerate_code_verifier=True)
    url,state=flow.authorization_url(access_type='offline')
    query=parse_qs(urlsplit(url).query)
    assert state and query['code_challenge_method']==['S256'] and query['code_challenge']
    assert flow.code_verifier


def test_legacy_import_only_deletes_after_encrypted_save(config,monkeypatch):
    from google.oauth2.credentials import Credentials
    gmail=Gmail(config);path=Path(config['gmail']['token_file'])
    stored={'scopes':SCOPES,'token':'fixture','refresh_token':'fixture-refresh',
            'client_id':'fixture','client_secret':'fixture','token_uri':'https://oauth2.googleapis.com/token'}
    path.write_text(json.dumps(stored))
    creds=Credentials.from_authorized_user_info(stored,SCOPES)
    creds.expiry=None
    monkeypatch.setattr(Credentials,'from_authorized_user_info',lambda *a:creds)
    monkeypatch.setattr(gmail,'_api_for_credentials',lambda c:SimpleNamespace(
        users=lambda:SimpleNamespace(getProfile=lambda **kw:SimpleNamespace(
            execute=lambda **kw:{'emailAddress':'person@example.com'})),close=lambda:None))
    original=gmail.store.save
    monkeypatch.setattr(gmail.store,'save',lambda *a:(_ for _ in ()).throw(OSError('fixture')))
    with pytest.raises(OSError):gmail.import_legacy('personal')
    assert path.exists()
    monkeypatch.setattr(gmail.store,'save',original)
    result=gmail.import_legacy('personal')
    assert result['legacy_plaintext_removed'] and not path.exists()
    assert gmail.store.credentials(result['imported']['id'])['refresh_token']=='fixture-refresh'
