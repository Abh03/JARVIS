from __future__ import annotations
import asyncio, uuid
from .base import Capabilities, Event

class FakeAdapter:
    capabilities=Capabilities()
    def __init__(self,config=None):
        self.calls=0;self.sessions={};self.closed=False
    async def start_session(self,resume=None):
        ident=resume or str(uuid.uuid4());self.sessions[ident]=asyncio.Event();return ident
    async def submit(self,session,text,memory):
        self.calls+=1;self.sessions[session].clear()
        yield Event('submitted')
        if text=='simulate uncertain action':
            yield Event('tool',data={'name':'fixture','status':'started'})
            yield Event('error','Outcome unknown; action was not replayed.',{'uncertain':True});return
        if text=='simulate integration failure':
            yield Event('error','Fixture integration unavailable.');return
        response='Offline adapter received the request. No external action was performed.'
        for word in response.split(' '):
            await asyncio.sleep(0.002 if text!='simulate slow' else 0.3)
            if self.sessions[session].is_set(): yield Event('completion',data={'status':'interrupted'});return
            yield Event('text',word+' ',{'phase':'final_answer'})
        yield Event('usage',data={'requests':self.calls,'synthetic':True})
        yield Event('completion',data={'status':'completed'})
    async def cancel(self,session):
        if session in self.sessions: self.sessions[session].set()
    async def approve(self,ident,accepted): raise ValueError('Fake adapter has no approvals')
    def usage(self,session): return {'requests':self.calls,'synthetic':True}
    async def health(self): return {'connected':not self.closed,'adapter':'fake','calls':self.calls}
    async def close(self): self.closed=True
