"""Prepared, account-bound Gmail changes. Sending waits for owner confirmation.

Persist the claim before the network write. A crash or timeout leaves the operation
consumed/uncertain rather than allowing an accidental duplicate send.
"""
from __future__ import annotations

import base64
import json
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from email.headerregistry import Address
from email.message import EmailMessage
from email.policy import SMTP
from pathlib import Path

from .gmail_store import protect
from .windows import ActionError, OutcomeUnknown

TTL = 15 * 60
MODIFY = {
    'archive': ([], ['INBOX']), 'unarchive': (['INBOX'], []),
    'mark_read': ([], ['UNREAD']), 'mark_unread': (['UNREAD'], []),
    'star': (['STARRED'], []), 'unstar': ([], ['STARRED']),
}


def identifier(value):
    if not isinstance(value,str) or not re.fullmatch(r'[A-Za-z0-9_-]{1,200}',value):
        raise ActionError('Use an exact Gmail message or label ID from a tool result.')
    return value


def addresses(values):
    if not isinstance(values,list) or len(values)>50:
        raise ActionError('Recipients must be a list of at most 50 bare email addresses.')
    result=[]
    for value in values:
        if not isinstance(value,str) or len(value)>254 or re.search(r'[\s<>;,\x00-\x1f\x7f]',value):
            raise ActionError('Use bare recipient email addresses without display names or control characters.')
        try:
            parsed=Address(addr_spec=value)
            if not parsed.username or not parsed.domain or '@' not in value:raise ValueError()
        except (ValueError,TypeError):
            raise ActionError('Invalid recipient email address.') from None
        result.append(str(parsed))
    return result


