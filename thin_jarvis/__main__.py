from __future__ import annotations
import asyncio,argparse,importlib.util,json,shutil,statistics,subprocess,sys,tempfile,time,uuid
from pathlib import Path
from dataclasses import asdict
from .config import load
from .client import Client
from .security import secure_directory,token

def doctor(c):
    state=secure_directory(c['service']['state_dir']);token(state)
    checks={'python':sys.version.split()[0],'bind':f'127.0.0.1:{c["service"]["port"]}','adapter':c['ai']['adapter'],'model':c['ai']['model'],'state_owner_only':True,'gmail':'unconnected','telegram':'unconnected','music':'unconnected','voice':'not listening'}
    exe=shutil.which('codex.exe')
    if exe:
        version=subprocess.run([exe,'--version'],capture_output=True,text=True,timeout=10)
        auth=subprocess.run([exe,'login','status'],capture_output=True,text=True,timeout=10)
        checks['codex_version']=version.stdout.strip();checks['codex_existing_login']=auth.returncode==0
    else:checks['codex_existing_login']=False
    checks['optional_packages']={name:bool(importlib.util.find_spec(name)) for name in ['playwright','pycaw','winsdk','vosk','sounddevice','pywhispercpp','googleapiclient']}
    checks['voice_whisper_model']=Path(c['voice']['whisper_model']).is_file()
    checks['voice_wake_model']=Path(c['voice']['wake_model']).is_dir()
    from .gmail import Gmail
    checks['gmail']=Gmail(c).accounts()
    checks['telegram']='token present; not probed' if (state/'telegram-token').is_file() else 'unconnected'
    checks['tts']={'primary':c.get('tts',{}).get('primary','windows'),'fallback':c.get('tts',{}).get('fallback'),'credentials_present':{p:(state/'tts'/f'{p}-key').is_file() for p in ('elevenlabs','gemini')}}
    checks['unsupported_adapters']=['Claude','Antigravity'];checks['codex_browser_desktop']='discovered from native MCP tools on connection'
    checks['ai_access']={key:c['ai'][key] for key in ('workspace','sandbox','approval_policy','web_search')}
    async def live():
        try:
            async with Client(c) as client:return await client.request('GET','/health')
        except Exception:return {'service':'not running'}
    checks['live']=asyncio.run(live())
    from .voice_runtime import live_voice_status
    checks['voice']=live_voice_status(c)
    print(json.dumps(checks,indent=2))

async def benchmark(c,offline):
    from .service import Engine
    from .memory import Memory
    from .adapters.fake import FakeAdapter
    results=[]
    if offline:
        with tempfile.TemporaryDirectory(prefix='thin-benchmark-') as directory:
            memory=Memory(Path(directory)/'memory.db');adapter=FakeAdapter();engine=Engine(c,adapter,memory,record_activity=False)
            try:
                for command in ['What time is it?','date','Explain a binary search']:
                    for i in range(6):
                        before=adapter.calls;start=time.perf_counter();first=None
                        events=[]
                        async for event in engine.run(command,str(uuid.uuid4())):
                            events.append(event)
                            if event['type']=='text' and first is None:first=(time.perf_counter()-start)*1000
                        results.append({'request':command,'mode':('cold' if before==0 else 'warm') if adapter.calls>before else ('first_local_sample' if i==0 else 'warm'),'total_ms':round((time.perf_counter()-start)*1000,3),'first_text_ms':round(first or 0,3),'llm_calls':adapter.calls-before,'synthetic_ai':command=='Explain a binary search'})
            finally:await engine.close()
    else:
        async with Client(c) as client:
            for command in ['What time is it?','What is 23 times 17? Reply briefly.']:
                for i in range(3):
                    start=time.perf_counter();first=None;calls=0;cold=False
                    async for e in client.ask(command):
                        if e['type']=='text' and first is None:first=(time.perf_counter()-start)*1000
                        if e['type']=='completion':calls=e.get('llm_calls',0)
                        if e['type']=='timing' and e.get('stage')=='adapter_submission':cold=e.get('cold',False)
                        if e['type']=='error':raise RuntimeError(e['text'])
                    results.append({'request':command,'mode':('cold' if cold else 'warm') if calls else ('first_local_sample' if i==0 else 'warm'),'total_ms':round((time.perf_counter()-start)*1000,3),'first_text_ms':round(first or 0,3),'llm_calls':calls,'synthetic_ai':False})
    report={'benchmark':'offline in-process; synthetic AI' if offline else 'running service; real adapter','samples':results,'warm_medians':{cmd:round(statistics.median(r['total_ms'] for r in results if r['request']==cmd and r['mode']=='warm'),3) for cmd in dict.fromkeys(r['request'] for r in results)}}
    path=Path(c['service']['state_dir'])/('benchmark-offline.json' if offline else 'benchmark-live.json');path.write_text(json.dumps(report,indent=2));print(json.dumps(report,indent=2))

