"""Private, bounded, fail-open activity journal. Never used to replay actions."""
from __future__ import annotations
import hashlib,json,re,sqlite3,time,uuid
from datetime import datetime,timezone
from pathlib import Path
from .memory import SECRET

def now(): return datetime.now(timezone.utc).isoformat()
def clean(value):
    if isinstance(value,str):
        if SECRET.search(value): return '[Sensitive text hidden]'
        return value[:64000]
    if isinstance(value,dict):
        return {str(k):('[Hidden]' if re.fullmatch(r'(?i)(password|secret|api.?key|access.?token|refresh.?token|authorization|cookie)',str(k)) else clean(v)) for k,v in value.items()}
    if isinstance(value,(list,tuple)): return [clean(v) for v in value[:600]]
    return value

ROUTINE_EVENTS={'voice_wake','voice_signoff','voice_followup_silence','voice_capture_retry','health_changed'}

DEFAULTS={'record_text':True,'record_responses':True,'record_memory':True,'retention_days':30}
ROUTES={
 'window':'Control an existing application window locally.',
 'keyboard':'Send an allowlisted shortcut to the foreground application.',
 'browser-key':'Send an allowlisted shortcut only to a foreground browser.',
 'app-audio':'Control a configured app audio session with readback.',
 'audio-output':'List or switch active Windows playback devices.',
 'resources':'Read local process CPU or RAM usage.',
 'file-search':'Find filenames in configured local roots without reading file contents.',
 'folder':'Open a configured folder in Explorer.',
 'display':'Request display power-off locally.',
 'wake-disable':'Disable wake-word listening locally; keep the service running.',
 'listening-mode':'Matched a voice listening-mode command; no AI needed.',
 'desktop':'Matched a local screen/desktop control; no AI needed.',
 'system':'Read local system information; no AI needed.',
 'brightness':'Use Windows brightness controls and read back the result.',
 'brightness-step':'Adjust Windows brightness and read back the result.',
 'volume-step':'Adjust Windows audio volume and read back the result.',
 'vscode':'Open a configured project in VS Code; no AI needed.',
 'timer':'Manage a local timer with an offline alert; no AI needed.',
 'power':'Matched an explicit device power command; no AI needed.',
 'close-app':'Request a configured application to close gracefully; no AI needed.',
 'local-help':'An incomplete sensitive command was blocked locally.',
 'gmail-commit':'Matched an exact owner Gmail confirmation. Commit its stored account-bound proposal once.',
 'gmail-cancel':'Matched an exact owner Gmail cancellation. Cancel its stored proposal without changing Gmail.',
 'ai':'No local command matched. Sent to the configured AI assistant.',
 'gmail':'Matched the unread-email summary command. Retrieve read-only email data, then summarize if needed.',
 'time':'Matched a clock command. Read the local clock; no AI needed.',
 'date':'Matched a date command. Read the local calendar; no AI needed.',
 'volume':'Matched a volume percentage. Use Windows audio and read back the result.',
 'mute':'Matched mute/unmute. Use Windows audio and read back the result.',
 'media':'Matched a playback control. Use the current Windows media session and verify its state.',
 'app':'Matched a configured application alias. Open it and check the process.',
 'project':'Matched a project command. Open its configured folder and check the window.',
 'unknown-open':'Open command had no configured application/project alias.',
 'playlist':'Matched a saved playlist. Use the separate music browser.',
 'music':'Matched a song or artist request. Search YouTube Music, play the first track or shuffle the top artist using local Playwright; no AI call.',
 'choose':'Matched a numbered music choice from an earlier search.',
 'routine':'Matched a named routine. Run local steps in order, stopping on failure.',
 'remember':'Matched a durable-memory instruction. Save and read back the fact.',
 'forget':'Matched a memory deletion instruction.',
 'stop':'Matched cancellation. Ask active requests to stop; do not replay them.',
 'browser-login':'Matched the separate browser sign-in command.'}

