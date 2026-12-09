import asyncio
import json
import shutil
from pathlib import Path

import aiohttp
from aiohttp.test_utils import TestServer
from aiohttp import web
import pytest

from thin_jarvis import brave_runtime
from thin_jarvis.config import ROOT


async def test_registration_is_idle_and_only_cdp_discovery_starts_browser(config,monkeypatch):
    starts=[]
    async def version(request):return web.json_response({'webSocketDebuggerUrl':'ws://127.0.0.1:12345/devtools/browser/fixture'})
    browser=web.Application();browser.router.add_get('/json/version',version)
    async with TestServer(browser) as server:
        async def ensure(c):starts.append(c);return str(server.make_url('')).rstrip('/')
        monkeypatch.setattr(brave_runtime,'ensure_brave',ensure)
        runner,url=await brave_runtime.lazy_brave_endpoint(config)
        try:
            assert starts==[]
            async with aiohttp.ClientSession() as client:
                for headers in ({'Origin':'http://untrusted.invalid'},{'Host':'untrusted.invalid'}):
                    async with client.get(url+'/json/version',headers=headers) as response:assert response.status==403
                async with client.get(url+'/other') as response:assert response.status==404
                assert starts==[]
                async with client.get(url+'/json/version/') as response:
                    assert response.status==200 and (await response.json())['webSocketDebuggerUrl'].endswith('fixture')
                assert len(starts)==1
        finally:await runner.cleanup()


async def test_browser_start_failure_is_sanitized(config,monkeypatch):
    async def ensure(c):raise brave_runtime.ActionError('private error detail')
    monkeypatch.setattr(brave_runtime,'ensure_brave',ensure)
    runner,url=await brave_runtime.lazy_brave_endpoint(config)
    try:
        async with aiohttp.ClientSession() as client:
            async with client.get(url+'/json/version') as response:
                assert response.status==503 and 'private error' not in await response.text()
    finally:await runner.cleanup()


async def test_real_browser_mcp_lists_tools_without_launch_then_connects_on_use(config,tmp_path,monkeypatch):
    """Pinned real MCP runtime + isolated headless browser; no user Brave touched."""
    from playwright.async_api import async_playwright
    node=shutil.which('node.exe') or shutil.which('node')
    script=ROOT/'tools'/'browser_runtime'/'node_modules'/'@playwright'/'mcp'/'cli.js'
    if not node or not script.exists():pytest.skip('Pinned MCP runtime not installed')
    starts=[];contexts=[];process=None
    async with async_playwright() as playwright:
        async def ensure(c):
            starts.append(True)
            context=await playwright.chromium.launch_persistent_context(str(tmp_path/'browser'),headless=True,args=['--remote-debugging-port=0'])
            contexts.append(context)
            await context.pages[0].set_content('<h1>Lazy browser fixture</h1>')
            port=(tmp_path/'browser'/'DevToolsActivePort').read_text().splitlines()[0]
            return 'http://127.0.0.1:'+port
        monkeypatch.setattr(brave_runtime,'ensure_brave',ensure)
        runner,url=await brave_runtime.lazy_brave_endpoint(config)
        try:
            process=await asyncio.create_subprocess_exec(node,str(script),'--cdp-endpoint',url,
                '--output-dir',str(tmp_path/'output'),stdin=asyncio.subprocess.PIPE,stdout=asyncio.subprocess.PIPE,stderr=asyncio.subprocess.DEVNULL)
            async def rpc(ident,method,params):
                process.stdin.write((json.dumps({'jsonrpc':'2.0','id':ident,'method':method,'params':params})+'\n').encode());await process.stdin.drain()
                async with asyncio.timeout(35):
                    while True:
                        raw=await process.stdout.readline()
                        assert raw,'MCP exited before replying'
                        message=json.loads(raw)
                        if message.get('id')==ident:
                            assert 'error' not in message,message
                            return message['result']
            await rpc(1,'initialize',{'protocolVersion':'2024-11-05','capabilities':{},'clientInfo':{'name':'lazy-browser-test','version':'1'}})
            process.stdin.write(b'{"jsonrpc":"2.0","method":"notifications/initialized"}\n');await process.stdin.drain()
            listing=await rpc(2,'tools/list',{})
            assert any(t['name']=='browser_snapshot' for t in listing['tools'])
            assert starts==[], 'MCP startup/discovery must not launch a browser'
            result=await rpc(3,'tools/call',{'name':'browser_snapshot','arguments':{}})
            assert not result.get('isError'),result
            assert len(starts)==1
            assert 'Lazy browser fixture' in json.dumps(result)
        finally:
            if process and process.returncode is None:
                process.terminate();await process.wait()
            await runner.cleanup()
            for context in contexts:await context.close()


async def test_adapter_cleanup_closes_lazy_bridge(config):
    from thin_jarvis.adapters.codex import CodexAdapter
    adapter=CodexAdapter(config);closed=[]
    class Runner:
        async def cleanup(self):closed.append(True)
    adapter.browser_bridge=Runner()
    await adapter.close()
    assert closed==[True] and adapter.browser_bridge is None


async def test_music_still_starts_and_reuses_shared_brave(config,monkeypatch):
    from types import SimpleNamespace
    from playwright import async_api
    from thin_jarvis.browser import MusicBrowser
    starts=[];connections=[];foreground=[]
    async def ensure(c):starts.append(True);return 'http://127.0.0.1:12345'
    async def front():foreground.append(True)
    page=SimpleNamespace(url='https://music.youtube.com/',is_closed=lambda:False,bring_to_front=front)
    browser=SimpleNamespace(is_connected=lambda:True,contexts=[SimpleNamespace(pages=[page])])
    async def connect(endpoint):connections.append(endpoint);return browser
    async def start():return SimpleNamespace(chromium=SimpleNamespace(connect_over_cdp=connect))
    monkeypatch.setattr(brave_runtime,'ensure_brave',ensure)
    monkeypatch.setattr(async_api,'async_playwright',lambda:SimpleNamespace(start=start))
    config['ai']['browser_mcp_enabled']=True
    music=MusicBrowser(config)
    await music.connect();await music.connect()
    assert starts==[True] and connections==['http://127.0.0.1:12345'] and len(foreground)==2