async def run(args,c):
    if args.command=='serve':
        from .service import serve
        await serve(c);return 0
    if args.command=='benchmark':await benchmark(c,args.offline);return 0
    async with Client(c) as client:
        if args.command=='ask':
            ident=str(uuid.uuid4());print('Request '+ident,file=sys.stderr);failed=False;has_text=False
            try:
                async for e in client.ask(args.text,ident,confirmed=args.confirm,required=args.require):
                    if args.json:print(json.dumps(e,ensure_ascii=False),flush=True)
                    elif e['type']=='text':print(e['text'],end='',flush=True);has_text=True
                    elif e['type']=='error':print(e['text'],file=sys.stderr);failed=True
                    elif e['type']=='sources':
                        print('Sources'+(' (retrieval truncated)' if e.get('truncated') else '')+':')
                        for source in e['sources']:print(f'[{source["id"]}] {source["source"]}')
                    elif e['type']=='confirmation':print(e['text']);failed=True
                    elif e['type']=='approval':
                        print('\nApproval '+e['approval_id']+': '+json.dumps({key:e.get('details',{}).get(key) for key in ('kind','cwd','command')},ensure_ascii=False),file=sys.stderr)
                        print('Review above, then in another terminal run: python -m thin_jarvis approve '+e['approval_id']+' --accept (or --decline)',file=sys.stderr)
                if has_text and not args.json:print()
            except (KeyboardInterrupt,asyncio.CancelledError):
                await client.request('POST','/cancel',{'request_id':ident});raise
            return 1 if failed else 0
        if args.command=='memory':
            if args.action=='list':result=await client.request('GET','/memory')
            elif args.action=='set':result=await client.request('PUT','/memory',{'key':args.key,'value':args.value,'kind':args.kind})
            else:result=await client.request('DELETE','/memory',{'key':args.key})
        elif args.command=='status':result=await client.request('GET','/health')
        elif args.command=='stop':result=await client.request('POST','/shutdown',{})
        elif args.command=='cancel':result=await client.request('POST','/cancel',{'request_id':args.request_id})
        elif args.command=='approve':result=await client.request('POST','/approve',{'approval_id':args.approval_id,'accepted':args.accept})
        elif args.command=='browser-login':
            async for e in client.ask('browser-login'):
                if e['type'] in {'text','error'}:print(e['text'])
            return 0
        else:raise ValueError('Unknown command')
        if not (args.command=='status' and args.quiet):print(json.dumps(result,indent=2))
        return 0

