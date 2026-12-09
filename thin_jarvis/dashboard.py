"""Loopback activity viewer with authenticated wake-listener control."""
from __future__ import annotations
import argparse,asyncio,hashlib,json,os,secrets,sqlite3,time,webbrowser
from datetime import datetime,timezone
from pathlib import Path
import aiohttp
from aiohttp import web
from .activity import Activity,clean,now
from .config import load,ROOT
from .history import import_existing,mapped_sessions
from .conversations import chats,chat_page
from .security import secure_directory,token
from .client import Client
from .status_io import read_json

UI=Path(__file__).parent/'ui'
PORT=18796
STORE_KEY=web.AppKey("activity_store",Activity)
MONITOR_KEY=web.AppKey("activity_monitor",asyncio.Task)

def search_text(value):
    # Search recorded content and identifiers, not universal JSON field names.
    if isinstance(value,dict):return ' '.join(search_text(v) for v in value.values())
    if isinstance(value,list):return ' '.join(search_text(v) for v in value)
    return '' if value is None else str(value).casefold()

async def reset_provider_conversation(c,session):
    try:
        async with Client(c) as client:
            async with client.session.post(client.url('/sessions/reset'),json={'session':session,'confirm':'RESET'},timeout=aiohttp.ClientTimeout(total=10)) as response:
                if response.status==409:raise web.HTTPConflict(text=await response.text())
                if response.status!=200:raise web.HTTPServiceUnavailable(text='JARVIS could not reset this conversation. Its dashboard history was not deleted. Start or restart JARVIS and try again.')
                result=await response.json()
                if result.get('reset') is not True or result.get('session')!=session:raise ValueError('Reset was not verified')
                return result
    except web.HTTPException:raise
    except Exception:raise web.HTTPServiceUnavailable(text='JARVIS is unavailable. Start it before resetting a conversation; no dashboard history was deleted.')

def read_state(root,name):
    try:return read_json(root/name)
    except (OSError,ValueError,TypeError):return {}

