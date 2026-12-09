import asyncio,io,json,wave
from pathlib import Path
from types import SimpleNamespace
import pytest
from thin_jarvis import voice


@pytest.fixture(autouse=True)
def playback_focus(monkeypatch):
    # Voice cycle tests must never touch the user's actual media or mixer.
    events=[]
    class Focus:
        async def acquire(self):events.append('acquire')
        async def release(self,resume=True):events.append(('release',resume))
        def current_was_paused(self):return False
    monkeypatch.setattr(voice,'PlaybackFocus',Focus)
    return events


def test_real_greeting_mp3_decodes_to_playable_wave_without_speaking(monkeypatch):
    import winsound
    from thin_jarvis.config import load
    c=load();path=Path(c['voice']['recordings_dir'])/'Wake greetings'/'General'/'yes-sir.mp3'
    if not path.is_file():pytest.skip('Local prerecorded greeting is unavailable')
    played=[];monkeypatch.setattr(winsound,'PlaySound',lambda data,flags:played.append(data))
    voice.play_clip(path)
    assert len(played)==1
    with wave.open(io.BytesIO(played[0])) as audio:
        assert audio.getnframes()>0 and audio.getsampwidth()==2

async def test_bad_greeting_stays_local_without_crashing(config,tmp_path,monkeypatch):
    folder=tmp_path/'recordings'/'Wake greetings'/'General';folder.mkdir(parents=True)
    (folder/'yes-sir.mp3').write_bytes(b'invalid fixture mp3')
    config['voice']['recordings_dir']=str(tmp_path/'recordings')
    said=[]
    await voice.greet(config,SimpleNamespace(say=said.append))
    assert said==[]  # Missing/corrupt greetings must never call TTS.

@pytest.mark.parametrize('diagnostic',[False,True])
@pytest.mark.parametrize('command,needs_ack,quiet,success',[('pause music',False,True,True),('pause music',False,True,False),('What time is it?',False,False,True),('Explain binary search',True,False,True),("Summarize today's unread emails from main",True,False,True)])
async def test_wake_greeting_command_cycle_uses_production_listener(config,tmp_path,monkeypatch,command,needs_ack,quiet,success,playback_focus,diagnostic):
    import sounddevice,vosk,winsound
    config['voice']['enabled']=True;config['voice']['overlay_enabled']=False
    if diagnostic:
        import time,uuid
        from thin_jarvis.status_io import write_json
        write_json(Path(config['service']['state_dir'])/'audio-diagnostics-armed.json',{'session':str(uuid.uuid4()),'remaining':3,'expires':time.time()+600})
    # Use the actual configured canned greeting and actual decoder, but no speaker/mic.
    from thin_jarvis.config import load
    config['voice']['recordings_dir']=load()['voice']['recordings_dir']
    played=[];requests=[];spoken=[];pause_sequence=[]
    from thin_jarvis.voice_runtime import VoiceState
    end_interaction=VoiceState.end_interaction
    def end(state):
        pause_sequence.append('standby')
        return end_interaction(state)
    monkeypatch.setattr(VoiceState,'end_interaction',end)
    async def wait_done(done,*args):
        if done=='pause confirmation':pause_sequence.append('finished speaking')
    monkeypatch.setattr(voice,'wait_playback',wait_done)
    monkeypatch.setattr(winsound,'PlaySound',lambda data,flags:played.append(data))
    class Input:
        def __init__(self,**kwargs):self.callback=kwargs['callback']
        supplied=False
        def __enter__(self):
            if not Input.supplied:
                Input.supplied=True;self.callback(bytes(2560),1280,None,None)
            return self
        def __exit__(self,*args):pass
    class Recognizer:
        def __init__(self,*a):pass
        def AcceptWaveform(self,frame):return True
        def Result(self):return '{"text":"jarvis"}'
    monkeypatch.setattr(sounddevice,'RawInputStream',Input)
    monkeypatch.setattr(vosk,'Model',lambda *a:object())
    monkeypatch.setattr(vosk,'KaldiRecognizer',Recognizer)
    monkeypatch.setattr(voice,'LocalSpeech',lambda *a:SimpleNamespace(transcribe=lambda data:data.decode().strip()))
    def capture(*a):
        assert playback_focus==['acquire']
        return SimpleNamespace(fast_text='incorrect vosk guess',audio=command.encode()+b' '*(len(command.encode())%2))
    monkeypatch.setattr(voice,'capture_command',capture)
    class Speech:
        def __init__(self,*a):pass
        def say(self,text,*a):
            spoken.append((text,a))
            if diagnostic and text=='Test recorded.':(Path(config['service']['state_dir'])/'voice-stop').write_text('stop')
            if text=='Done, sir.':
                pause_sequence.append('confirmation')
                return 'pause confirmation'
        def close(self):pass
        def stop(self):pass
    monkeypatch.setattr(voice,'Speech',Speech)
    class Client:
        def __init__(self,c):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def request(self,*a):return {'service':'ready'}
        async def ask(self,text,*a,**kw):
            requests.append(text)
            if command=='pause music':assert playback_focus[-1]==('release',False)
            if success:
                if command.startswith('Summarize'):
                    yield {'type':'tool','name':'jarvis_gmail','status':'completed','verified':True,'action':'search'}
                    yield {'type':'text','text':'LinkedIn sent three job alerts.','gmail_read_response':True,'speak':True}
                else:yield {'type':'text','text':'Media paused.','verified':True,'speak':True}
                yield {'type':'completion','status':'completed','llm_calls':0}
            else:
                yield {'type':'error','text':'Playback could not be verified','uncertain':True}
            (Path(config['service']['state_dir'])/'voice-stop').write_text('stop')
    monkeypatch.setattr(voice,'Client',Client)
    assert await asyncio.wait_for(voice._listen(config),4)==0
    assert requests==([] if diagnostic else [command]) and played
    if diagnostic:
        reports=list((Path(config['service']['state_dir'])/'audio-diagnostics').rglob('*-transcript.json'))
        assert len(reports)==1 and json.loads(reports[0].read_text())['whisper_transcript']==command
    assert playback_focus[0]=='acquire' and playback_focus[-1]==('release',True)
    assert any(len(args)>1 and args[1]=='acknowledgment' for _,args in spoken)==(needs_ack and not diagnostic)
    answer='LinkedIn sent three job alerts.' if command.startswith('Summarize') else 'Media paused.'
    assert any(text==answer for text,_ in spoken)==(not quiet and not diagnostic)
    confirmed=command=='pause music' and success and not diagnostic
    assert any(text=='Done, sir.' for text,_ in spoken)==confirmed
    if confirmed:assert pause_sequence==['confirmation','finished speaking','standby']
    assert json.loads((Path(config['service']['state_dir'])/'voice-status.json').read_text())['status']=='stopped'


