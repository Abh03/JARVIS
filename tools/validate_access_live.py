"""Owner-authorized, read-only capability smoke test through the real adapter."""
import asyncio,json
from pathlib import Path
from thin_jarvis.config import load
from thin_jarvis.adapters.codex import CodexAdapter

async def main():
    c=load();a=CodexAdapter(c);sid=None
    try:
        sid=await a.start_session()
        print(json.dumps({'inventory':a.tool_inventory,'sandbox':c['ai']['sandbox']}),flush=True)
        request=(
            'This is an owner-authorized read-only capability check. '
            'Use terminal to check that C:\\Users\\ASUS exists (outside the default workspace), without listing contents. '
            'Read the Computer Use skill and use node_repl with @oai/sky to count open windows, without reporting their titles. '
            'Use jarvis_browser to navigate to https://example.com, report the page title, and close that test browser. '
            'Use web search to find the official Python website. '
            'Apart from the dedicated test browser, do not change files or apps, send messages, or capture screenshots. '
            'Report which checks succeeded, and any actual errors. Do not print private window titles or tab URLs.'
        )
        events=[]
        async for e in a.submit(sid,request,[]):
            events.append(e)
            if e.type=='approval':await a.approve(e.data['approval_id'],False)
            if e.type in {'error','completion','tool'}:print(json.dumps(e.wire(),ensure_ascii=True),flush=True)
        print(''.join(e.text for e in events if e.type=='text'),flush=True)
        report={'sandbox':c['ai']['sandbox'],'tools':a.tool_inventory,'events':[e.wire() for e in events if e.type in {'text','error','completion','tool'}]}
        Path('validation/access-live.json').write_text(json.dumps(report,indent=2),encoding='utf-8')
        assert any(e.type=='completion' and e.data.get('status')=='completed' for e in events)
    finally:
        if sid:
            try:await a._rpc('thread/archive',{'threadId':sid})
            except Exception:pass
        await a.close()

if __name__=='__main__':asyncio.run(main())
