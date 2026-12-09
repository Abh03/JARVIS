"""Shared, persistent Brave session for local Playwright and the browser MCP."""
from __future__ import annotations
import asyncio, subprocess
from pathlib import Path
import aiohttp
from .windows import ActionError

_lock = asyncio.Lock()


async def lazy_brave_endpoint(c):
    """CDP discovery bridge. Registering browser tools never launches Brave.

    Playwright asks /json/version only when it needs a browser connection. Return
    the real browser WebSocket URL then; CDP traffic goes straight to Brave.
    """
    from aiohttp import web
    allowed_host=''
    async def version(request):
        # This loopback bootstrap endpoint is not a web application or proxy.
        expected=allowed_host
        if request.headers.get('Origin') or request.host!=expected:
            raise web.HTTPForbidden(text='Rejected')
        try:
            endpoint=await ensure_brave(c)
            async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=3),trust_env=False) as session:
                async with session.get(endpoint+'/json/version') as response:
                    response.raise_for_status();data=await response.json()
            if not data.get('webSocketDebuggerUrl'):raise ValueError('Missing browser endpoint')
            return web.json_response(data)
        except (ActionError,OSError,ValueError,aiohttp.ClientError,asyncio.TimeoutError):
            raise web.HTTPServiceUnavailable(text='JARVIS browser could not start; no action was replayed.') from None
    app=web.Application();app.add_routes([web.get('/json/version',version),web.get('/json/version/',version)])
    runner=web.AppRunner(app,access_log=None)
    try:
        await runner.setup();site=web.TCPSite(runner,'127.0.0.1',0);await site.start()
        port=site._server.sockets[0].getsockname()[1]
        allowed_host=f'127.0.0.1:{port}'
        return runner,f'http://127.0.0.1:{port}'
    except BaseException:
        await runner.cleanup();raise

async def ensure_brave(c):
    async with _lock:
        profile = Path(c['service']['state_dir']) / 'agent-brave-browser'
        active = profile / 'DevToolsActivePort'
        async def endpoint():
            try:
                port = int(active.read_text().splitlines()[0])
                if not 1024 <= port <= 65535:return None
                url = f'http://127.0.0.1:{port}'
                async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=1)) as session:
                    async with session.get(url+'/json/version') as response:
                        data = await response.json()
                        if data.get('webSocketDebuggerUrl'):return url
            except (OSError, ValueError, IndexError, aiohttp.ClientError, asyncio.TimeoutError):pass
        url = await endpoint()
        if url:return url
        executable = c['ai']['browser_executable']
        if not Path(executable).is_file():raise ActionError('Configured JARVIS Brave executable is missing')
        profile.mkdir(parents=True, exist_ok=True)
        # Browser is independent of the service lifetime; cookies and open tabs survive restart.
        process = subprocess.Popen([executable, f'--user-data-dir={profile}',
            '--remote-debugging-address=127.0.0.1', '--remote-debugging-port=0',
            '--no-first-run', '--no-default-browser-check', 'https://music.youtube.com/'],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, 'DETACHED_PROCESS', 0))
        for _ in range(80):
            url = await endpoint()
            if url:return url
            await asyncio.sleep(.25)
        raise ActionError('Cannot connect to JARVIS Brave. Close its profile window and try again; no second profile was used.')