class Activity:
    def __init__(self,state):
        self.root=Path(state);self.root.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.root/'activity.sqlite3',timeout=2)
        self.db.row_factory=sqlite3.Row
        self.db.execute('PRAGMA journal_mode=WAL')
        self.db.execute('PRAGMA secure_delete=ON')
        self.db.executescript('''
        CREATE TABLE IF NOT EXISTS activity(id TEXT PRIMARY KEY,started TEXT NOT NULL,channel TEXT,kind TEXT NOT NULL,record TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS activity_started ON activity(started);
        CREATE TABLE IF NOT EXISTS preferences(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS checkpoints(key TEXT PRIMARY KEY,value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS deleted(id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS deleted_sessions(session TEXT PRIMARY KEY,deleted_at TEXT NOT NULL);
        ''');self.db.commit();self.remove_routine_events();self.live={};self.pending={};self.faults=0;self.last_prune=0
    def remove_routine_events(self):
        # These are live status signals, not useful request history.
        ids=[]
        for row in self.db.execute("SELECT id,record FROM activity WHERE kind='system'"):
            if json.loads(row['record']).get('system_event') in ROUTINE_EVENTS:ids.append(row['id'])
        with self.db:
            self.db.executemany('DELETE FROM activity WHERE id=?',[(ident,) for ident in ids])
        return len(ids)
    def settings(self):
        return {**DEFAULTS,**{r['key']:json.loads(r['value']) for r in self.db.execute('SELECT * FROM preferences')}}
    def set_settings(self,settings):
        if set(settings)-set(DEFAULTS):raise ValueError('Unknown recording setting')
        for k,v in settings.items():
            if k=='retention_days':
                if type(v) is not int or not 1<=v<=365:raise ValueError('Retention must be 1 to 365 days')
            elif type(v) is not bool:raise ValueError('Recording controls must be boolean')
        with self.db:
            for k,v in settings.items():self.db.execute('INSERT OR REPLACE INTO preferences VALUES(?,?)',(k,json.dumps(v)))
        self.prune(force=True)
        self.system('privacy_changed','Recording settings updated',settings)
        return self.settings()
    def checkpoint(self,key,value=None):
        if value is None:
            r=self.db.execute('SELECT value FROM checkpoints WHERE key=?',(key,)).fetchone();return json.loads(r[0]) if r else None
        with self.db:self.db.execute('INSERT OR REPLACE INTO checkpoints VALUES(?,?)',(key,json.dumps(value)))
    def deleted_sessions(self):
        return {r['session']:r['deleted_at'] for r in self.db.execute('SELECT * FROM deleted_sessions')}
    def session_record_visible(self,record,cutoffs=None):
        sid=record.get('session')
        if not sid:return True
        cutoffs=self.deleted_sessions() if cutoffs is None else cutoffs
        cutoff=cutoffs.get(sid)
        if cutoff is None:return True
        # Imported copies never restore a deleted chat. Only new live requests
        # can create fresh dashboard history if JARVIS continues the same session.
        if record.get('source')!='live':return False
        try:return datetime.fromisoformat(record['started'].replace('Z','+00:00'))>datetime.fromisoformat(cutoff)
        except (KeyError,ValueError,TypeError):return False
    def save(self,r):
        if not self.session_record_visible(r):return
        if self.db.execute('SELECT 1 FROM deleted WHERE id=?',(r['id'],)).fetchone():return
        if r['started']<datetime.fromtimestamp(time.time()-self.settings()['retention_days']*86400,timezone.utc).isoformat():return
        with self.db:self.db.execute('INSERT OR REPLACE INTO activity VALUES(?,?,?,?,?)',(r['id'],r['started'],r.get('channel'),r.get('kind','request'),json.dumps(clean(r),ensure_ascii=False)))
    def begin(self,ident,text,channel,config,capture=None):
        self.prune();s=self.settings()
        r={'id':ident,'started':now(),'kind':'request','source':'live','channel':channel,'input':clean(text) if s['record_text'] else None,
           'status':'running','configured_model':config['ai']['model'],'effort':config['ai']['effort'],'model':None,'model_source':'not yet reported',
           'llm_calls':0,'events':[],'response':'','memory':[],'capture':capture or {},'recording':s,'service_start':self.checkpoint('service_start')}
        if not s['record_text']:r['capture']={k:v for k,v in r['capture'].items() if k!='fast_text'}
        self.live[ident]=r;self.save(r)
        for event in self.pending.pop(ident,[]):self.event(ident,event)
    def event(self,ident,event):
        r=self.live.get(ident)
        if not r:
            r=self.get(ident)
            if not r:
                if self.db.execute('SELECT 1 FROM deleted WHERE id=?',(ident,)).fetchone():return
                if event.get('type')=='timing' and event.get('stage')=='first_audio_playback':
                    if len(self.pending)>=256:self.pending.pop(next(iter(self.pending)))
                    self.pending.setdefault(ident,[]).append(event)
                    self.pending[ident]=self.pending[ident][-8:]
                return
        e=clean(dict(event));typ=e.get('type');s=r.get('recording',self.settings())
        if not s['record_text']:
            e.pop('normalized',None);e.pop('argument',None);e.pop('command',None)
        if typ=='text':
            if s['record_responses']:
                combined=r.get('response','')+event.get('text','');r['response']=combined[:64000]
                if len(combined)>64000:r['response_truncated']=True
            if 'verified' in e:r['verified']=e['verified']
            if 'speak' in e:r['speech_allowed']=e['speak']
            return
        if typ=='timing':
            stage=e.get('stage')
            if stage=='routing':r.update(route=e.get('route'),route_reason=e.get('reason'))
            if stage=='adapter_submission':r['llm_calls']=e.get('llm_calls',1)
            if stage=='action_completion':r['verified']=e.get('verified')
        if typ=='context':
            r.update(session=e.get('session'),session_resumed=e.get('resumed'),memory=clean(e.get('memory',[])) if s['record_memory'] else [],memory_count=e.get('memory_count',0))
            if not s['record_memory']:e.pop('memory',None)
        if typ=='submitted':
            r['session']=e.get('session',r.get('session'));r['turn_id']=e.get('turn_id')
        if typ=='model':r.update(model=e.get('model'),model_source=e.get('source','provider'),effort=e.get('effort',r.get('effort')))
        if typ=='usage':r['usage']=e.get('usage',e)
        if typ=='error':
            r.update(status='uncertain' if e.get('uncertain') else 'failed',error=e.get('text'))
        if typ=='completion' and r.get('status') not in {'failed','uncertain'}:r['status']=e.get('status','completed')
        if typ=='confirmation':r['status']='confirmation_required'
        # Approval payloads and external bodies are deliberately not journaled.
        if typ=='approval':e={k:e[k] for k in ('type','approval_id','method','timestamp') if k in e}
        e.setdefault('timestamp',now())
        if len(r['events'])<600:r['events'].append(e)
        else:r['events_truncated']=True
        self.save(r)
    def finish(self,ident,elapsed_ms):
        r=self.live.pop(ident,None)
        if not r:return
        r.update(finished=now(),total_ms=round(elapsed_ms,3))
        if r['status']=='running':r['status']='uncertain';r['error']='Request ended without a completion result. Inspect before repeating.'
        r['events'].append({'type':'timing','stage':'request_finished','elapsed_ms':r['total_ms'],'timestamp':r['finished']})
        self.save(r)
    def system(self,kind,title,details=None):
        if kind in ROUTINE_EVENTS:return
        r={'id':str(uuid.uuid4()),'kind':'system','source':'system monitor','started':now(),'channel':'system','status':'info','input':title,'system_event':kind,'details':clean(details or {}),'events':[]}
        self.save(r)
    def get(self,ident):
        row=self.db.execute('SELECT record FROM activity WHERE id=?',(ident,)).fetchone()
        record=json.loads(row[0]) if row else None
        return record if record and self.session_record_visible(record) else None
    def records(self):
        cutoffs=self.deleted_sessions()
        return [record for row in self.db.execute('SELECT record FROM activity ORDER BY started DESC')
                if self.session_record_visible(record:=json.loads(row[0]),cutoffs)]
    def _delete_ids(self,ids):
        for key in ids:
            row=self.db.execute('SELECT record FROM activity WHERE id=?',(key,)).fetchone()
            record=json.loads(row[0]) if row else None
            if record and record.get('turn_id'):
                provider_key='codex:'+record['turn_id']
                self.db.execute('INSERT OR IGNORE INTO deleted VALUES(?)',(provider_key,))
                self.db.execute('DELETE FROM activity WHERE id=?',(provider_key,))
            self.db.execute('INSERT OR IGNORE INTO deleted VALUES(?)',(key,))
            self.db.execute('DELETE FROM activity WHERE id=?',(key,))
    def delete(self,ident=None):
        ids=[ident] if ident else [r[0] for r in self.db.execute('SELECT id FROM activity')]
        with self.db:self._delete_ids(ids)
        self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        return len(ids)
    def delete_session(self,session):
        if not isinstance(session,str) or not session.strip() or len(session)>200:raise ValueError('Invalid session')
        # Acquire the write lock before choosing records so another journal
        # connection cannot add an old exchange between selection and deletion.
        try:
            self.db.execute('BEGIN IMMEDIATE')
            ids=[row['id'] for row in self.db.execute('SELECT id,record FROM activity')
                 if json.loads(row['record']).get('session')==session]
            self.db.execute('INSERT OR REPLACE INTO deleted_sessions VALUES(?,?)',(session,now()))
            self._delete_ids(ids)
            self.db.commit()
        except Exception:
            self.db.rollback();raise
        self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)')
        return len(ids)
    def prune(self,force=False):
        if not force and time.monotonic()-self.last_prune<60:return
        self.last_prune=time.monotonic()
        cutoff=datetime.fromtimestamp(time.time()-self.settings()['retention_days']*86400,timezone.utc).isoformat()
        with self.db:self.db.execute('DELETE FROM activity WHERE started<?',(cutoff,))
    def config(self,c):
        visible={k:c[k] for k in ('service','ai','apps','projects','routines','aliases','playlists','voice','memory')}
        visible['connections']={k:{x:v for x,v in c[k].items() if x not in {'owner_chat_id','client_file','token_file'}} for k in ('browser','gmail','telegram')}
        old=self.checkpoint('effective_config')
        if old!=visible:
            def flatten(value,prefix=''):
                result={}
                for key,item in value.items():
                    name=prefix+key
                    if isinstance(item,dict):result.update(flatten(item,name+'.'))
                    else:result[name]=item
                return result
            before=flatten(old or {});after=flatten(visible)
            changes=[{'setting':key,'before':before.get(key),'after':after.get(key)} for key in sorted(set(before)|set(after)) if before.get(key)!=after.get(key)]
            self.system('configuration_changed','Effective configuration loaded' if old is None else 'Effective configuration changed',{'changes':changes,'source':c.get('_path'),'initial':old is None})
            self.checkpoint('effective_config',visible)
        return clean(visible)
    def close(self):self.db.close()

class SafeJournal:
    """Observability failures never repeat or prevent an assistant action."""
    def __init__(self,state,enabled=True):
        self.store=None;self.faults=0
        if not enabled:return
        try:self.store=Activity(state)
        except Exception:self.faults+=1
    def call(self,method,*args,**kwargs):
        try:
            if self.store:return getattr(self.store,method)(*args,**kwargs)
        except Exception:self.faults+=1
        return None