@pytest.mark.parametrize('during_work',[False,True])
async def test_goodbye_in_production_loop_is_local_and_cancels_work(config,monkeypatch,during_work):
    import sounddevice,vosk
    config['voice']['enabled']=True;config['voice']['overlay_enabled']=False
    requests=[];cancels=[];spoken=[];released=asyncio.Event()
    class Input:
        count=0
        def __init__(self,**kw):self.callback=kw['callback'];Input.instance=self
        def __enter__(self):
            Input.count+=1
            if Input.count<=2:self.callback(bytes(2560),1280,None,None)
            return self
        def __exit__(self,*a):pass
    class Recognizer:
        count=0
        def __init__(self,*a):
            Recognizer.count+=1;self.number=Recognizer.count
        def AcceptWaveform(self,frame):return True
        def Result(self):return json.dumps({'text':'jarvis' if self.number==1 else 'thank you jarvis'})
    monkeypatch.setattr(sounddevice,'RawInputStream',Input)
    monkeypatch.setattr(vosk,'Model',lambda *a:object())
    monkeypatch.setattr(vosk,'KaldiRecognizer',Recognizer)
    monkeypatch.setattr(voice,'LocalSpeech',lambda *a:SimpleNamespace(transcribe=lambda data:data.decode().strip()))
    monkeypatch.setattr(voice,'capture_command',lambda *a:SimpleNamespace(fast_text='incorrect vosk guess',audio=('Explain sorting' if during_work else 'Thank you, Jarvis.').encode()))
    async def greet(*a):pass
    monkeypatch.setattr(voice,'greet',greet)
    class Speech:
        def __init__(self,*a):pass
        def stop(self):pass
        def close(self):pass
        def say(self,text,*args):
            spoken.append((text,args))
            if len(args)>1 and args[1]=='goodbye':(Path(config['service']['state_dir'])/'voice-stop').write_text('stop')
    monkeypatch.setattr(voice,'Speech',Speech)
    class Client:
        def __init__(self,*a):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def request(self,method,path,data=None):
            if path=='/cancel':cancels.append(data);released.set()
            return {'service':'ready'}
        async def ask(self,text,*a,**kw):
            requests.append(text);Input.instance.callback(bytes(2560),1280,None,None)
            yield {'type':'submitted'}
            await released.wait();yield {'type':'completion','status':'interrupted'}
    monkeypatch.setattr(voice,'Client',Client)
    await asyncio.wait_for(voice._listen(config),4)
    assert bool(cancels)==during_work
    assert requests==(['Explain sorting'] if during_work else [])
    assert any(len(args)>1 and args[1]=='goodbye' for _,args in spoken)
