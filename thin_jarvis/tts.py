"""Direct speech providers. Secrets and generated audio never enter logs or disk."""
from __future__ import annotations
import base64, io, json, time, urllib.request, urllib.error, wave
from pathlib import Path
from .status_io import write_json


class SpeechError(Exception):
    def __init__(self, provider, reason):
        self.provider=provider;self.reason=reason
        super().__init__(f'{provider}: {reason}')


def request(url, key_header, key, payload=None):
    headers={key_header:key,'Content-Type':'application/json'}
    data=json.dumps(payload).encode() if payload is not None else None
    req=urllib.request.Request(url,data=data,headers=headers)
    try:
        with urllib.request.urlopen(req,timeout=20) as response:
            return response.read(20*1024*1024)
    except urllib.error.HTTPError as error:
        try:
            body=json.loads(error.read(65536));detail=body.get('detail',{})
            status=detail.get('status','') if isinstance(detail,dict) else ''
        except Exception:status=''
        reason='credits_exhausted' if status in {'quota_exceeded','insufficient_credits','credit_balance_too_low'} else 'missing_permissions' if status=='missing_permissions' else f'http_{error.code}'
        raise SpeechError('provider',reason) from None
    except (OSError,TimeoutError):raise SpeechError('provider','connection_failed') from None


def mp3_wav(data):
    import miniaudio
    decoded=miniaudio.mp3_read_s16(data)
    if not decoded.samples:raise SpeechError('elevenlabs','empty_audio')
    buffer=io.BytesIO()
    with wave.open(buffer,'wb') as out:
        out.setnchannels(decoded.nchannels);out.setsampwidth(2);out.setframerate(decoded.sample_rate)
        out.writeframes(decoded.samples.tobytes())
    return buffer.getvalue()


class CloudSpeech:
    def __init__(self, config, transport=request, clock=time.time):
        self.settings=config.get('tts',{});self.root=Path(config['service']['state_dir'])/'tts'
        self.transport=transport;self.clock=clock;self.quota=None;self.quota_checked=0;self.exhausted_until=0;self.billing_read_denied=False

    def key(self, provider):
        try:value=(self.root/f'{provider}-key').read_text(encoding='utf-8').strip()
        except OSError:raise SpeechError(provider,'credential_missing') from None
        if not value:raise SpeechError(provider,'credential_missing')
        return value

    def subscription(self):
        now=self.clock()
        if now-self.quota_checked>=60 or self.quota is None:
            raw=self.transport('https://api.elevenlabs.io/v1/user/subscription','xi-api-key',self.key('elevenlabs'))
            self.quota=json.loads(raw);self.quota_checked=now
        return self.quota

    def elevenlabs(self,text):
        if self.clock()<self.exhausted_until:raise SpeechError('elevenlabs','credits_exhausted')
        try:
            try:quota=None if self.billing_read_denied else self.subscription()
            except SpeechError as error:
                # A synthesis-only key can speak without permission to inspect billing.
                if error.reason!='missing_permissions':raise
                self.billing_read_denied=True;quota=None
            # Do not enter usage-based billing when included credits run out.
            if quota and quota.get('character_count',0)>=quota.get('character_limit',0):
                self.exhausted_until=max(self.clock()+60,quota.get('next_character_count_reset_unix',0))
                raise SpeechError('elevenlabs','credits_exhausted')
            if quota and len(text)>quota.get('character_limit',0)-quota.get('character_count',0):
                raise SpeechError('elevenlabs','insufficient_remaining_credits')
            voice=self.settings['elevenlabs_voice']
            raw=self.transport(f'https://api.elevenlabs.io/v1/text-to-speech/{voice}?output_format=mp3_44100_128','xi-api-key',self.key('elevenlabs'),{'text':text,'model_id':self.settings.get('elevenlabs_model','eleven_multilingual_v2')})
            # Conservative local estimate between authoritative subscription refreshes.
            if quota:quota['character_count']=quota.get('character_count',0)+len(text)
            return mp3_wav(raw)
        except SpeechError as error:
            if error.reason=='credits_exhausted':
                self.exhausted_until=max(self.exhausted_until,self.clock()+60)
            raise

    def gemini(self,text):
        payload={'model':self.settings['gemini_model'],'input':[{'type':'user_input','content':[{'type':'text','text':text,'annotations':[{'type':'speech_metadata','style':self.settings.get('gemini_style','Calm and clear.')}]}]}], 'response_format':{'type':'audio'},'generation_config':{'speech_config':[{'voice':self.settings.get('gemini_voice','Cruz')}]}}
        raw=self.transport('https://generativelanguage.googleapis.com/v1beta/interactions','x-goog-api-key',self.key('gemini'),payload)
        result=json.loads(raw)
        blocks=[part for step in result.get('steps',[]) if step.get('type')=='model_output' for part in step.get('content',[]) if part.get('type')=='audio']
        if not blocks:raise SpeechError('gemini','empty_audio')
        audio=base64.b64decode(blocks[-1]['data'],validate=True)
        if not audio.startswith(b'RIFF'):raise SpeechError('gemini','unsupported_audio')
        return audio

    def synthesize(self,text,canceled=lambda:False):
        failures=[]
        for provider in ('elevenlabs','gemini'):
            if canceled():return None
            try:
                audio=getattr(self,provider)(text)
                if canceled():return None
                self.status(provider,failures)
                return audio
            except SpeechError as error:failures.append({'provider':provider,'reason':error.reason})
            except Exception:failures.append({'provider':provider,'reason':'invalid_response'})
        self.status('windows',failures)
        return None

    def status(self,provider,failures):
        write_json(self.root/'status.json',{'provider':provider,'failures':failures,'timestamp':self.clock(),'elevenlabs_retry_at':self.exhausted_until or None})