def main():
    parser=argparse.ArgumentParser(prog='thin_jarvis');parser.add_argument('--config')
    sub=parser.add_subparsers(dest='command',required=True)
    for name in ['doctor','serve','stop','browser-login']:sub.add_parser(name)
    sub.add_parser('status').add_argument('--quiet',action='store_true',help='Return readiness via exit code without printing expected connection errors')
    auth=sub.add_parser('gmail-auth');auth.add_argument('--account',default='personal',help='Mailbox alias, e.g. personal or work');auth.add_argument('--access',choices=['read-only','read-write'])
    sub.add_parser('gmail-accounts')
    disconnect=sub.add_parser('gmail-disconnect');disconnect.add_argument('--account',required=True)
    migrate=sub.add_parser('gmail-import-legacy');migrate.add_argument('--account',required=True)
    search=sub.add_parser('gmail-search');search.add_argument('query');search.add_argument('--account',default='');search.add_argument('--limit',type=int)
    for name in ('gmail-read','gmail-thread'):
        read=sub.add_parser(name);read.add_argument('id');read.add_argument('--account',required=True);read.add_argument('--limit',type=int)
    labels=sub.add_parser('gmail-labels');labels.add_argument('--account',required=True)
    prepare=sub.add_parser('gmail-prepare');prepare.add_argument('--file',required=True,help='JSON proposal file; no Gmail write occurs')
    for name in ('gmail-commit','gmail-cancel','gmail-operation'):
        operation=sub.add_parser(name);operation.add_argument('id')
    ask=sub.add_parser('ask');ask.add_argument('text');ask.add_argument('--confirm',action='store_true');ask.add_argument('--json',action='store_true');ask.add_argument('--require',action='append',default=[],choices=['files','terminal','browser','desktop','streaming','sessions','cancellation','approvals'])
    mem=sub.add_parser('memory');ms=mem.add_subparsers(dest='action',required=True);ms.add_parser('list')
    put=ms.add_parser('set');put.add_argument('key');put.add_argument('value');put.add_argument('--kind',default='preference',choices=['preference','laptop','project','routine'])
    forget=ms.add_parser('forget');forget.add_argument('key')
    bench=sub.add_parser('benchmark');bench.add_argument('--offline',action='store_true')
    cancel=sub.add_parser('cancel');cancel.add_argument('request_id')
    approve=sub.add_parser('approve');approve.add_argument('approval_id');group=approve.add_mutually_exclusive_group(required=True);group.add_argument('--accept',action='store_true');group.add_argument('--decline',action='store_true')
    voice=sub.add_parser('voice');voice.add_argument('--self-test',action='store_true')
    args=parser.parse_args()
    try:
        c=load(args.config)
        if args.command=='doctor':doctor(c);return 0
        if args.command.startswith('gmail-') or args.command in {'benchmark','voice'}:
            secure_directory(c['service']['state_dir'])
        if args.command.startswith('gmail-'):
            from .gmail import Gmail
            gmail=Gmail(c)
            if args.command=='gmail-auth':result=gmail.authorize(args.account,args.access)
            elif args.command=='gmail-accounts':result=gmail.accounts()
            elif args.command=='gmail-disconnect':result=gmail.store.disconnect(args.account)
            elif args.command=='gmail-import-legacy':result=gmail.import_legacy(args.account)
            elif args.command=='gmail-search':result=gmail.search(args.account,args.query,args.limit)
            elif args.command=='gmail-labels':result=gmail.writes.labels(args.account)
            elif args.command=='gmail-prepare':
                from .gmail import execute_email
                arguments=json.loads(Path(args.file).read_text(encoding='utf-8-sig'))
                if not isinstance(arguments,dict) or arguments.get('action') not in {'prepare_send','prepare_draft','prepare_modify','prepare_label'}:
                    raise ValueError('Proposal file must contain a prepare action')
                result=execute_email(gmail,arguments)
            elif args.command=='gmail-commit':result=gmail.writes.commit(args.id)
            elif args.command=='gmail-cancel':result=gmail.writes.cancel(args.id)
            elif args.command=='gmail-operation':result=gmail.writes.status(args.id)
            else:result=gmail.read(args.account,args.id,args.command=='gmail-thread',args.limit)
            print(json.dumps(result,indent=2,ensure_ascii=False) if isinstance(result,dict) else result)
            return 1 if isinstance(result,dict) and result.get('errors') and not result.get('messages') else 0
        if args.command=='voice':
            from .voice import self_test,listen
            if args.self_test:print(json.dumps(self_test(c),indent=2));return 0
            return asyncio.run(listen(c))
        return asyncio.run(run(args,c)) or 0
    except KeyboardInterrupt:return 130
    except Exception as e:
        if args.command=='status' and args.quiet:return 1
        # Do not expose third-party exception strings that could contain credentials.
        from .windows import ActionError
        if isinstance(e,ActionError):print(str(e),file=sys.stderr)
        elif isinstance(e,(ValueError,FileNotFoundError,ConnectionError)):
            print(f'{type(e).__name__}: check configuration, service status and README.',file=sys.stderr)
        else:print(f'{type(e).__name__}: operation failed; run doctor. No automatic retry.',file=sys.stderr)
        return 1

if __name__=='__main__':raise SystemExit(main())