async def test_explicit_active_listening_two_questions_and_goodbye_need_only_one_wake(config,monkeypatch,playback_focus):
    import sounddevice,vosk
    config['voice']['enabled']=True;config['voice']['overlay_enabled']=False
    requests=[];greetings=[];spoken=[];sequence=iter(['Keep listening','What time is it?','What time is it?','Thank you, Jarvis.'])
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
    monkeypatch.setattr(voice,'LocalSpeech',lambda *a:SimpleNamespace(transcribe=lambda data:data.decode().strip()))
    monkeypatch.setattr(voice,'capture_command',lambda *a:SimpleNamespace(fast_text='incorrect vosk guess',audio=next(sequence).encode()))
    async def greet(*a):greetings.append(1)
    monkeypatch.setattr(voice,'greet',greet)
    class Speech:
        def __init__(self,*a):pass
        def stop(self):pass
        def close(self):pass
        def busy(self):return False
        def say(self,text,*args):
            spoken.append((text,args))
            if len(args)>1 and args[1]=='goodbye':(Path(config['service']['state_dir'])/'voice-stop').write_text('stop')
    monkeypatch.setattr(voice,'Speech',Speech)
    class Client:
        def __init__(self,*a):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def request(self,*a,**kw):return {'service':'ready'}
        async def ask(self,text,*a,**kw):
            requests.append(text);yield {'type':'text','text':'It is twelve oclock.','verified':True,'speak':True}
            yield {'type':'completion','status':'completed','llm_calls':0}
    monkeypatch.setattr(voice,'Client',Client)
    await asyncio.wait_for(voice._listen(config),4)
    assert requests==['What time is it?','What time is it?'] and len(greetings)==1
    assert playback_focus.count('acquire')==1
    assert playback_focus[-2:]==[('release',True),('release',True)]
    assert any(len(args)>1 and args[1]=='goodbye' for _,args in spoken)


@pytest.mark.parametrize('tool_name',['sleep','jarvis_gmail','mcpToolCall'])
async def test_email_clarification_is_spoken_then_body_followup_needs_no_wake(config,monkeypatch,playback_focus,tool_name):
    import sounddevice,vosk
    config['voice']['enabled']=True;config['voice']['overlay_enabled']=False
    first='Send an email from main to second.'
    body='The subject is Test and the body is Hello from JARVIS.'
    clarification='I still need the subject and body text to prepare the email from main to second.'
    sequence=iter([first,body,'Thank you, Jarvis.']);requests=[];spoken=[];captures=[];greetings=[]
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
    def capture(*args,**kwargs):
        command=next(sequence);captures.append((args[2],kwargs.get('dictation',False)))
        if command==body:
            assert clarification in spoken
            assert json.loads((Path(config['service']['state_dir'])/'voice-status.json').read_text())['interaction_active']
        return SimpleNamespace(fast_text='',audio=command.encode())
    monkeypatch.setattr(voice,'capture_command',capture)
    async def greet(*a):greetings.append(True)
    monkeypatch.setattr(voice,'greet',greet)
    class Speech:
        def __init__(self,*a):pass
        def stop(self):pass
        def close(self):pass
        def busy(self):return False
        def say(self,text,*args):
            spoken.append(text)
            if len(args)>1 and args[1]=='goodbye':(Path(config['service']['state_dir'])/'voice-stop').write_text('stop')
    monkeypatch.setattr(voice,'Speech',Speech)
    class Client:
        def __init__(self,*a):pass
        async def __aenter__(self):return self
        async def __aexit__(self,*a):pass
        async def request(self,*a):return {'service':'ready'}
        async def ask(self,text,*a,**kw):
            requests.append(text)
            # Production regression: the provider used only sleep, not a Gmail
            # tool, before asking for missing content. No special speech tag.
            yield {'type':'tool','name':tool_name,'status':'started','verified':False}
            yield {'type':'tool','name':tool_name,'status':'completed','verified':False}
            yield {'type':'text','text':clarification if text==first else 'Please review the prepared email.'}
            yield {'type':'completion','status':'completed','llm_calls':1}
    monkeypatch.setattr(voice,'Client',Client)
    await asyncio.wait_for(voice._listen(config),4)
    assert requests==[first,body] and len(greetings)==1
    assert captures==[(12000,False),(30000,True),(30000,True)]
    assert 'Please review the prepared email.' in spoken
