"""Owner-only document uploads; bot credentials stay outside model context."""
from __future__ import annotations

import asyncio
import hashlib
import json
import mimetypes
import sqlite3
from contextlib import contextmanager
from pathlib import Path

import aiohttp

from .windows import ActionError, OutcomeUnknown

MAX_DOCUMENT_BYTES=50*1024*1024

TELEGRAM_TOOL={'type':'function','name':'jarvis_telegram','deferLoading':False,
    'description':'Send an owner-requested local file to the owner\'s configured private Telegram chat. Use action=send_document with the exact absolute path found on this computer. No --confirm is needed. The destination and bot credentials are handled locally; do not ask for them or read token files. Only report success when state=sent. Never automatically retry an uncertain upload.',
    'inputSchema':{'type':'object','additionalProperties':False,
        'properties':{'action':{'type':'string','enum':['send_document']},
            'path':{'type':'string'},'caption':{'type':'string','maxLength':1024}},
        'required':['action','path']}}

TELEGRAM_POLICY='''\nTELEGRAM FILE DELIVERY: When the owner asks you to send a local file, resume, CV or document to their Telegram chat, find the exact file and use jarvis_telegram action=send_document. This is a quick foreground task, not background work. No --confirm is needed. The tool uploads the actual file to the configured owner chat, not a path or a download link. Do not read bot credentials or use terminal/browser HTTP workarounds. Report sent only after the tool returns state=sent. An uncertain result must be inspected in Telegram, never automatically retried.\n'''


class TelegramDelivery:
    def __init__(self,c):
        self.c=c;self.state=Path(c['service']['state_dir'])

    @contextmanager
    def _db(self):
        self.state.mkdir(parents=True,exist_ok=True)
        db=sqlite3.connect(self.state/'telegram-deliveries.sqlite3',timeout=10)
        db.execute('CREATE TABLE IF NOT EXISTS deliveries(id TEXT PRIMARY KEY,state TEXT NOT NULL,result TEXT)')
        try:
            with db:yield db
        finally:db.close()

    def _claim(self,key):
        with self._db() as db:
            claimed=db.execute("INSERT OR IGNORE INTO deliveries VALUES(?,'executing',NULL)",(key,)).rowcount
            if claimed:return None
            state,result=db.execute('SELECT state,result FROM deliveries WHERE id=?',(key,)).fetchone()
        if state=='sent':return json.loads(result)
        raise OutcomeUnknown('This Telegram upload was already attempted. Inspect the chat; no file was uploaded again.')

    def _finish(self,key,state,result):
        with self._db() as db:db.execute('UPDATE deliveries SET state=?,result=? WHERE id=?',(state,json.dumps(result),key))

    async def execute(self,arguments,delivery_key):
        if not isinstance(arguments,dict) or set(arguments)-{'action','path','caption'} or arguments.get('action')!='send_document':
            raise ActionError('Use send_document with the exact absolute local file path.')
        raw_path=arguments.get('path');caption=arguments.get('caption','')
        if not isinstance(raw_path,str) or not Path(raw_path).is_absolute():raise ActionError('Provide an absolute local file path.')
        if not isinstance(caption,str) or len(caption)>1024:raise ActionError('Telegram captions must be at most 1024 characters.')
        owner=self.c['telegram'].get('owner_chat_id')
        if not self.c['telegram']['enabled'] or not isinstance(owner,str) or not owner.isdigit() or int(owner)<=0:
            raise ActionError('Telegram is not connected to an owner private chat. Complete Telegram pairing first.')
        try:
            path=Path(raw_path).resolve(strict=True)
            if not path.is_file():raise OSError()
            size=path.stat().st_size
            if not 0<size<=MAX_DOCUMENT_BYTES:raise ActionError('Choose a non-empty file of at most 50 MB for Telegram.')
            key=(self.state/'telegram-token').read_text(encoding='ascii').strip()
            if not key:raise ActionError('Telegram bot credentials are unavailable. Complete Telegram pairing first.')
        except (OSError,ValueError):raise ActionError('The file or Telegram connection is unavailable. Check the exact file path and pairing.') from None
        ident=hashlib.sha256(delivery_key.encode('utf-8')).hexdigest()
        # Claim durably before any network request. No automatic upload retry.
        previous=self._claim(ident)
        if previous:return previous
        try:
            with path.open('rb') as document:
                form=aiohttp.FormData()
                form.add_field('chat_id',owner)
                if caption:form.add_field('caption',caption)
                form.add_field('document',document,filename=path.name,
                    content_type=mimetypes.guess_type(path.name)[0] or 'application/octet-stream')
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=120),trust_env=False) as http:
                    async with http.post('https://api.telegram.org/bot'+key+'/sendDocument',data=form) as response:
                        body=await response.json()
                        if response.status!=200 or not body.get('ok'):
                            if 400<=response.status<500:
                                self._finish(ident,'rejected',{'state':'rejected'})
                                raise ActionError('Telegram rejected the document upload. Check the bot connection and file; no retry was made.')
                            raise OutcomeUnknown('Telegram upload could not be verified. Inspect the chat before requesting another send.')
                        message=body.get('result',{})
                        if (not message.get('message_id') or str(message.get('chat',{}).get('id'))!=owner
                                or not message.get('document',{}).get('file_id')):
                            raise OutcomeUnknown('Telegram returned no matching document receipt. Inspect the chat before requesting another send.')
            result={'state':'sent','filename':path.name,'message_id':message['message_id'],
                'bytes':size,'destination':'owner private Telegram chat'}
            self._finish(ident,'sent',result)
            return result
        except OutcomeUnknown:
            self._finish(ident,'uncertain',{'state':'uncertain'});raise
        except ActionError:raise
        except asyncio.CancelledError:
            self._finish(ident,'uncertain',{'state':'uncertain'});raise
        except Exception:
            self._finish(ident,'uncertain',{'state':'uncertain'})
            # HTTP errors include a token-bearing URL; never surface their text.
            raise OutcomeUnknown('Telegram upload outcome is uncertain. Inspect the chat; no automatic retry was made.') from None
