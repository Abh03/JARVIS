import asyncio
import json
import threading
from pathlib import Path
from types import SimpleNamespace

import pytest

from thin_jarvis.voice_email import VoiceEmailReview,confirms_email,email_preview_text
from thin_jarvis.windows import ActionError


@pytest.mark.parametrize('text',['Confirm, send email.','confirm send the email','Confirm send this email!'])
def test_explicit_confirmation_phrases(text):assert confirms_email(text)


@pytest.mark.parametrize('text',['yes','send it','do not confirm send email','email body: confirm send email','confirm gmail abc'])
def test_other_phrases_are_not_confirmation(text):assert not confirms_email(text)


def test_binding_requires_finished_playback_and_is_consumed_once():
    review=VoiceEmailReview();ident='a'*32
    for status in ('queued','failed','cancelled'):
        review.arm(ident,SimpleNamespace(playback_status=status));assert review.consume() is None
    review.arm(ident,SimpleNamespace(playback_status='completed'))
    assert review.consume()=='confirm gmail '+ident and review.consume() is None
    review.arm(ident,SimpleNamespace(playback_status='completed'));review.clear()
    assert review.consume() is None
    assert email_preview_text('Hello','Message body')=='Subject: Hello\nBody: Message body'


async def test_send_result_has_concise_speech_and_full_text(engine):
    result={'state':'succeeded','operation_id':'a'*32,'result':{'kind':'send','id':'messageid','status':'accepted by Gmail; delivery not verified'}}
    engine.router.gmail.writes.commit=lambda ident,scope:result
    events=[e async for e in engine.run('confirm gmail '+'a'*32,'confirmed')]
    text=next(e for e in events if e['type']=='text')
    assert text['speech_text']=='Email sent.' and text['verified']
    assert 'messageid' in text['text'] and engine.adapter.calls==0
    await engine.close()


async def test_uncertain_send_never_gets_sent_speech(engine):
    from thin_jarvis.windows import OutcomeUnknown
    def commit(*a):raise OutcomeUnknown('Unknown send result')
    engine.router.gmail.writes.commit=commit
    events=[e async for e in engine.run('confirm gmail '+'a'*32,'uncertain-send')]
    assert any(e['type']=='error' and e['uncertain'] for e in events)
    assert not any(e.get('speech_text')=='Email sent.' for e in events)
    await engine.close()


async def test_review_pending_email_reaches_agent_without_send_gate(engine):
    events=[e async for e in engine.run('Review my pending email','review-email')]
    assert not any(e['type']=='confirmation' for e in events) and engine.adapter.calls==1
    await engine.close()


async def test_adapter_emits_preview_from_stored_result(config,monkeypatch):
    from test_adapters import stream_fixture,note
    preview={'operation_id':'b'*32,'state':'pending_owner_confirmation','preview':{'kind':'send','subject':'Subject fixture','body':'Body fixture'}}
    monkeypatch.setattr('thin_jarvis.adapters.codex.execute_email',lambda *a,**kw:preview)
    call={'id':55,'method':'item/tool/call','params':{'threadId':'session','turnId':'turn','tool':'jarvis_gmail','arguments':{'action':'prepare_send'}}}
    adapter,events=await stream_fixture(config,[call,note('turn/completed',turn={'id':'turn','status':'completed'})])
    event=next(e for e in events if e.type=='gmail_send_preview')
    assert event.data=={'operation_id':'b'*32,'subject':'Subject fixture','body':'Body fixture'}


@pytest.mark.parametrize('playback_ok',[True,False])
async def test_production_voice_preview_confirmation_and_success(config,monkeypatch,playback_ok):
    import sounddevice,vosk
    from thin_jarvis import voice
    config['voice']['enabled']=True;config['voice']['overlay_enabled']=False
    ident='c'*32;spoken=[];requests=[];sequence=iter(['Prepare an email from main to second','Confirm, send email','Thank you, Jarvis.'])
    class Input:
        supplied=False
        def __init__(self,**kw):self.callback=kw['callback']
        def __enter__(self):
            if not Input.supplied:Input.supplied=True;self.callback(bytes(2560),1280,None,None)
            return self
        def __exit__(self,*a):pass
    class Recognizer:
        def __init__(self,*a):pass
        def AcceptWaveform(self,*a):return True
        def Result(self):return '{"text":"jarvis"}'
    monkeypatch.setattr(sounddevice,'RawInputStream',Input);monkeypatch.setattr(vosk,'Model',lambda *a:object());monkeypatch.setattr(vosk,'KaldiRecognizer',Recognizer)
    monkeypatch.setattr(voice,'LocalSpeech',lambda *a:SimpleNamespace(transcribe=lambda data:data.decode()))
    monkeypatch.setattr(voice,'capture_command',lambda *a,**kw:SimpleNamespace(fast_text='',audio=next(sequence).encode()))
    async def greet(*a):pass
    monkeypatch.setattr(voice,'greet',greet)
    class Focus:
        async def acquire(self):pass
        async def release(self,*a,**kw):pass
    monkeypatch.setattr(voice,'PlaybackFocus',Focus)
    class Speech:
        def __init__(self,*a):pass
        def busy(self):return False
        def stop(self):pass
        def close(self):pass
        def say(self,text,*args):
            spoken.append(text);done=threading.Event();done.playback_status='completed' if playback_ok else 'failed';done.set()
            if len(args)>1 and args[1]=='goodbye':(Path(config['service']['state_dir'])/'voice-stop').write_text('stop')
            return done
    monkeypatch.setattr(voice,'Speech',Speech)
    class Client:
        def __init__(self,*a):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def request(self,*a):return {'service':'ready'}
        async def ask(self,text,*a,**kw):
            requests.append(text)
            if text.startswith('Prepare'):
                yield {'type':'gmail_send_preview','operation_id':ident,'subject':'Meeting','body':'Hello, can we meet?'}
                yield {'type':'text','text':'Account main, recipient fixture@example.com. Operation ID '+ident+' confirm gmail '+ident}
            else:
                assert text=='confirm gmail '+ident
                yield {'type':'text','text':json.dumps({'id':'sent-id','account':'main'}),'speech_text':'Email sent.','verified':True}
            yield {'type':'completion','status':'completed'}
    monkeypatch.setattr(voice,'Client',Client)
    await asyncio.wait_for(voice._listen(config),4)
    assert 'Subject: Meeting\nBody: Hello, can we meet?' in spoken
    assert not any(ident in s or 'fixture@example.com' in s or 'sent-id' in s for s in spoken)
    if playback_ok:
        assert requests[-1]=='confirm gmail '+ident and spoken.count('Email sent.')==1
    else:
        assert len(requests)==1 and 'Email sent.' not in spoken


def test_review_selects_exact_pending_send(integration):
    # Fixture provided by test_gmail_writes via an explicit import below.
    gmail,api=integration
    first=gmail.writes.prepare({'action':'prepare_send','account':'work','to':['friend@example.com'],'subject':'One','body':'First'})
    review=gmail.writes.review_send()
    assert review['operation_id']==first['operation_id'] and api.counter==0
    gmail.writes.prepare({'action':'prepare_send','account':'work','to':['friend@example.com'],'subject':'Two','body':'Second'})
    assert gmail.writes.review_send()['state']=='selection_required'
    assert gmail.writes.review_send(first['operation_id'])['preview']['body']=='First'
    with pytest.raises(ActionError):gmail.writes.review_send(first['operation_id'],'telegram')


from test_gmail_writes import integration
