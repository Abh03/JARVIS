from __future__ import annotations
import asyncio,json,math,queue,re,threading,time,uuid
from datetime import datetime,timezone
from pathlib import Path
from .client import Client
from .router import Router
from .voice_prompts import Prompts,prompt_path,is_stop_phrase,normalized,DONE_REPLY,spoken_text
from .voice_policy import local_feedback
from .windows import ActionError
from .wake_control import disable_wake
from .wake_handoff import WakePacket,packet_from_result,capture_handoff,without_wake_word
from collections import deque
from .speech_capture import capture_command,collect_utterance,LocalSpeech,Microphone,SAMPLE_RATE,FRAME_SAMPLES,dictation_request
from .playback_focus import PlaybackFocus
from .voice_email import VoiceEmailReview,confirms_email,email_preview_text

class Sentences:
    def __init__(self):self.pending=''
    def feed(self,text):
        self.pending+=text;parts=[]
        while m:=re.search(r'[.!?](?:\s+|$)',self.pending):
            end=m.end();parts.append(self.pending[:end].strip());self.pending=self.pending[end:]
        return parts
    def finish(self):
        value=self.pending.strip();self.pending='';return [value] if value else []

SELF_ACTION_CLAIM=re.compile(r'(?i)\b(?:i|we|jarvis)(?:[\x27â€™](?:ve|d))?\s+(?:(?:have|has|had|successfully|already|just)\s+){0,3}(?:opened|deleted|sent|purchased|changed|created|saved|updated|completed|executed|installed|removed)\b|\b(?:your|the)\s+(?:emails?|messages?|drafts?|mailbox|files?)\s+(?:was|were|is|has been|have been)\s+(?:sent|deleted|created|changed|updated|saved)\b|^\s*(?:done|completed|sent|saved|deleted|updated|created|installed|removed)[.!]?\s*$')

def may_speak(sentence,tools,verified,read_only=False):
    # A tool event (including sleep, read-only tools, or failed preparation) is
    # not a reason to silence final prose. Inspect the claim, not tool history.
    return verified or not SELF_ACTION_CLAIM.search(sentence)

