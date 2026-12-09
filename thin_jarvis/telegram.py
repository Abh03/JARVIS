from __future__ import annotations
import asyncio,json,logging
from pathlib import Path
import aiohttp
from .client import Client

# Telegram has its own owner-bound opt-in listener.
def allowed(update,owner):
    msg=update.get('message',{})
    return (str(msg.get('chat',{}).get('id',''))==str(owner)
            and str(msg.get('from',{}).get('id',''))==str(owner)
            and not msg.get('from',{}).get('is_bot',False)
            and msg.get('chat',{}).get('type')=='private' and isinstance(msg.get('text'),str))

def reply_parts(text):
    # 1900 code points fit even when every character occupies two UTF-16 units.
    return [text[i:i+1900] for i in range(0,len(text),1900)]


async def deliver_job_notifications(c,store):
    """Independent of getUpdates, so a worker never blocks receiving owner replies."""
    path=Path(c['service']['state_dir'])/'telegram-token'
    owner=c['telegram'].get('owner_chat_id')
    if not path.is_file() or not isinstance(owner,str) or not owner.isdigit():return
    key=path.read_text(encoding='ascii').strip()
    if not key:return
    log=logging.getLogger('thin_jarvis.metadata')
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=20),trust_env=False) as http:
        while True:
            notice=store.claim_notice('telegram')
            if not notice:
                await asyncio.sleep(2);continue
            state='uncertain'
            try:
                for part in reply_parts(notice['text']):
                    async with http.post('https://api.telegram.org/bot'+key+'/sendMessage',json={'chat_id':owner,'text':part}) as response:
                        result=await response.json()
                        if response.status!=200 or not result.get('ok'):raise RuntimeError('Delivery unconfirmed')
                state='delivered'
            except asyncio.CancelledError:
                store.notice_result(notice['id'],'uncertain');raise
            except Exception:log.info(json.dumps({'integration':'telegram','status':'job_delivery_uncertain','replayed':False}))
            store.notice_result(notice['id'],state)

async def poll(c):
    state=Path(c['service']['state_dir']);keyfile=state/'telegram-token';log=logging.getLogger('thin_jarvis.metadata')
    if not keyfile.is_file():log.info(json.dumps({'integration':'telegram','status':'unconnected'}));return
    key=keyfile.read_text(encoding='ascii').strip();owner=c['telegram']['owner_chat_id'];offsetfile=state/'telegram-offset'
    if not isinstance(owner,str) or not owner.lstrip('-').isdigit():
        log.info(json.dumps({'integration':'telegram','status':'unconnected','reason':'owner_chat_id_missing_or_invalid'}));return
    try:offset=int(offsetfile.read_text()) if offsetfile.exists() else None
    except ValueError:
        log.info(json.dumps({'integration':'telegram','status':'failed','reason':'invalid_offset_no_replay'}));return
    if not key:log.info(json.dumps({'integration':'telegram','status':'unconnected'}));return
    # Bot API embeds its token in the official endpoint. Never log request URLs/errors.
    base='https://api.telegram.org/bot'+key+'/'
    try:
        async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=40),trust_env=False) as http,Client(c) as local:
            if offset is None:
                # On first opt-in, discard old queued messages instead of executing stale commands.
                async with http.post(base+'getUpdates',json={'offset':-1,'timeout':0,'allowed_updates':['message']}) as r:initial=await r.json()
                if not initial.get('ok'):raise RuntimeError('Telegram authorization failed')
                offset=max((u['update_id']+1 for u in initial.get('result',[])),default=0);offsetfile.write_text(str(offset))
            failures=0
            while True:
                try:
                    async with http.post(base+'getUpdates',json={'offset':offset,'timeout':25,'allowed_updates':['message']}) as r:body=await r.json()
                    if not body.get('ok'):
                        if body.get('error_code') in {401,403,409}:
                            log.info(json.dumps({'integration':'telegram','status':'stopped','reason':'authorization_or_competing_listener'}));return
                        raise RuntimeError('Telegram polling failed')
                    if failures:log.info(json.dumps({'integration':'telegram','status':'reconnected'}))
                    failures=0
                except asyncio.CancelledError:raise
                except Exception:
                    failures+=1
                    log.info(json.dumps({'integration':'telegram','status':'reconnecting','attempt':failures}))
                    await asyncio.sleep(min(30,2**min(failures,5)))
                    continue
                for update in body['result']:
                    # Commit before dispatch: an uncertain restart never repeats an action.
                    offset=update['update_id']+1;offsetfile.write_text(str(offset))
                    if not allowed(update,owner):continue # Silent rejection, including groups.
                    await handle_message(update,owner,http,base,local)
    except asyncio.CancelledError:raise
    except Exception:log.info(json.dumps({'integration':'telegram','status':'failed_or_unconnected','replayed':False}))


async def handle_message(update,owner,http,base,local):
    """Single owner-checked ingress used by polling and explicit simulated updates."""
    if not allowed(update,owner):return {'accepted':False}
    log=logging.getLogger('thin_jarvis.metadata')
    text=update['message']['text'];answer='';approval=False;sources=[];email_review_id=None;completed=False
    if text.split('@')[0] in {'/start','/help'}:
        answer='JARVIS is connected to your computer. Send a question or work request. Substantial tasks run in the background and their questions/results arrive here. Use /tasks for progress, or answer task <ID> <your answer> to reply to a task question. You can also answer through voice. Tool approvals must be reviewed locally. Your computer must be awake and online.'
    else:
        try:
            async for event in local.ask(text,channel='telegram'):
                if event['type'] in {'text','error','confirmation'}:answer+=event.get('text','')
                if event.get('email_review_id'):email_review_id=event['email_review_id']
                if event['type']=='completion':completed=event.get('status')=='completed'
                if event['type']=='sources':sources=event['sources']
                if event['type']=='approval':
                    approval=True
                    await local.request('POST','/approve',{'approval_id':event['approval_id'],'accepted':False})
        except asyncio.CancelledError:raise
        except Exception:
            answer+='\nThe JARVIS connection was interrupted. The command was not retried; inspect any action before repeating it.'
    if approval:answer+=' Tool approval was declined; review it from the local client.'
    source_text=('\nSources:\n'+'\n'.join(f'[{s["id"]}] {s["source"]}' for s in sources)) if sources else ''
    reply=(answer or 'No verified response was produced.')+source_text
    try:
        for part in reply_parts(reply):
            async with http.post(base+'sendMessage',json={'chat_id':owner,'text':part}) as r:
                sent=await r.json()
                if not sent.get('ok'):raise RuntimeError('Telegram delivery failed; not retried')
        if email_review_id and completed:
            await local.request('POST','/gmail/review-delivered',{'operation_id':email_review_id,'channel':'telegram'})
    except asyncio.CancelledError:raise
    except Exception:
        log.info(json.dumps({'integration':'telegram','status':'reply_delivery_uncertain','replayed':False}))
    return {'accepted':True,'completed':completed,'reply':reply}
