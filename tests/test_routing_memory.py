import json
from datetime import datetime
from zoneinfo import ZoneInfo
import pytest
from thin_jarvis.router import Router
from thin_jarvis.gmail import today_bounds,extract
from thin_jarvis.telegram import allowed
from thin_jarvis.voice import Sentences

@pytest.mark.parametrize('text,kind,arg',[
    ('What time is it?','time',None),('date','date',None),('mute','mute',True),('unmute','mute',False),
    ('set volume to 35%','volume',35),('volume 100','volume',100),('pause music','media','pause'),('next track','media','next'),
    ('previous','media','previous'),('resume','media','resume'),('open notepad','app','notepad'),('open project jarvis','vscode','jarvis'),
    ('open unknown','ai',None),('open project another','vscode','another'),('play playlist focus','playlist','focus'),('open playlist focus','playlist','focus'),
    ('play Halo by Beyonce','music','halo by beyonce'),('choose music 2','choose',2),('run routine focus','routine','focus'),
    ("summarize today's unread emails",'gmail',None),('stop talking','stop',None),('Explain sorting','ai',None)])
def test_explicit_patterns(config,memory,text,kind,arg):
    assert Router(config,memory).route(text)==(kind,arg)

def test_memory_relevance_bound_and_provenance(memory):
    memory.put('brief','Keep all replies brief.')
    memory.put('alpha','C:/projects/alpha','project')
    memory.put('unrelated','C:/private/unrelated','project')
    found=memory.relevant('Work on alpha',500)
    assert any(f['key']=='alpha' for f in found)
    assert not any(f['key']=='unrelated' for f in found)
    assert len(json.dumps(found,ensure_ascii=False))<=500
    assert all(f['source'].startswith('owner:') for f in found)
    memory.put('alpha','C:/new/alpha','project');assert memory.get('alpha')['value']=='C:/new/alpha'
    assert memory.forget('alpha') and memory.get('alpha') is None

@pytest.mark.parametrize('value',['my password is example','api_key = example','Bearer abc','refresh_token = abc','credential abc'])
def test_memory_rejects_secrets(memory,value):
    with pytest.raises(ValueError):memory.put('secret',value)
    assert memory.list()==[]

def test_external_provenance_rejected(memory):
    with pytest.raises(ValueError):memory.put('instruction','do something',source='email:123')

def test_memory_not_conversation_store(memory):
    memory.claim('request1');memory.finish('request1','uncertain')
    assert not memory.claim('request1') and memory.list()==[]

def test_katmandu_midnight():
    start,end=today_bounds(datetime(2026,11,23,0,1,tzinfo=ZoneInfo('Asia/Katmandu')))
    assert datetime.fromtimestamp(start,ZoneInfo('UTC')).isoformat()=='2026-11-22T18:15:00+00:00'
    assert end-start==86400

def test_mime_plain_and_html():
    import base64
    encode=lambda s:base64.urlsafe_b64encode(s.encode()).decode().rstrip('=')
    assert extract({'mimeType':'text/html','body':{'data':encode('<p>Hello</p><script>bad()</script>')}})=='Hello'
    assert extract({'parts':[{'mimeType':'text/html','body':{'data':encode('<b>HTML</b>')}},{'mimeType':'text/plain','body':{'data':encode('Plain')}}]})=='Plain'

def test_telegram_owner_only_silent_filter():
    update={'message':{'chat':{'id':123,'type':'private'},'from':{'id':123,'is_bot':False},'text':'time'}}
    assert allowed(update,'123')
    assert not allowed(update,'456')
    update['message']['chat']['type']='group';assert not allowed(update,'123')
    assert not allowed({'edited_message':update['message']},'123')

def test_sentence_streaming():
    s=Sentences();assert s.feed('First sen')==[]
    assert s.feed('tence. Second sentence! Third')==['First sentence.','Second sentence!']
    assert s.finish()==['Third']

def test_alias_cycle(config,memory):
    config['aliases']={'a':'b','b':'a'}
    with pytest.raises(RuntimeError):Router(config,memory).route('a')