class Speech:
    """One ordered local playback worker; stop invalidates queued/active speech."""
    def __init__(self,on_first=None,on_activity=None,recordings=None,config=None):
        self.queue=queue.Queue();self.stop_event=threading.Event();self.shutdown=threading.Event()
        self.on_first=on_first;self.on_activity=on_activity;self.recordings=recordings;self.epoch=0;self.lock=threading.Lock();self.playing=threading.Event()
        self.playback_report=Path(config['service']['state_dir'])/'voice-playback.json' if config else None
        self.played_count=0;self.failure_count=0
        self.pending_count=0
        from .tts import CloudSpeech
        self.cloud=CloudSpeech(config) if config and config.get('tts',{}).get('primary')=='elevenlabs' else None
        self.thread=threading.Thread(target=self._worker,daemon=True);self.thread.start()
    def say(self,text,request_id=None,kind='answer'):
        text=spoken_text(text)
        done=threading.Event();done.playback_status='queued'
        with self.lock:
            if self.shutdown.is_set():done.playback_status='cancelled';done.set();return done
            self.pending_count+=1
            self.queue.put((text,request_id,kind,self.epoch,done))
        return done
    def busy(self):
        # Includes the interval after dequeue but before synthesis/playback starts.
        with self.lock:return self.pending_count>0
    def _finished(self):
        with self.lock:self.pending_count=max(0,self.pending_count-1)
    def _report(self,status,kind=None,error=None):
        if self.playback_report:
            from .status_io import write_json
            write_json(self.playback_report,{'status':status,'kind':kind,'error_type':type(error).__name__ if error else None,
                'played_count':self.played_count,'failure_count':self.failure_count,'pid':__import__('os').getpid(),
                'timestamp':datetime.now(timezone.utc).isoformat()})
    def stop(self):
        with self.lock:
            self.epoch+=1;self.stop_event.set()
            while True:
                try:
                    event=self.queue.get_nowait()[-1];event.playback_status='cancelled';event.set();self.pending_count=max(0,self.pending_count-1)
                except queue.Empty:break
        try:
            import winsound
            winsound.PlaySound(None,0)
        except Exception:pass
    def _activity(self,active):
        if self.on_activity:
            try:self.on_activity(active)
            except Exception:pass
    def _synthesize(self,text,epoch):
        # Network calls cannot hold sign-off behind a slow provider response.
        finished=threading.Event();result=[]
        canceled=lambda:self.stop_event.is_set() or epoch!=self.epoch or self.shutdown.is_set()
        def run():
            try:result.append(self.cloud.synthesize(text,canceled))
            except Exception:result.append(None)
            finally:finished.set()
        threading.Thread(target=run,daemon=True).start()
        while not finished.wait(.03):
            if canceled():return None
        return result[0] if result and not canceled() else None
    def _worker(self):
        import comtypes
        from comtypes.client import CreateObject
        comtypes.CoInitialize()
        try:
            speaker=None
            try:speaker=CreateObject('SAPI.SpVoice')
            except Exception as error:self._report('sapi_unavailable',error=error)
            while not self.shutdown.is_set():
                try:text,request_id,kind,epoch,done=self.queue.get(timeout=.05)
                except queue.Empty:continue
                if epoch!=self.epoch:done.playback_status='cancelled';done.set();self._finished();continue
                self.stop_event.clear();self.playing.set()
                self._report('playing',kind)
                try:
                    clip=prompt_path(self.recordings,text) if self.recordings else None
                    played=False
                    if clip:
                        try:
                            self._activity(True)
                            if self.on_first:self.on_first(request_id,kind)
                            play_clip(clip);played=True
                        except Exception:pass
                    if not played and self.cloud and kind=='answer' and epoch==self.epoch:
                        audio=self._synthesize(text,epoch)
                        if audio and epoch==self.epoch and not self.stop_event.is_set():
                            self._activity(True)
                            if self.on_first:self.on_first(request_id,kind)
                            play_wav(audio);played=True
                    if not played and epoch==self.epoch and not self.stop_event.is_set():
                        if speaker is None:speaker=CreateObject('SAPI.SpVoice')
                        self._activity(True)
                        speaker.Speak(text,1);notified=False
                        while not speaker.WaitUntilDone(20):
                            if not notified and speaker.Status.RunningState==2:
                                notified=True
                                if self.on_first:self.on_first(request_id,kind)
                            if self.stop_event.is_set() or epoch!=self.epoch:
                                speaker.Speak('',3);break
                        played=epoch==self.epoch and not self.stop_event.is_set()
                    if played and epoch==self.epoch and not self.stop_event.is_set():
                        done.playback_status='completed'
                        self.played_count+=1;self._report('completed',kind)
                    else:done.playback_status='cancelled';self._report('cancelled',kind)
                except Exception as error:
                    # Playback errors contain no user text in diagnostics.
                    self.failure_count+=1;self._report('failed',kind,error)
                    done.playback_status='failed'
                finally:self._activity(False);self.playing.clear();self._finished();done.set()
        finally:comtypes.CoUninitialize()
    def close(self):self.stop();self.shutdown.set();self.thread.join(timeout=2)

async def wait_playback(done,timeout=12):
    if isinstance(done,threading.Event):await asyncio.to_thread(done.wait,timeout)


async def watch_job_notifications(client,closing,ready,deliver):
    while not closing.is_set():
        if ready():
            notice=None
            try:
                result=await client.request('POST','/jobs/notifications/claim',{'channel':'voice'})
                notice=result.get('notification')
                if notice:
                    delivered=await deliver(notice['text'])
                    await client.request('POST','/jobs/notifications/result',{'id':notice['id'],'state':'delivered' if delivered else 'uncertain'})
            except asyncio.CancelledError:
                if notice:
                    try:await client.request('POST','/jobs/notifications/result',{'id':notice['id'],'state':'uncertain'})
                    except Exception:pass
                raise
            except Exception:
                if notice:
                    try:await client.request('POST','/jobs/notifications/result',{'id':notice['id'],'state':'uncertain'})
                    except Exception:pass
        await asyncio.sleep(2)


async def listen(c):
    from .voice_runtime import single_voice_instance
    with single_voice_instance() as acquired:
        if not acquired:
            print('Thin JARVIS voice is already running.',flush=True);return 0
        try:return await _listen(c)
        except Exception as error:
            import traceback
            from .status_io import write_json
            frames=[{'file':Path(f.filename).name,'function':f.name,'line':f.lineno} for f in traceback.extract_tb(error.__traceback__)]
            write_json(Path(c['service']['state_dir'])/'voice-failure.json',{'type':type(error).__name__,'frames':frames,'timestamp':datetime.now(timezone.utc).isoformat()})
            raise

