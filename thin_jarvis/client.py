from __future__ import annotations
import json,uuid
from pathlib import Path
import aiohttp

class Client:
    def __init__(self,c):self.c=c;self.session=None
    async def __aenter__(self):
        value=(Path(self.c['service']['state_dir'])/'client-token').read_text(encoding='ascii').strip()
        self.session=aiohttp.ClientSession(headers={'Authorization':'Bearer '+value},timeout=aiohttp.ClientTimeout(total=None,sock_connect=5,sock_read=650),trust_env=False)
        return self
    async def __aexit__(self,*args):await self.session.close()
    def url(self,path):return f'http://127.0.0.1:{self.c["service"]["port"]}{path}'
    async def request(self,method,path,data=None):
        async with self.session.request(method,self.url(path),json=data) as r:
            if r.status!=200:raise RuntimeError(f'Service HTTP {r.status}: '+(await r.text())[:200])
            return await r.json()
    async def ask(self,text,request_id=None,channel='local',confirmed=False,capture=None,required=None):
        ident=request_id or str(uuid.uuid4())
        async with self.session.post(self.url('/ask'),json={'text':text,'request_id':ident,'channel':channel,'confirmed':confirmed,'capture':capture,'required_capabilities':required or []}) as r:
            if r.status!=200:raise RuntimeError(f'Service HTTP {r.status}: '+(await r.text())[:200])
            async for line in r.content:
                if line.strip():yield json.loads(line)
