"""Read-only imports from existing metadata and only JARVIS-mapped Codex sessions."""
from __future__ import annotations
import json,sqlite3
from datetime import datetime,timezone
from pathlib import Path
from .activity import clean,ROUTES

def lines(path):
    try:
        with path.open(encoding='utf-8') as f:
            for line in f:
                try:yield json.loads(line)
                except (ValueError,TypeError):continue
    except OSError:return

def import_timings(store):
    paths=sorted(store.root.glob('timings.jsonl*'),reverse=True)
    signature=[(p.name,p.stat().st_size,p.stat().st_mtime_ns) for p in paths]
    if store.checkpoint('timings_import')==[list(x) for x in signature]:return
    grouped={}
    for p in paths:
        for e in lines(p):
            ident=e.get('request_id');stamp=e.get('timestamp')
            if not ident or not stamp:continue
            grouped.setdefault(ident,[]).append(e)
    for ident,events in grouped.items():
        old=store.get(ident)
        if old and old.get('source')=='live':continue
        route=next((e.get('route') for e in events if e.get('stage')=='routing'),None)
        finished=next((e for e in reversed(events) if e.get('stage')=='request_finished'),{})
        r={'id':ident,'kind':'request','source':'legacy timing','started':events[0]['timestamp'],'channel':'unknown','input':None,
           'status':'historical','route':route,'route_reason':ROUTES.get(route),'events':[{'type':'timing',**e} for e in events],
           'total_ms':finished.get('elapsed_ms'),'finished':finished.get('timestamp'),'llm_calls':max((e.get('llm_calls',0) for e in events),default=0),
           'gaps':['Original logs did not store the input, answer, channel or final status. Completion timing does not prove success.']}
        store.save(r)
    store.checkpoint('timings_import',signature)

def mapped_sessions(store):
    path=store.root/'memory.sqlite3'
    if not path.exists():return []
    try:
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
            has_policy=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='session_activity'").fetchone()
            if has_policy:
                return db.execute("SELECT channel,session FROM sessions WHERE provider='codex' AND channel NOT IN ('voice','local')").fetchall()
            return db.execute("SELECT channel,session FROM sessions WHERE provider='codex'").fetchall()
    except sqlite3.Error:return []

def tracked_sessions(store):
    # Retain IDs already known to JARVIS when a channel later starts a new chat.
    known={tuple(pair) for pair in (store.checkpoint('jarvis_sessions') or [])}
    # Legacy per-channel sessions remain readable without being labelled current.
    path=store.root/'memory.sqlite3'
    if path.exists():
        try:
            with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
                known.update(db.execute("SELECT channel,session FROM sessions WHERE provider='codex'").fetchall())
        except sqlite3.Error:pass
    known.update(mapped_sessions(store))
    known.update((r.get('channel') or 'unknown',r['session']) for r in store.records() if r.get('session'))
    result=sorted(known)
    if result!=[tuple(pair) for pair in (store.checkpoint('jarvis_sessions') or [])]:store.checkpoint('jarvis_sessions',result)
    return result


def import_codex(store,home=None):
    home=Path(home) if home else Path.home()/'.codex'
    known={r.get('turn_id'):r for r in store.records() if r.get('turn_id') and r.get('source')=='live'}
    settings=store.settings()
    for channel,sid in tracked_sessions(store):
        files=list((home/'sessions').glob(f'*/*/*/*{sid}*.jsonl'))+list((home/'archived_sessions').glob(f'*{sid}*.jsonl'))
        for path in files:
            stat=path.stat();signature=[stat.st_size,stat.st_mtime_ns]
            if store.checkpoint('rollout:'+str(path))==signature:continue
            turns={};current=None
            def get(tid,stamp):
                if not tid:return None
                if tid not in turns:
                    turns[tid]={'id':'codex:'+tid,'turn_id':tid,'session':sid,'kind':'request','source':'Codex history','channel':channel,'started':stamp,
                                'status':'historical','route':'ai','route_reason':'Recorded AI turn in the JARVIS conversation. Original router decision was not stored.',
                                'llm_calls':1,'events':[],'response':'','input':None,'gaps':['Imported from provider history; local routing, capture and speech timing were not recorded here.']}
                return turns[tid]
            for record in lines(path):
                p=record.get('payload',{});typ=record.get('type');stamp=record.get('timestamp');sub=p.get('type')
                if typ=='event_msg' and sub=='task_started':current=p.get('turn_id');get(current,stamp)
                if typ=='turn_context':
                    current=p.get('turn_id',current);r=get(current,stamp)
                    if r:r.update(model=p.get('model'),effort=p.get('effort'),model_source='provider turn context')
                r=get(p.get('turn_id') or current,stamp)
                if not r:continue
                if typ=='response_item' and p.get('type')=='message':
                    text='\n'.join(i.get('text','') for i in p.get('content',[]) if isinstance(i,dict))
                    if p.get('role')=='user' and 'Owner request:\n' in text:
                        if settings['record_text']:r['input']=clean(text.split('Owner request:\n',1)[1])
                        if settings['record_memory'] and 'Owner memory snapshot' in text:
                            try:r['memory']=clean(json.loads(text.split('\n',1)[1].split('\nOwner request:',1)[0]));r['memory_count']=len(r['memory'])
                            except ValueError:pass
                    if p.get('role')=='assistant' and p.get('phase')=='final_answer' and settings['record_responses']:r['response']=clean(text)
                if typ=='token_usage_record':
                    r['usage']={'turn':p.get('turn_token_usage',p.get('usage',{})),'thread':p.get('thread_token_usage',{})}
                if typ=='event_msg' and sub=='task_complete':
                    r.update(status='completed',finished=p.get('completed_at') or stamp,total_ms=p.get('duration_ms'),first_token_ms=p.get('time_to_first_token_ms'))
                if typ=='event_msg' and sub in {'turn_aborted','task_failed'}:r['status']='interrupted' if sub=='turn_aborted' else 'failed'
                if typ=='event_msg' and sub=='item_completed':
                    item=p.get('item',{});kind=item.get('type','')
                    if kind not in {'UserMessage','AgentMessage','Reasoning'}:
                        r['events'].append(clean({'type':'tool','name':kind,'status':item.get('status','completed'),'timestamp':stamp,'command':item.get('command'),'exit_code':item.get('exit_code',item.get('exitCode'))}))
            for tid,r in turns.items():
                existing=known.get(tid)
                if existing:
                    with store.db:store.db.execute('DELETE FROM activity WHERE id=?',('codex:'+tid,))
                    for key in ('model','model_source','usage'):
                        if key in r and not (key in {'model','model_source'} and existing.get('model_source')=='provider reroute notification'):existing[key]=r[key]
                    store.save(existing)
                else:store.save(r)
            store.checkpoint('rollout:'+str(path),signature)

def import_existing(store):
    import_timings(store);import_codex(store)