async def _listen(c):
    # Explicit manual listener only. Never launched automatically by serve.
    if not c['voice']['enabled']:raise ValueError('Set voice.enabled=true before using the microphone')
    if (Path(c['service']['state_dir'])/'wake-disabled').exists():return 0
    from .voice_runtime import VoiceState,start_overlay,ensure_overlay
    state=VoiceState(c);state.write('loading')
    import sounddevice as sd
    from vosk import Model,KaldiRecognizer,SetLogLevel
    SetLogLevel(-1);model=await asyncio.to_thread(Model,c['voice']['wake_model']);stt=await asyncio.to_thread(LocalSpeech,c['voice']['whisper_model'])
    overlay=start_overlay(c,state)
    from .greetings import Greetings
    if hasattr(stt,'set_project_names'):stt.set_project_names(c.get('projects',{}))
    command_router=Router(c,None);prompts=Prompts();focus=PlaybackFocus();greetings=Greetings(c)
    loop=asyncio.get_running_loop();active={'id':None,'stopped':False,'followup':False,'continuous':False};speech=None;tasks=set();closing=threading.Event();audio_marked=set();email_review=VoiceEmailReview()
    async with Client(c) as client:
        await client.request('GET','/health')
        notes=set()
        async def observe(event,details=None):
            async def deliver():
                try:await asyncio.wait_for(client.request('POST','/observation',{'event':event,'details':details or {}}),1)
                except Exception:pass
            task=asyncio.create_task(deliver());notes.add(task);task.add_done_callback(notes.discard)
        state.observe=observe
        async def watch_stop():
            nonlocal overlay
            heartbeat=time.monotonic();overlay_checked=heartbeat
            while not closing.is_set():
                if state.stop.exists() or (state.root/'voice-yield').exists() or (state.root/'wake-disabled').exists():
                    closing.set();microphone.close();speech.stop();break
                if time.monotonic()-heartbeat>=1:
                    state.write(state.status);heartbeat=time.monotonic()
                if time.monotonic()-overlay_checked>=2:
                    overlay=ensure_overlay(c,state,overlay);overlay_checked=time.monotonic()
                await asyncio.sleep(.1)
        stop_watcher=asyncio.create_task(watch_stop())
        def first_audio(ident,kind):
            if ident and (ident,kind) not in audio_marked:
                audio_marked.add((ident,kind))
                asyncio.run_coroutine_threadsafe(client.request('POST','/telemetry',{'stage':'first_audio_playback','request_id':ident,'audio_kind':kind}),loop)
        def received_frame():state.frames+=1
        from .audio_diagnostics import AudioDiagnostics
        state.audio_diagnostics=AudioDiagnostics(state.root)
        microphone=Microphone(on_frame=received_frame,diagnostics=state.audio_diagnostics)
        def playback(active,source='speech'):
            # Release input before status-file IO so immediate replies survive.
            microphone.playback(active,source)
            state.speaking(active,source)
        speech=Speech(first_audio,playback,c['voice']['recordings_dir'],c)
        async def submit(text,captured,transcribed):
            if confirms_email(text):
                text=email_review.consume()
                if text is None:
                    active.update(followup=True,stopped=False)
                    speech.say('There is no reviewed email ready to send. Ask me to review the pending email first.');return
            else:email_review.clear()
            greetings.touch()
            state.requests+=1;state.write('listening');state.working(True)
            ident=str(uuid.uuid4());active.update(id=ident,stopped=False,followup=True);sentences=Sentences();tools=False;handoff_response=False;gmail_read_response=False
            try:kind,arg=command_router.route(text)
            except (ValueError,ActionError):
                active['id']=None;active['followup']=active['continuous']
                await wait_playback(speech.say('I could not understand that local command, sir. Please check its name or number.',ident,'error'))
                state.working(False)
                if not active['continuous']:state.end_interaction()
                await focus.release()
                return
            local_request=kind not in {'ai','gmail','gmail-commit','gmail-cancel'}
            active['followup']=active['continuous'] or not local_request
            active['dictation']=(dictation_request(text) or active.get('dictation',False)) if kind in {'ai','gmail'} else False
            done_needed=False;done_confirmed=False;last_reply=None
            previews={};preview_done=None;suppress_final_speech=False
            if kind=='app-audio' or (kind=='audio-output' and arg[0]=='switch'):
                # Restore wake ducking on the original endpoint before selecting
                # another device or taking explicit ownership of an app's volume.
                await focus.release()
            if kind in {'media','music','playlist','choose','routine'}:
                # Auto-pause must not invert the meaning of "toggle playback".
                if kind=='media' and arg=='toggle' and focus.current_was_paused():
                    text='pause music';arg='pause'
                await focus.release(resume=kind=='routine' or (kind=='media' and arg in {'next','previous'}))
            if kind in {'ai','gmail','music','playlist','routine','browser-login'}:
                speech.say(prompts.choose('acknowledgment',text),ident,'acknowledgment')
            try:
                if kind=='wake-disable':
                    active.update(continuous=False,followup=False,stopped=True)
                    state.continuous_listening=False;email_review.clear()
                    # Finish the cue before publishing the marker: the supervisor
                    # reacts to it by stopping this listener and its audio worker.
                    await wait_playback(speech.say('Turning wake-word listening off, sir.',ident,'mode'))
                    await focus.release()
                    disable_wake(c)
                    closing.set()
                    return
                if kind=='listening-mode':
                    active['continuous']=bool(arg);active['followup']=bool(arg)
                    state.continuous_listening=bool(arg)
                    await wait_playback(speech.say("I'll keep listening, sir." if arg else 'Wake-word standby, sir.',ident,'mode'))
                    await voice_note(state,'voice_listening_mode',{'continuous':bool(arg)})
                    return
                async for event in client.ask(text,ident,channel='voice',capture={'capture_end':captured,'transcription_complete':transcribed,**getattr(state,'request_capture',{})}):
                    if active['stopped']:continue
                    if event['type']=='tool':tools=True
                    if event['type']=='gmail_send_preview':
                        suppress_final_speech=True
                        operation_id=event['operation_id']
                        if operation_id not in previews:
                            previews[operation_id]=event
                            preview_done=speech.say(email_preview_text(event['subject'],event['body']),ident)
                    if event['type']=='text':
                        handoff_response=event.get('handoff_response',False)
                        gmail_read_response=event.get('gmail_response',event.get('gmail_read_response',False))
                        if not event.get('speak',True):active['followup']=active['continuous']
                        if suppress_final_speech:continue
                        if local_request and event.get('verified'):
                            feedback=local_feedback(kind,arg,event['text'])
                            if feedback=='done':done_needed=True;continue
                            if feedback=='quiet':continue
                        if event.get('speech_text') is not None:
                            last_reply=speech.say(event['speech_text'],ident);continue
                        if event.get('speak',True):
                            for sentence in sentences.feed(event['text']):
                                if handoff_response or may_speak(sentence,tools,event.get('verified',False),gmail_read_response):last_reply=speech.say(sentence,ident)
                    elif event['type']=='completion':
                        if event.get('status')=='clarification_required':active['followup']=True
                        if event.get('status')=='completed' and done_needed and not done_confirmed:
                            done_confirmed=True
                            await wait_playback(speech.say(DONE_REPLY,ident,'completion'))
                    elif event['type']=='error':
                        done_needed=False
                        if kind=='gmail-commit' and event.get('uncertain'):
                            last_reply=speech.say('I could not verify whether the email was sent. Please check Sent Mail before trying again.')
                        else:last_reply=speech.say('I could not confirm the result, sir. Please check the text client.')
                    elif event['type']=='approval':
                        speech.say('Owner approval is needed in the text client.')
                        await client.request('POST','/approve',{'approval_id':event['approval_id'],'accepted':False})
                    elif event['type']=='confirmation':speech.say('Please review and confirm this request in the text client.')
                if suppress_final_speech and len(previews)==1 and isinstance(preview_done,threading.Event):
                    await asyncio.to_thread(preview_done.wait)
                    if not active['stopped']:email_review.arm(next(iter(previews)),preview_done)
                elif len(previews)>1:
                    speech.say('More than one email was prepared. Please choose one for review.')
                for sentence in sentences.finish() if not suppress_final_speech else []:
                    if not active['stopped'] and (handoff_response or may_speak(sentence,tools,False,gmail_read_response)):last_reply=speech.say(sentence,ident)
                if local_request and last_reply is not None:await wait_playback(last_reply,60)
            except asyncio.CancelledError:raise
            except Exception:
                if not active['stopped']:speech.say('The connection failed, sir. Please check before repeating the request.')
            finally:
                greetings.touch()
                if active['id']==ident:active['id']=None
                state.working(False)
                if active['continuous'] and not active['stopped']:
                    active['followup']=True
                    await focus.release()
                elif not active['followup'] and not active['stopped']:
                    state.end_interaction();await focus.release()
                print('Voice request finished.',flush=True)

        async def sign_off():
            greetings.touch()
            email_review.clear()
            active['stopped']=True;active['followup']=False;active['continuous']=False;state.continuous_listening=False;active['dictation']=False;speech.stop();state.working(False);state.write('listening')
            ident=active['id'];pending=None
            if ident:pending=asyncio.create_task(client.request('POST','/cancel',{'request_id':ident}))
            done=speech.say(prompts.choose('goodbye'),None,'goodbye')
            await wait_playback(done)
            state.end_interaction() # Hide immediately after the goodbye, before waiting on cancellation.
            await focus.release()
            if pending:
                try:await asyncio.wait_for(pending,2)
                except Exception:pass
            state.write('listening')

        async def speak_job_notice(text):
            active.update(stopped=False,followup=False,notifying=True)
            try:
                await focus.acquire();state.write('awake')
                done=speech.say(text,None,'answer')
                await wait_playback(done,60)
                if not done.is_set():speech.stop()
                delivered=done.is_set() and getattr(done,'playback_status','')=='completed'
                active['followup']=delivered and text.endswith('You can answer when ready.') and not active['stopped']
                if not active['followup']:
                    state.end_interaction();await focus.release()
                return delivered
            finally:active['notifying']=False
        job_watcher=asyncio.create_task(watch_job_notifications(client,closing,
            lambda:not state.engaged and not state.capture and not speech.busy() and not any(not t.done() for t in tasks),speak_job_notice))

        def wait_wake():
            recognizer=KaldiRecognizer(model,SAMPLE_RATE,'["jarvis", "thank you jarvis", "goodbye jarvis", "stop", "cancel", "stop talking", "[unk]"]')
            if hasattr(recognizer,'SetWords'):recognizer.SetWords(True)
            # Stable partial-word timestamps delay activation; ordinary partial
            # text lets us hand off the still-speaking owner immediately.
            if hasattr(recognizer,'SetPartialWords'):recognizer.SetPartialWords(False)
            recent=deque(maxlen=64);total_bytes=0
            state.write('listening')
            reported=False
            while not closing.is_set():
                if state.stop.exists() or (state.root/'voice-yield').exists() or (state.root/'wake-disabled').exists():closing.set();return None
                if state.engaged and active['followup'] and not any(not task.done() for task in tasks) and not getattr(speech,'busy',lambda:False)():
                    return 'followup'
                try:frame=microphone.wake.get(timeout=.2)
                except queue.Empty:continue
                if not reported:
                    state.write('listening');reported=True
                recent.append(frame);total_bytes+=len(frame)
                accepted=recognizer.AcceptWaveform(frame)
                if accepted or hasattr(recognizer,'PartialResult'):
                    result=json.loads(recognizer.Result() if accepted else recognizer.PartialResult())
                    text=result.get('text',result.get('partial',''))
                    if is_stop_phrase(text):
                        if accepted and state.engaged:return 'stop'
                        # Ignore the whole sign-off in standby, including its
                        # wake word: "thank you jarvis" must not wake us either.
                        continue
                    if re.search(r'\bjarvis\b',text):
                        packet=packet_from_result(recent,total_bytes,result,recognizer)
                        if packet is not None or accepted:
                            state.wakes+=1;state.write('awake');return packet or 'wake'
        try:
            if closing.is_set() or (state.root/'voice-yield').exists():return 0
            microphone.open()
            print('Thin JARVIS voice listening. Say Jarvis to wake; Thank you Jarvis to sign off.',flush=True)
            while not closing.is_set():
                wake=await asyncio.to_thread(wait_wake)
                if closing.is_set():break
                if wake=='stop':
                    await sign_off();continue
                if any(not t.done() for t in tasks):speech.say('Please stop the active request first.');continue
                diagnostic_before=state.audio_diagnostics.saved
                diagnostic_remaining=state.audio_diagnostics.remaining
                initial_capture=None
                if wake!='followup':
                    handoff=None
                    if isinstance(wake,WakePacket):
                        state.audio_diagnostics.begin()
                        # Start consuming immediately so a long inline command
                        # cannot overflow the microphone's two-second queue.
                        handoff=asyncio.create_task(asyncio.to_thread(capture_handoff,wake,microphone,closing,c['voice']['silence_seconds'],KaldiRecognizer(model,SAMPLE_RATE)))
                    await focus.acquire()
                    speech.stop();state.write('awake')
                    if handoff is not None:initial_capture=await handoff
                    if initial_capture is None and not closing.is_set():
                        playback(True,'greeting')
                        try:await greet(c,speech)
                        finally:playback(False,'greeting')
                    greetings.touch()
                command=await listen_for_command(c,model,stt,speech,state,closing,command_router,prompts,prompt_on_silence=wake!='followup',microphone=microphone,dictation=bool(wake=='followup' and active.get('dictation',False)),**({'continuous':True} if active['continuous'] else {}),**({'initial_capture':initial_capture} if initial_capture is not None else {}))
                if closing.is_set():break
                if state.audio_diagnostics.remaining<diagnostic_remaining:
                    done=speech.say('Test recorded.' if state.audio_diagnostics.saved!=diagnostic_before else 'The test audio could not be saved.')
                    await wait_playback(done)
                    state.end_interaction();await focus.release();continue
                if command is None:
                    if active['continuous']:
                        active['followup']=True;state.write('awake');continue
                    email_review.clear()
                    greetings.touch()
                    await focus.release();continue
                text,captured,transcribed=command
                if is_stop_phrase(text):
                    await sign_off();continue
                task=asyncio.create_task(submit(text,captured,transcribed));tasks.add(task);task.add_done_callback(tasks.discard)
        finally:
            state.continuous_listening=False
            closing.set();microphone.close();stop_watcher.cancel();job_watcher.cancel();await asyncio.gather(stop_watcher,job_watcher,return_exceptions=True);speech.close()
            state.write('stopped')
            if overlay and overlay.poll() is None:
                try:await asyncio.wait_for(asyncio.to_thread(overlay.wait),2)
                except TimeoutError:overlay.terminate()
            for t in tasks:t.cancel()
            await asyncio.gather(*tasks,return_exceptions=True)
            await focus.release()
    return 0

