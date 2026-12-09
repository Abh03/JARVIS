import asyncio
import tomllib
from pathlib import Path
import pytest
from thin_jarvis.telegram_setup import paired_owner,configured_text
from thin_jarvis.telegram import allowed,reply_parts,poll


def message(text='/start secret',owner=123):
    return {'update_id':10,'message':{'text':text,'chat':{'id':owner,'type':'private'},'from':{'id':owner,'is_bot':False}}}


def test_pairing_requires_nonce_private_chat_and_matching_sender():
    update=message()
    assert paired_owner(update,'secret')=='123'
    assert paired_owner(update,'different') is None
    update['message']['from']['id']=456
    assert paired_owner(update,'secret') is None
    assert not allowed(update,'123')
    update=message();update['message']['chat']['type']='group'
    assert paired_owner(update,'secret') is None


def test_setup_preserves_all_other_configuration():
    from thin_jarvis.config import ROOT
    original=(ROOT/'config.example.toml').read_text()
    result=tomllib.loads(configured_text(original,'123'))
    expected=tomllib.loads(original);expected['telegram'].update(enabled=True,owner_chat_id='123')
    assert result==expected


def test_long_unicode_reply_is_complete_and_within_telegram_limit():
    text='😀'*5000+' end'
    parts=reply_parts(text)
    assert ''.join(parts)==text
    assert all(len(part.encode('utf-16-le'))//2<=4096 for part in parts)


async def test_poll_recovers_network_and_delivery_failure_without_replaying(config,monkeypatch):
    import thin_jarvis.telegram as module
    state=Path(config['service']['state_dir']);(state/'telegram-token').write_text('fixture')
    (state/'telegram-offset').write_text('0');config['telegram']['owner_chat_id']='123'
    calls=[];polls=[];sleeps=[]
    class Response:
        def __init__(self,value):self.value=value
        async def __aenter__(self):
            if isinstance(self.value,Exception):raise self.value
            return self
        async def __aexit__(self,*args):pass
        async def json(self):return self.value
    class Http:
        def __init__(self,**kwargs):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        def post(self,url,json):
            if url.endswith('sendMessage'):return Response(OSError('uncertain delivery'))
            polls.append(json['offset'])
            if len(polls)==1:return Response(OSError('offline'))
            if len(polls)==2:return Response({'ok':True,'result':[message('time')]})
            raise asyncio.CancelledError()
    class Local:
        def __init__(self,c):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def ask(self,text,channel):
            calls.append((text,channel));yield {'type':'text','text':'12:00'}
    async def sleep(seconds):sleeps.append(seconds)
    monkeypatch.setattr(module.aiohttp,'ClientSession',Http)
    monkeypatch.setattr(module,'Client',Local)
    monkeypatch.setattr(module.asyncio,'sleep',sleep)
    with pytest.raises(asyncio.CancelledError):await poll(config)
    assert calls==[('time','telegram')]
    assert polls==[0,0,11] and sleeps==[2]
    assert (state/'telegram-offset').read_text()=='11'


@pytest.mark.parametrize('fail_part',[None,2])
async def test_email_confirmation_enabled_only_after_complete_telegram_delivery(config,monkeypatch,fail_part):
    import thin_jarvis.telegram as module
    state=Path(config['service']['state_dir']);(state/'telegram-token').write_text('fixture')
    (state/'telegram-offset').write_text('0');config['telegram']['owner_chat_id']='123'
    sends=[];acknowledgements=[];polled=False
    class Response:
        def __init__(self,value):self.value=value
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def json(self):return self.value
    class Http:
        def __init__(self,**kwargs):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        def post(self,url,json):
            nonlocal polled
            if url.endswith('sendMessage'):
                sends.append(json['text'])
                return Response({'ok':len(sends)!=fail_part})
            if polled:raise asyncio.CancelledError()
            polled=True
            return Response({'ok':True,'result':[message('Draft my email')]})
    class Local:
        def __init__(self,c):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*args):pass
        async def ask(self,text,channel):
            yield {'type':'text','text':'x'*5000,'email_review_id':'a'*32}
            yield {'type':'completion','status':'completed'}
        async def request(self,method,path,data):
            acknowledgements.append((method,path,data,len(sends)))
    monkeypatch.setattr(module.aiohttp,'ClientSession',Http)
    monkeypatch.setattr(module,'Client',Local)
    with pytest.raises(asyncio.CancelledError):await poll(config)
    if fail_part:assert not acknowledgements and len(sends)==fail_part
    else:
        assert ''.join(sends)=='x'*5000
        assert acknowledgements==[('POST','/gmail/review-delivered',
            {'operation_id':'a'*32,'channel':'telegram'},3)]