class GmailWrites:
    def __init__(self,gmail,state):
        self.gmail=gmail;self.path=Path(state)/'gmail-operations.sqlite3'

    @contextmanager
    def db(self):
        db=sqlite3.connect(self.path,timeout=10);db.row_factory=sqlite3.Row
        try:
            db.execute('''CREATE TABLE IF NOT EXISTS operations(
                id TEXT PRIMARY KEY, account_id TEXT NOT NULL, scope TEXT NOT NULL,
                state TEXT NOT NULL, expires REAL NOT NULL, payload BLOB NOT NULL,
                result TEXT)''')
            db.execute('CREATE TABLE IF NOT EXISTS send_reviews(scope TEXT PRIMARY KEY, operation_id TEXT NOT NULL)')
            with db:
                db.execute("UPDATE operations SET state='expired',payload=X'' WHERE state='pending' AND expires<?",(time.time(),))
                yield db
        finally:db.close()

    def _account(self,selector):
        from .gmail import WRITE_SCOPES
        if not selector or selector=='all':
            raise ActionError('Gmail writes require one explicit account alias or email; all is not allowed.')
        account=self.gmail._selected(selector)[0]
        stored=self.gmail.store.credentials(account['id'])
        if set(stored.get('scopes',[]))!=set(WRITE_SCOPES):
            raise ActionError('This mailbox is read-only. Reconnect using gmail-auth --account '+account['alias']+' --access read-write.')
        return account

    def clear_review(self,scope='personal'):
        with self.db() as db:db.execute('DELETE FROM send_reviews WHERE scope=?',(scope,))

    def mark_reviewed(self,ident,scope='personal'):
        review=self.review_send(ident,scope)
        if review.get('state')!='pending_owner_confirmation':raise ActionError('Review one pending email first.')
        with self.db() as db:
            db.execute('INSERT OR REPLACE INTO send_reviews VALUES(?,?)',(scope,ident))

    def confirm_reviewed(self,scope='personal'):
        with self.db() as db:
            row=db.execute('SELECT operation_id FROM send_reviews WHERE scope=?',(scope,)).fetchone()
            if row is None:raise ActionError('There is no reviewed email to confirm in this chat. Ask JARVIS to draft or review the email first.')
            db.execute('DELETE FROM send_reviews WHERE scope=?',(scope,))
        return self.commit(row['operation_id'],scope)

    def labels(self,account):
        selected=self.gmail._selected(account)[0];api=self.gmail._api(selected)
        try:
            result=api.users().labels().list(userId='me').execute(num_retries=0)
            return {'account':selected['alias'],'account_id':selected['id'],
                    'labels':[{k:label[k] for k in ('id','name','type') if k in label} for label in result.get('labels',[])]}
        except Exception as error:raise ActionError(self.gmail._error(selected,error)) from None
        finally:api.close()

    def prepare(self,arguments,scope='personal'):
        """Read-only preflight, then store an immutable encrypted proposal."""
        action=arguments.get('action');account=self._account(arguments.get('account',''))
        proposal={'account_id':account['id'],'account':account['alias'],'email':account['email']}
        api=None
        try:
            if action in {'prepare_send','prepare_draft'}:
                to=addresses(arguments.get('to',[]));cc=addresses(arguments.get('cc',[]));bcc=addresses(arguments.get('bcc',[]))
                if not to or len(to+cc+bcc)>50:raise ActionError('Provide at least one To address and at most 50 recipients in total.')
                subject=arguments.get('subject','');body=arguments.get('body','')
                if not isinstance(subject,str) or len(subject)>998 or re.search(r'[\x00-\x1f\x7f]',subject):
                    raise ActionError('Subject must be at most 998 characters without control characters.')
                if not isinstance(body,str) or not body.strip() or len(body)>100000 or '\x00' in body:
                    raise ActionError('Provide a non-empty plain-text body of at most 100000 characters.')
                proposal.update(kind='send' if action=='prepare_send' else 'draft',to=to,cc=cc,bcc=bcc,subject=subject,body=body)
                reply=arguments.get('reply_to_id')
                if reply:
                    api=self.gmail._api(account)
                    original=api.users().messages().get(userId='me',id=identifier(reply),format='metadata',
                        metadataHeaders=['Message-ID','References','Subject']).execute(num_retries=0)
                    headers={h['name'].lower():h['value'] for h in original.get('payload',{}).get('headers',[])}
                    message_id=headers.get('message-id','')
                    if not re.fullmatch(r'<[^<>\s]+>',message_id):raise ActionError('Reply target is missing a valid Message-ID header.')
                    original_subject=headers.get('subject','')
                    reply_subject=original_subject if original_subject.lower().startswith('re:') else 'Re: '+original_subject
                    if subject and subject!=reply_subject:raise ActionError('Reply subject must match '+reply_subject[:200])
                    if len(reply_subject)>998 or re.search(r'[\x00-\x1f\x7f]',reply_subject):raise ActionError('Reply subject cannot be safely encoded.')
                    references=headers.get('references','')
                    if re.search(r'[\r\n\x00]',references) or len(references)>10000:raise ActionError('Reply references cannot be safely encoded.')
                    proposal.update(subject=reply_subject,reply_to_id=reply,thread_id=identifier(original['threadId']),
                                    in_reply_to=message_id,references=(references+' '+message_id).strip())
                # Build before review to catch header/encoding errors before storing.
                self._raw(proposal)
            elif action=='prepare_modify':
                operation=arguments.get('operation');ids=arguments.get('message_ids')
                if operation not in {*MODIFY,'trash','untrash','add_label','remove_label'}:
                    raise ActionError('Unsupported mailbox operation. Permanent deletion is unavailable.')
                if not isinstance(ids,list) or not 1<=len(ids)<=50 or any(not isinstance(i,str) for i in ids) or len(set(ids))!=len(ids):
                    raise ActionError('Choose 1–50 distinct message IDs for this mailbox change.')
                ids=[identifier(i) for i in ids];api=self.gmail._api(account);targets=[]
                for ident in ids:
                    msg=api.users().messages().get(userId='me',id=ident,format='metadata',metadataHeaders=['Subject','From']).execute(num_retries=0)
                    headers={h['name'].lower():h['value'][:500] for h in msg.get('payload',{}).get('headers',[])}
                    targets.append({'id':ident,'subject':headers.get('subject',''),'from':headers.get('from','')})
                label_ids=arguments.get('label_ids',[])
                if operation in {'add_label','remove_label'}:
                    if not isinstance(label_ids,list) or not 1<=len(label_ids)<=20:raise ActionError('Choose 1–20 existing user label IDs.')
                    label_ids=[identifier(i) for i in label_ids]
                    existing=api.users().labels().list(userId='me').execute(num_retries=0).get('labels',[])
                    allowed={label['id'] for label in existing if label.get('type')=='user'}
                    if not set(label_ids)<=allowed:raise ActionError('Choose existing user label IDs returned by labels. Use named operations for system labels.')
                elif label_ids:raise ActionError('Label IDs apply only to add_label or remove_label.')
                proposal.update(kind='modify',operation=operation,message_ids=ids,targets=targets,label_ids=label_ids)
            elif action=='prepare_label':
                name=arguments.get('label_name')
                if not isinstance(name,str) or not name.strip() or len(name)>225 or re.search(r'[\x00-\x1f\x7f]',name):
                    raise ActionError('Provide a label name of 1–225 characters without control characters.')
                proposal.update(kind='label',label_name=name)
            else:raise ActionError('Unknown Gmail preparation action.')
        except (ActionError,ImportError):raise
        except Exception as error:raise ActionError(self.gmail._error(account,error)) from None
        finally:
            if api is not None:api.close()
        ident=uuid.uuid4().hex;expires=time.time()+TTL
        encrypted=protect(json.dumps(proposal,ensure_ascii=False).encode('utf-8'))
        with self.db() as db:
            # Remove expired private proposal content, keeping outcome records for replay protection.
            db.execute('DELETE FROM send_reviews WHERE scope=?',(scope,))
            db.execute("UPDATE operations SET state='expired',payload=X'' WHERE state='pending' AND expires<?",(time.time(),))
            db.execute('INSERT INTO operations VALUES(?,?,?,?,?,?,NULL)',(ident,account['id'],scope,'pending',expires,encrypted))
        return {'operation_id':ident,'state':'pending_owner_confirmation','expires_in_seconds':TTL,
                'preview':proposal,'confirmation_command':'confirm gmail '+ident,
                'instruction':'Show the exact account, recipients/body or target messages to the owner. No write has occurred. For sending, ask for a separate --confirm reply after the complete draft preview. The runtime binds that reply only after review delivery.'}

    @staticmethod
    def _raw(proposal):
        message=EmailMessage(policy=SMTP)
        message['From']=proposal['email'];message['To']=', '.join(proposal['to'])
        if proposal['cc']:message['Cc']=', '.join(proposal['cc'])
        if proposal['bcc']:message['Bcc']=', '.join(proposal['bcc'])
        message['Subject']=proposal['subject']
        if proposal.get('in_reply_to'):
            message['In-Reply-To']=proposal['in_reply_to'];message['References']=proposal['references']
        message.set_content(proposal['body'])
        result={'raw':base64.urlsafe_b64encode(message.as_bytes()).decode('ascii')}
        if proposal.get('thread_id'):result['threadId']=proposal['thread_id']
        return result

    def status(self,ident,scope='personal'):
        identifier(ident)
        with self.db() as db:
            row=db.execute('SELECT state,expires,result FROM operations WHERE id=? AND scope=?',(ident,scope)).fetchone()
        if row is None:raise ActionError('No Gmail proposal exists in this owner channel.')
        state='expired' if row['state']=='pending' and row['expires']<time.time() else row['state']
        # executing can also mean a previous process stopped mid-write. Never replay it.
        return {'operation_id':ident,'state':state,'result':json.loads(row['result']) if row['result'] else None,
                'instruction':'Never retry an executing or uncertain operation; inspect Gmail first.'}

    def review_send(self,ident='',scope='personal'):
        """Retrieve one immutable pending send for text/voice review, never send."""
        if ident:identifier(ident)
        with self.db() as db:
            if ident:
                rows=db.execute("SELECT id,payload,expires FROM operations WHERE id=? AND scope=? AND state='pending'",(ident,scope)).fetchall()
            else:
                rows=db.execute("SELECT id,payload,expires FROM operations WHERE scope=? AND state='pending' ORDER BY rowid DESC",(scope,)).fetchall()
        candidates=[]
        for row in rows:
            proposal=json.loads(protect(bytes(row['payload']),decrypt=True).decode('utf-8'))
            if proposal.get('kind')=='send':candidates.append((row,proposal))
        if not candidates:raise ActionError('There is no pending email ready for review. Prepare an email first.')
        if len(candidates)!=1:
            return {'state':'selection_required','pending_emails':[{'operation_id':r['id'],'account':p['account'],'subject':p['subject']} for r,p in candidates],
                    'instruction':'Ask the owner which subject/account to review, then call review_send with its operation ID. Do not pick silently.'}
        row,proposal=candidates[0]
        return {'operation_id':row['id'],'state':'pending_owner_confirmation','preview':proposal,
                'expires_in_seconds':max(0,int(row['expires']-time.time())),
                'confirmation_command':'confirm gmail '+row['id']}

    def cancel(self,ident,scope='personal'):
        identifier(ident)
        with self.db() as db:
            count=db.execute("UPDATE operations SET state='cancelled',payload=X'' WHERE id=? AND scope=? AND state='pending'",(ident,scope)).rowcount
        if count!=1:raise ActionError('No pending Gmail proposal was cancelled.')
        return {'operation_id':ident,'state':'cancelled'}

    def _finish(self,ident,state,result):
        with self.db() as db:
            db.execute("UPDATE operations SET state=?,result=?,payload=X'' WHERE id=?",(state,json.dumps(result),ident))

    def commit(self,ident,scope='personal'):
        identifier(ident)
        # One durable atomic claim across threads/processes; never replay on uncertainty.
        with self.db() as db:
            claimed=db.execute("UPDATE operations SET state='executing' WHERE id=? AND scope=? AND state='pending' AND expires>?",(ident,scope,time.time())).rowcount
            if claimed!=1:raise ActionError('Gmail proposal is absent, expired, cancelled or already attempted. Check its status; no write was replayed.')
            row=db.execute('SELECT account_id,payload FROM operations WHERE id=?',(ident,)).fetchone()
        api=None;write_started=False;write_returned=False;completed=[]
        try:
            proposal=json.loads(protect(bytes(row['payload']),decrypt=True).decode('utf-8'))
            account=self._account(row['account_id'])
            if proposal['email']!=account['email']:raise ActionError('Mailbox identity changed. Prepare the operation again.')
            api=self.gmail._api(account);kind=proposal['kind']
            if kind in {'send','draft'}:
                raw=self._raw(proposal)
                request=(api.users().messages().send(userId='me',body=raw) if kind=='send'
                         else api.users().drafts().create(userId='me',body={'message':raw}))
                write_started=True
                result=request.execute(num_retries=0)
                write_returned=True
                if not result.get('id'):raise OutcomeUnknown('Gmail did not return an operation ID.')
                outcome={'account':account['alias'],'kind':kind,'id':result['id'],
                         'message_id':result.get('message',{}).get('id',result['id'] if kind=='send' else None),
                         'status':'accepted by Gmail; delivery not verified' if kind=='send' else 'draft created in Gmail'}
            elif kind=='label':
                request=api.users().labels().create(userId='me',body={'name':proposal['label_name'],
                    'labelListVisibility':'labelShow','messageListVisibility':'show'})
                write_started=True;result=request.execute(num_retries=0);write_returned=True
                if not result.get('id'):raise OutcomeUnknown('Gmail did not return a label ID.')
                outcome={'account':account['alias'],'kind':'label','id':result['id'],'status':'label created'}
            else:
                operation=proposal['operation']
                for message_id in proposal['message_ids']:
                    if operation in {'trash','untrash'}:
                        request=getattr(api.users().messages(),operation)(userId='me',id=message_id)
                        add,remove=(['TRASH'],[]) if operation=='trash' else ([],['TRASH'])
                    else:
                        add,remove=MODIFY.get(operation,([],[]))
                        if operation=='add_label':add=proposal['label_ids']
                        if operation=='remove_label':remove=proposal['label_ids']
                        request=api.users().messages().modify(userId='me',id=message_id,body={'addLabelIds':add,'removeLabelIds':remove})
                    write_started=True;write_returned=False;result=request.execute(num_retries=0);write_returned=True
                    if result.get('id')==message_id and 'labelIds' not in result:
                        # Empty repeated fields can be omitted. Read the current
                        # message to verify rather than assuming an empty list.
                        result=api.users().messages().get(userId='me',id=message_id,
                            format='metadata',fields='id,labelIds').execute(num_retries=0)
                    labels=set(result.get('labelIds',[]))
                    if result.get('id')!=message_id or not set(add)<=labels or set(remove)&labels:
                        raise OutcomeUnknown('Gmail mailbox update could not be verified.')
                    completed.append(message_id)
                    # Persist partial progress before attempting the next message.
                    with self.db() as db:
                        db.execute('UPDATE operations SET result=? WHERE id=?',(json.dumps({'completed_message_ids':completed}),ident))
                outcome={'account':account['alias'],'kind':'modify','operation':operation,'completed_message_ids':completed,'status':'mailbox changes verified'}
            self._finish(ident,'succeeded',outcome)
            return {'operation_id':ident,'state':'succeeded','result':outcome}
        except Exception as error:
            uncertain=write_started
            # Google 4xx responses reject that request; earlier messages may still have completed.
            status=getattr(getattr(error,'resp',None),'status',None)
            if status and 400<=status<500 and not write_returned:uncertain=False
            state='uncertain' if uncertain else 'failed'
            outcome={'completed_message_ids':completed,'error':'Outcome uncertain; inspect Gmail before preparing another operation.' if uncertain else 'Operation rejected or preflight failed. Check connection and mailbox state.'}
            try:self._finish(ident,state,outcome)
            except Exception:pass  # The durable executing claim still prevents replay.
            if uncertain:raise OutcomeUnknown(outcome['error']) from None
            if isinstance(error,ActionError):raise
            raise ActionError(outcome['error']) from None
        finally:
            if api is not None:
                try:api.close()
                except Exception:pass