async def voice_note(state,event,details=None):
    observe=getattr(state,'observe',None)
    if observe:
        try:await observe(event,details)
        except Exception:pass

async def listen_for_command(c,model,stt,speech,state,closing,router,prompts,prompt_on_silence=True,microphone=None,dictation=False,continuous=False,initial_capture=None):
    """Capture a command, including an actual listening window after repeat."""
    for attempt in range(1,4):
        if closing.is_set() or state.stop.exists():return None
        state.write('capturing')
        started=time.perf_counter()
        timeout_ms=12000 if attempt==1 and (prompt_on_silence or continuous) else 30000
        diagnostics=getattr(state,'audio_diagnostics',None)
        if diagnostics and getattr(diagnostics,'current',None) is None:diagnostics.begin()
        capture_args=(model,None,timeout_ms,c['voice']['silence_seconds'],closing)
        if microphone is not None:capture_args+= (microphone,)
        seeded=attempt==1 and initial_capture is not None
        try:capture=initial_capture if seeded else await asyncio.to_thread(capture_command,*capture_args,**({'dictation':True} if dictation else {}))
        finally:recording=diagnostics.end() if diagnostics else None
        captured=datetime.now(timezone.utc).isoformat()
        if closing.is_set():return None
        text=''
        state.request_capture={'capture_started':datetime.fromtimestamp(datetime.now(timezone.utc).timestamp()-(time.perf_counter()-started),timezone.utc).isoformat(),'capture_ms':round((time.perf_counter()-started)*1000,3),'audio_ms':round(len(capture.audio)/32,1),'attempt':attempt,'refinement':'no speech'}
        state.last_capture={'attempt':attempt,'elapsed_ms':round((time.perf_counter()-started)*1000,1),'audio_ms':round(len(capture.audio)/32,1),'fast_text_present':bool(capture.fast_text.strip()),'too_short':bool(getattr(capture,'too_short',False))}
        # Whisper is authoritative for every command, including local controls
        # and sign-off. A Vosk guess must never execute a different command.
        if capture.audio:
            try:
                if hasattr(stt,'set_account_aliases'):
                    try:stt.set_account_aliases([a['alias'] for a in router.gmail.store.accounts()])
                    except Exception:pass
                text=(await asyncio.to_thread(stt.transcribe,capture.audio)).strip()
                if seeded:text=without_wake_word(text)
                model_name=Path(c['voice']['whisper_model']).stem.removeprefix('ggml-')
                state.request_capture['refinement']=f'whisper {model_name}' if text else 'empty Whisper result; retry'
            except Exception:
                text='';state.request_capture['refinement']='Whisper failed; retry'
        transcribed=datetime.now(timezone.utc).isoformat()
        if recording is not None:
            try:
                saved=await asyncio.to_thread(diagnostics.save,recording,capture,text,c['voice']['whisper_model'],attempt)
                if saved:
                    state.last_capture['diagnostic_file']=saved
                    return text,captured,transcribed  # The diagnostic loop records without executing.
            except Exception:
                print('Audio diagnostic could not be saved.',flush=True)
                return text,captured,transcribed
        # Reject a known greeting echo, not the owner's upcoming command.
        if normalized(text) in {'yes','sir','yes sir'}:
            continue
        if text:return text,captured,transcribed
        if not capture.audio and not getattr(capture,'too_short',False) and not prompt_on_silence:
            if not continuous:state.end_interaction()
            return None
        if attempt<3:
            done=speech.say(prompts.choose('repeat'))
            await wait_playback(done)
            # Loop directly into capture; do not require another wake word.
    await voice_note(state,'voice_capture_failed')
    done=speech.say("I could not hear a command, sir. I'm still listening." if continuous else "I could not hear a command, sir. Call me when you are ready.")
    await wait_playback(done)
    if not continuous:state.end_interaction()
    return None


