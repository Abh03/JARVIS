"""Readable chats grouped by real provider session IDs, never by guessed timestamps."""
from __future__ import annotations
from .activity import clean


def chat_turns(records,session):
    return sorted((r for r in records if r.get('kind')=='request' and r.get('session')==session),key=lambda r:(r['started'],r['id']))


def chats(records,current=(),deleted=()):
    current_by_id={sid:channel for channel,sid in current}
    sessions={r['session'] for r in records if r.get('kind')=='request' and r.get('session')}|(set(current_by_id)-set(deleted))
    result=[]
    for sid in sessions:
        turns=chat_turns(records,sid)
        current_channel=current_by_id.get(sid)
        current_channels={'voice','local'} if current_channel=='personal' else {current_channel} if current_channel else set()
        channels=sorted({r.get('channel') for r in turns if r.get('channel')}|current_channels)
        first_input=next((r.get('input') for r in turns if r.get('input')),None)
        result.append({'id':sid,'title':clean(first_input[:90]) if first_input else 'Conversation with no saved request text',
                       'channels':channels,'turn_count':len(turns),'started':turns[0]['started'] if turns else None,
                       'updated':turns[-1].get('finished') or turns[-1]['started'] if turns else None,
                       'models':sorted({r['model'] for r in turns if r.get('model')}),'current':sid in current_by_id})
    return sorted(result,key=lambda r:(r.get('updated') or '',r['id']),reverse=True)


def chat_page(records,session,before=None,limit=100):
    turns=chat_turns(records,session)
    end=len(turns)
    if before is not None:
        index=next((i for i,r in enumerate(turns) if r['id']==before),None)
        if index is None:raise ValueError('Message cursor is no longer available')
        end=index
    start=max(0,end-limit);page=turns[start:end]
    fields=('id','input','response','started','finished','status','model','total_ms','error','source','recording','response_truncated','session','turn_id')
    return {'session':session,'turns':[{k:r.get(k) for k in fields} for r in page],
            'next_before':page[0]['id'] if start and page else None,'total':len(turns),'older_count':start}