def make_dashboard(c,port=PORT,auth=None):
    root=secure_directory(c['service']['state_dir']);auth=auth or token(root);store=Activity(root)
    launches={};sessions={};cache={'health':{},'checked':0,'imported':0}
    wake_lock=asyncio.Lock()
    origin=f'http://127.0.0.1:{port}'
    @web.middleware
    async def guard(request,handler):
        if request.host!=f'127.0.0.1:{port}':raise web.HTTPForbidden(text='Untrusted host')
        supplied_origin=request.headers.get('Origin')
        if supplied_origin is not None and supplied_origin!=origin:raise web.HTTPForbidden(text='Untrusted origin')
        if request.path.startswith('/api/') and request.path!='/api/unlock':
            session=request.cookies.get('jarvis_activity','')
            if not session or sessions.get(session,0)<time.time():raise web.HTTPUnauthorized(text='Open JARVIS Activity from your desktop shortcut to sign in.')
            if request.method!='GET' and supplied_origin!=origin:raise web.HTTPForbidden(text='Same-origin request required')
        try:response=await handler(request)
        except (KeyError,ValueError,TypeError,json.JSONDecodeError):raise web.HTTPBadRequest(text='Invalid request')
        response.headers.update({'Cache-Control':'no-store','X-Content-Type-Options':'nosniff','Referrer-Policy':'no-referrer','X-Frame-Options':'DENY',
          'Content-Security-Policy':"default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
        return response
    app=web.Application(middlewares=[guard],client_max_size=65536)
    app[STORE_KEY]=store
    async def launch(request):
        if request.headers.get('Origin') is not None:raise web.HTTPForbidden()
        if not secrets.compare_digest(request.headers.get('Authorization',''),'Bearer '+auth):raise web.HTTPUnauthorized()
        launches.clear();code=secrets.token_urlsafe(40);launches[hashlib.sha256(code.encode()).hexdigest()]=time.time()+120
        return web.json_response({'url':origin+'/#unlock='+code})
    async def unlock(request):
        if request.headers.get('Origin')!=origin:raise web.HTTPForbidden()
        d=await request.json();code=d.get('code','')
        if not isinstance(code,str) or len(code)>200:raise web.HTTPForbidden()
        expiry=launches.pop(hashlib.sha256(code.encode()).hexdigest(),0)
        if expiry<time.time():raise web.HTTPUnauthorized(text='Launch link expired. Use the desktop shortcut again.')
        for k in list(sessions):
            if sessions[k]<time.time():sessions.pop(k)
        if len(sessions)>20:sessions.pop(next(iter(sessions)))
        session=secrets.token_urlsafe(40);sessions[session]=time.time()+43200
        response=web.json_response({'ready':True});response.set_cookie('jarvis_activity',session,httponly=True,samesite='Strict',max_age=43200,path='/')
        return response
    async def health():
        if time.monotonic()-cache['checked']<3:return cache['health']
        result={'service':'not running','adapter':{'connected':False},'active_requests':[]}
        try:
            async with Client(c) as client:result=await asyncio.wait_for(client.request('GET','/health'),2)
        except Exception:pass
        voice=read_state(root,'voice-status.json');supervisor=read_state(root,'voice-supervisor.json');failure=read_state(root,'voice-failure.json')
        def freshness(value):
            try:return round((datetime.now(timezone.utc)-datetime.fromisoformat(value['timestamp'])).total_seconds(),1)
            except (ValueError,KeyError,TypeError):return None
        result.update(voice_detail=voice,supervisor=supervisor,last_voice_failure=failure,voice_age_seconds=freshness(voice),supervisor_age_seconds=freshness(supervisor),wake_enabled=not (root/'wake-disabled').exists() and not (root/'voice-stop').exists())
        cache.update(health=clean(result),checked=time.monotonic());return cache['health']
    async def refresh():
        if time.monotonic()-cache['imported']>=5:
            try:import_existing(store);cache.pop('import_error',None)
            except Exception as e:cache['import_error']=type(e).__name__+' while importing older history; live recording is separate.'
            cache['imported']=time.monotonic()
        store.prune()
    async def activity(request):
        await refresh();live=await health();records=store.records()
        active=set(live.get('active_requests',[]))
        for r in records:
            if r.get('status')=='running' and live.get('service')=='ready' and r['id'] not in active:
                try:age=(datetime.now(timezone.utc)-datetime.fromisoformat(r['started'])).total_seconds()
                except ValueError:age=0
                if age>10:
                    r.update(status='uncertain',error='No longer active in the service. The process may have stopped before recording a final result.');store.save(r)
        counts={'requests':sum(r.get('kind')=='request' for r in records),'needs_attention':sum(r.get('status') in {'failed','uncertain','confirmation_required','interrupted'} for r in records),
                'local':sum(r.get('kind')=='request' and r.get('route') not in {'ai','gmail',None} for r in records),'ai':sum(r.get('llm_calls',0)>0 for r in records)}
        filtered=records
        if request.query.get('readable')=='1':filtered=[r for r in filtered if r.get('source')!='legacy timing']
        for key in ('channel','status','route','kind'):
            v=request.query.get(key)
            if v:filtered=[r for r in filtered if r.get(key)==v]
        query=request.query.get('q','').strip().casefold()
        if query:filtered=[r for r in filtered if query in search_text(r)]
        date=request.query.get('date')
        if date:
            from zoneinfo import ZoneInfo
            zone=ZoneInfo(c['service']['timezone'])
            filtered=[r for r in filtered if datetime.fromisoformat(r['started'].replace('Z','+00:00')).astimezone(zone).date().isoformat()==date]
        offset=max(0,int(request.query.get('offset','0')));limit=min(1000,max(1,int(request.query.get('limit','80'))))
        fields=('id','kind','source','channel','started','input','status','route','total_ms','model','configured_model','llm_calls','verified','error','finished','system_event')
        summaries=[{k:r.get(k) for k in fields} for r in filtered[offset:offset+limit]]
        return web.json_response({'items':summaries,'matched':len(filtered),'counts':counts,'health':live,'import_error':cache.get('import_error'),'timezone':c['service']['timezone'],'updated':now()})
    async def conversations(request):
        await refresh()
        records=store.records();summaries=chats(records,mapped_sessions(store),store.deleted_sessions())
        query=request.query.get('q','').strip().casefold();channel=request.query.get('channel','')
        if channel:summaries=[r for r in summaries if channel in r['channels']]
        if query:
            matches={r.get('session') for r in records if query in search_text({'input':r.get('input'),'response':r.get('response'),'session':r.get('session')})}
            summaries=[r for r in summaries if r['id'] in matches or query in search_text(r)]
        return web.json_response({'sessions':summaries,'timezone':c['service']['timezone']})
    async def conversation(request):
        await refresh();sid=request.match_info['session'];records=store.records()
        summary=next((r for r in chats(records,mapped_sessions(store),store.deleted_sessions()) if r['id']==sid),None)
        if summary is None:raise web.HTTPNotFound(text='No saved conversation found for this session')
        limit=min(100,max(1,int(request.query.get('limit','100'))))
        return web.json_response({'summary':summary,**chat_page(records,sid,request.query.get('before'),limit),'timezone':c['service']['timezone']})
    async def delete_conversation(request):
        d=await request.json()
        if isinstance(d,dict) and d.get('confirm')=='DELETE':raise web.HTTPConflict(text='Reload JARVIS Activity to delete and reset this conversation with the updated confirmation.')
        if not isinstance(d,dict) or d.get('confirm')!='RESET_AND_DELETE':raise ValueError('Deletion and reset must be confirmed')
        sid=request.match_info['session']
        await refresh();records=store.records()
        summary=next((r for r in chats(records,mapped_sessions(store),store.deleted_sessions()) if r['id']==sid),None)
        if summary is None:raise web.HTTPNotFound(text='This session has already been deleted or is not available.')
        live=await health();active=set(live.get('active_requests',[]))
        if (summary['current'] and active) or any(r['id'] in active and r.get('session')==sid for r in records):
            raise web.HTTPConflict(text='Wait for the current request to finish before deleting this session.')
        reset=await reset_provider_conversation(c,sid)
        count=store.delete_session(sid)
        return web.json_response({'deleted':count,'session':sid,'context_reset':reset['reset'],
            'scope':'Conversation context reset and dashboard exchanges deleted. Next requests use a fresh conversation. Saved memory, saved tasks and original Codex transcript files remain.'})
    async def detail(request):
        await refresh();r=store.get(request.match_info['ident'])
        if not r:raise web.HTTPNotFound(text='Activity not found or deleted')
        return web.json_response(r)
    async def settings(request):
        if request.method=='POST':return web.json_response(store.set_settings(await request.json()))
        return web.json_response(store.settings())
    async def wake(request):
        d=await request.json()
        if set(d)!={'enabled'} or type(d['enabled']) is not bool:raise ValueError()
        if wake_lock.locked():raise web.HTTPConflict(text='Wake listener is already changing. Please wait.')
        async with wake_lock:
            enabled=d['enabled'];disabled=root/'wake-disabled'
            if not enabled:disabled.write_text('disabled',encoding='ascii')
            script=ROOT/('Start-Thin-JARVIS-Voice.ps1' if enabled else 'Stop-Thin-JARVIS-Voice.ps1')
            import subprocess
            process=await asyncio.create_subprocess_exec('powershell.exe','-NoProfile','-NonInteractive','-ExecutionPolicy','Bypass','-File',str(script),cwd=ROOT,stdout=asyncio.subprocess.DEVNULL,stderr=asyncio.subprocess.DEVNULL,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            try:code=await asyncio.wait_for(process.wait(),90)
            except asyncio.TimeoutError:
                process.kill();await process.wait()
                raise web.HTTPGatewayTimeout(text='Listener change timed out. Check System health.')
            cache['checked']=0
            if code:raise web.HTTPServiceUnavailable(text='Listener readiness could not be verified. Check System health and diagnostic logs.')
            return web.json_response(await health())
    async def configuration(request):
        active=store.checkpoint('effective_config');disk=None;disk_error=None
        try:
            disk_c=load(c['_path']);disk={k:disk_c[k] for k in ('service','ai','voice','apps','projects','aliases','routines','playlists','memory')}
        except Exception as e:disk_error=type(e).__name__+' reading configuration'
        return web.json_response({'effective':clean(active),'file':c.get('_path'),'on_disk':clean(disk),'disk_error':disk_error,
                                 'restart_needed':bool(active and disk and any(active.get(k)!=v for k,v in disk.items())),'recording':store.settings()})
    async def memory(request):
        path=root/'memory.sqlite3'
        if not path.exists():return web.json_response([])
        with sqlite3.connect(path.as_uri()+'?mode=ro',uri=True) as db:
            db.row_factory=sqlite3.Row;rows=[clean(dict(r)) for r in db.execute('SELECT * FROM facts ORDER BY key')]
        return web.json_response(rows)
    async def export(request):
        await refresh();ident=request.query.get('id');records=[store.get(ident)] if ident else store.records()
        if request.query.get('session'):records=[r for r in records if r and r.get('session')==request.query['session']]
        payload={'exported':now(),'scope':'Dashboard copies only. Provider history, diagnostic logs and replay protection are separate.','settings':store.settings(),'records':[r for r in records if r]}
        return web.Response(text=json.dumps(payload,ensure_ascii=False,indent=2),content_type='application/json',headers={'Content-Disposition':'attachment; filename="jarvis-activity.json"'})
    async def delete(request):
        d=await request.json()
        if d.get('confirm')!='DELETE':raise ValueError()
        if d.get('id') is not None and not isinstance(d['id'],str):raise ValueError()
        return web.json_response({'deleted':store.delete(d.get('id')),'scope':'Dashboard copies only; provider history and original logs remain. Deleted entries will not be imported again.'})
    async def logs(request):
        names=['service.stderr.log','voice.stderr.log','supervisor.stderr.log','overlay.stderr.log','voice.stdout.log']
        output=[]
        for name in names:
            path=root/name
            try:
                with path.open('rb') as f:
                    f.seek(max(0,path.stat().st_size-18000));raw=f.read().decode('utf-8',errors='replace')
                output.append({'name':name,'text':'\n'.join(clean(x) for x in raw.splitlines()[-60:]),'updated':datetime.fromtimestamp(path.stat().st_mtime,timezone.utc).isoformat()})
            except OSError:output.append({'name':name,'text':'No log file yet.'})
        return web.json_response(output)
    async def static(request):
        name=request.match_info.get('name','index.html')
        if name not in {'index.html','app.js','style.css','icon.svg','chats.js'}:raise web.HTTPNotFound()
        return web.FileResponse(UI/name)
    app.add_routes([web.post('/launch',launch),web.post('/api/unlock',unlock),web.get('/api/activity',activity),web.get('/api/activity/{ident}',detail),web.get('/api/conversations',conversations),web.get('/api/conversations/{session}',conversation),web.post('/api/conversations/{session}/delete',delete_conversation),
                    web.get('/api/settings',settings),web.post('/api/settings',settings),web.post('/api/wake',wake),web.get('/api/config',configuration),web.get('/api/memory',memory),
                    web.get('/api/export',export),web.post('/api/delete',delete),web.get('/api/logs',logs),web.get('/',static),web.get('/{name}',static)])
    async def monitor():
        while True:
            try:await refresh();await health()
            except Exception:pass
            await asyncio.sleep(5)
    async def startup(app):app[MONITOR_KEY]=asyncio.create_task(monitor())
    async def cleanup(app):
        app[MONITOR_KEY].cancel();await asyncio.gather(app[MONITOR_KEY],return_exceptions=True);store.close()
    app.on_startup.append(startup);app.on_cleanup.append(cleanup)
    return app

async def open_existing(c,port):
    try:
        async with aiohttp.ClientSession(trust_env=False,timeout=aiohttp.ClientTimeout(total=3)) as client:
            async with client.post(f'http://127.0.0.1:{port}/launch',headers={'Authorization':'Bearer '+token(Path(c['service']['state_dir']))}) as r:
                if r.status!=200:return False
                data=await r.json();webbrowser.open(data['url']);return True
    except (OSError,aiohttp.ClientError,asyncio.TimeoutError):return False

async def main_async(args):
    c=load(args.config)
    if args.open and await open_existing(c,args.port):return
    app=make_dashboard(c,args.port);runner=web.AppRunner(app,access_log=None)
    try:
        await runner.setup()
        try:await web.TCPSite(runner,'127.0.0.1',args.port).start()
        except OSError:
            if args.open and await open_existing(c,args.port):return
            raise
        (Path(c['service']['state_dir'])/'dashboard.pid').write_text(str(os.getpid()))
        if args.open:await open_existing(c,args.port)
        await asyncio.Event().wait()
    finally:await runner.cleanup()

def main():
    p=argparse.ArgumentParser();p.add_argument('--open',action='store_true');p.add_argument('--port',type=int,default=PORT);p.add_argument('--config');args=p.parse_args()
    try:asyncio.run(main_async(args))
    except KeyboardInterrupt:pass
if __name__=='__main__':
    import sys,traceback
    try:
        # pythonw has no console; retain startup failures in private state.
        root=Path(load()['service']['state_dir']);root.mkdir(parents=True,exist_ok=True)
        with (root/'dashboard.stderr.log').open('a',encoding='utf-8') as errors:
            sys.stderr=errors
            main()
    except Exception as error:
        try:
            with (root/'dashboard.stderr.log').open('a',encoding='utf-8') as errors:
                errors.write(now()+' '+type(error).__name__+' while starting JARVIS Activity. Check installation and port 18796.\n')
        except Exception:pass