async def greet(c,speech):
    from .greetings import Greetings
    selected=Greetings(c).select()
    default=Path(c['voice']['recordings_dir'])/'Wake greetings'/'General'/'yes-sir.mp3'
    for greeting in dict.fromkeys((selected,default)):
        if not greeting.is_file():continue
        try:
            await asyncio.to_thread(play_clip,greeting)
            return
        except Exception:
            # A missing/corrupt recording or unavailable playback device must not
            # kill wake listening. Do not log its audio or exception payload.
            pass
    # Greetings are recordings only. Never spend TTS credits for a missing clip.


def play_clip(path):
    import miniaudio,winsound,wave,io
    data=miniaudio.mp3_read_s16(Path(path).read_bytes());buffer=io.BytesIO()
    with wave.open(buffer,'wb') as out:
        out.setnchannels(data.nchannels);out.setsampwidth(2);out.setframerate(data.sample_rate);out.writeframes(data.samples.tobytes())
    winsound.PlaySound(buffer.getvalue(),winsound.SND_MEMORY|winsound.SND_NODEFAULT)

def play_wav(audio):
    import winsound
    winsound.PlaySound(audio,winsound.SND_MEMORY|winsound.SND_NODEFAULT)

def self_test(c):
    import numpy as np
    class Recognizer:
        def AcceptWaveform(self,b):return False
        def FinalResult(self):return '{"text":"what time is it"}'
        def Reset(self):pass
    frames=[np.full(FRAME_SAMPLES,1500,dtype='<i2').tobytes()]*12+[bytes(FRAME_SAMPLES*2)]*40
    captured=collect_utterance(frames,Recognizer(),c['voice']['silence_seconds'])
    assert captured.fast_text=='what time is it' and captured.audio
    sentences=Sentences();assert sentences.feed('Hello')==[];assert sentences.feed(' there. Next')==['Hello there.']
    # Synthesize only fixed test text into a disposable WAV; never open a microphone.
    import tempfile,comtypes
    from comtypes.client import CreateObject
    comtypes.CoInitialize()
    try:
        with tempfile.TemporaryDirectory(prefix='thin-speech-test-') as d:
            output=Path(d)/'synthetic.wav';voice=CreateObject('SAPI.SpVoice');stream=CreateObject('SAPI.SpFileStream');stream.Open(str(output),3);voice.AudioOutputStream=stream;voice.Speak('Local speech test.');stream.Close();assert output.stat().st_size>44
    finally:comtypes.CoUninitialize()
    return {'synthetic_capture':'passed','sentence_streaming':'passed','local_sapi_synthesis':'passed','silence_seconds':c['voice']['silence_seconds'],'microphone_opened':False,'private_audio_saved':False,'wake_model_present':Path(c['voice']['wake_model']).is_dir(),'live_wake_and_barge_in':'unverified; existing listener left untouched'}

