"""Small authenticated mobile bridge. Production binds only the Tailscale IPv4.

It forwards requests to the unchanged loopback service and never exposes its token.
Audio stays in memory; request IDs are committed before transcription/dispatch.
"""
from __future__ import annotations

import argparse
import asyncio
import io
import ipaddress
import json
import secrets
import sqlite3
import subprocess
import time
import uuid
import wave
from pathlib import Path

from aiohttp import web
from .client import Client
from .config import load
from .voice_prompts import spoken_text
from .security import secure_directory

PORT = 18797
TAILNET = ipaddress.ip_network('100.64.0.0/10')
KEY = web.AppKey('mobile', object)


def private_ip(value):
    try:
        return ipaddress.ip_address(value) in TAILNET
    except ValueError:
        return False


def tailscale_ip():
    exe = Path(r'C:\Program Files\Tailscale\tailscale.exe')
    if not exe.is_file():
        raise RuntimeError('Install Tailscale and sign in on the PC and phone first.')
    result = subprocess.run([str(exe), 'ip', '-4'], capture_output=True, text=True,
                            timeout=10, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    address = result.stdout.strip()
    if result.returncode or not private_ip(address):
        raise RuntimeError('Tailscale is not connected; mobile bridge remains closed.')
    return address


def mobile_token(c):
    root = secure_directory(Path(c['service']['state_dir']) / 'mobile')
    path = root / 'phone-token'
    if not path.exists():
        with path.open('x', encoding='ascii') as handle:
            handle.write(secrets.token_urlsafe(48))
    value = path.read_text(encoding='ascii').strip()
    if len(value) < 40:
        raise ValueError('Invalid mobile credential')
    return value


def decode_wave(raw):
    try:
        with wave.open(io.BytesIO(raw), 'rb') as audio:
            if (audio.getnchannels(), audio.getsampwidth(), audio.getframerate(), audio.getcomptype()) != (1, 2, 16000, 'NONE'):
                raise ValueError('Expected mono 16 kHz 16-bit PCM WAV')
            frames = audio.getnframes()
            if not 3200 <= frames <= 400000:
                raise ValueError('Command audio must be between 0.2 and 25 seconds')
            pcm = audio.readframes(frames)
            if len(pcm) != frames * 2:
                raise ValueError('Incomplete audio')
            return pcm
    except (wave.Error, EOFError) as error:
        raise ValueError('Invalid WAV') from error


class Bridge:
    def __init__(self, c, client_factory=Client, transcriber=None):
        self.c = c
        self.client_factory = client_factory
        self.speech = transcriber
        self.lock = asyncio.Lock()
        self.active = None
        self.cancelled = False
        root = secure_directory(Path(c['service']['state_dir']) / 'mobile')
        self.db = sqlite3.connect(root / 'requests.sqlite3')
        self.db.execute('CREATE TABLE IF NOT EXISTS requests (id TEXT PRIMARY KEY, created REAL NOT NULL)')
        self.db.commit()

    def claim(self, ident):
        # Retain IDs: a lost response must never execute the same command twice.
        try:
            self.db.execute('INSERT INTO requests VALUES (?, ?)', (ident, time.time()))
            self.db.commit()
        except sqlite3.IntegrityError:
            raise web.HTTPConflict(text='Request already received. Inspect its result; do not retry.')

    def transcribe(self, pcm):
        if self.speech is None:
            from .speech_capture import LocalSpeech
            self.speech = LocalSpeech(self.c['voice']['whisper_model'])
            self.speech.set_project_names(self.c.get('projects',{}))
        return self.speech(pcm) if callable(self.speech) else self.speech.transcribe(pcm)

    async def execute(self, ident, text=None, pcm=None):
        if self.lock.locked():
            raise web.HTTPTooManyRequests(text='Another mobile command is active.')
        self.claim(ident)
        async with self.lock:
            self.active = ident
            self.cancelled = False
            try:
                if pcm is not None:
                    text = await asyncio.to_thread(self.transcribe, pcm)
                if self.cancelled:
                    return {'status': 'cancelled', 'text': 'Cancelled before execution.', 'request_id': ident}
                if not text or not text.strip():
                    return {'status': 'unclear', 'text': 'I could not understand that. Please wake me and try again.', 'request_id': ident}
                text = text.strip()
                answer = []
                status = 'completed'
                async with self.client_factory(self.c) as client:
                    async for event in client.ask(text, request_id=ident, channel='mobile'):
                        kind = event.get('type')
                        if kind in {'text', 'error', 'confirmation'}:
                            # Responses are spoken on the phone; do not play them on the PC.
                            answer.append(event.get('speech_text') or event.get('text', ''))
                        if kind == 'error':
                            status = 'error'
                        elif kind == 'confirmation':
                            status = 'confirmation_required'
                        elif kind == 'approval':
                            await client.request('POST', '/approve', {'approval_id': event['approval_id'], 'accepted': False})
                            answer.append('Tool approval was declined. Review this request on the computer.')
                            status = 'approval_required'
                        elif kind == 'completion' and status == 'completed':
                            status = event.get('status', 'completed')
                return {'request_id': ident, 'status': status, 'heard': text,
                        'text': spoken_text(''.join(answer)[:6000]) or 'No verified response was produced.'}
            except asyncio.CancelledError:
                await self.cancel(ident)
                raise
            except Exception:
                # Integration exceptions can contain URLs or credentials; never return/log them.
                return {'request_id': ident, 'status': 'uncertain',
                        'text': 'The connection was interrupted. Inspect the computer before repeating the command.'}
            finally:
                self.active = None

    async def cancel(self, ident):
        if ident != self.active:
            return False
        self.cancelled = True
        async with self.client_factory(self.c) as client:
            await client.request('POST', '/cancel', {'request_id': ident})
        return True


def make_app(c, bind, auth=None, client_factory=Client, transcriber=None, test_loopback=False):
    if not private_ip(bind) and not (test_loopback and bind == '127.0.0.1'):
        raise ValueError('Mobile bridge must bind a Tailscale address')
    supplied_auth = auth
    auth = auth or mobile_token(c)
    bridge = Bridge(c, client_factory, transcriber)

    @web.middleware
    async def protect(request, handler):
        if 'Origin' in request.headers or request.host != f'{bind}:{PORT}':
            raise web.HTTPForbidden(text='Untrusted origin or host')
        if not private_ip(request.remote or '') and not (test_loopback and request.remote == '127.0.0.1'):
            raise web.HTTPForbidden(text='Private network required')
        # Reload the production credential: revocation takes effect on the next request.
        try:
            expected = supplied_auth if supplied_auth is not None else (Path(c['service']['state_dir']) / 'mobile' / 'phone-token').read_text(encoding='ascii').strip()
        except OSError:
            raise web.HTTPUnauthorized(text='Phone access is disabled')
        if not secrets.compare_digest(request.headers.get('Authorization', ''), 'Bearer ' + expected):
            raise web.HTTPUnauthorized(text='Pair this phone first')
        try:
            return await handler(request)
        except (ValueError, KeyError, TypeError, json.JSONDecodeError):
            raise web.HTTPBadRequest(text='Invalid mobile request')

    app = web.Application(middlewares=[protect], client_max_size=801024)
    app[KEY] = bridge

    def request_id(request):
        value = request.headers.get('X-Request-ID', '')
        if str(uuid.UUID(value)) != value:
            raise ValueError('Invalid request ID')
        return value

    async def health(request):
        try:
            async with client_factory(c) as client:
                result = await client.request('GET', '/health')
            return web.json_response({'bridge': 'ready', 'computer': result.get('service', 'unknown'),
                                      'voice': 'local Whisper', 'busy': bridge.lock.locked()})
        except Exception:
            return web.json_response({'bridge': 'ready', 'computer': 'unavailable'}, status=503)

    async def command(request):
        ident = request_id(request)
        if request.content_type != 'application/json':
            raise web.HTTPUnsupportedMediaType()
        data = await request.json()
        if set(data) != {'text'} or not isinstance(data['text'], str) or not 0 < len(data['text'].strip()) <= 4000:
            raise ValueError('Invalid command')
        return web.json_response(await bridge.execute(ident, text=data['text']))

    async def voice(request):
        ident = request_id(request)
        if request.content_type != 'audio/wav':
            raise web.HTTPUnsupportedMediaType()
        pcm = decode_wave(await request.read())
        return web.json_response(await bridge.execute(ident, pcm=pcm))

    async def cancel(request):
        return web.json_response({'cancel_requested': await bridge.cancel(request_id(request))})

    async def cleanup(app):
        bridge.db.close()

    app.on_cleanup.append(cleanup)
    app.add_routes([web.get('/health', health), web.post('/command', command),
                    web.post('/voice', voice), web.post('/cancel', cancel)])
    return app


async def serve_bridge(c, address):
    import os
    state = Path(c['service']['state_dir']) / 'mobile'
    app = make_app(c, address)
    runner = web.AppRunner(app, access_log=None, shutdown_timeout=5)
    pidfile = state / 'bridge.pid'
    try:
        await runner.setup()
        await web.TCPSite(runner, address, PORT).start()
        pidfile.write_text(str(os.getpid()))
        while (state / 'enabled').exists() and not (state.parent / 'runtime-stop').exists():
            await asyncio.sleep(1)
        if app[KEY].active:
            try:
                await app[KEY].cancel(app[KEY].active)
            except Exception:
                pass
    finally:
        await runner.cleanup()
        if pidfile.exists() and pidfile.read_text() == str(os.getpid()):
            pidfile.unlink()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['prepare', 'serve', 'status', 'pair', 'revoke'])
    args = parser.parse_args()
    c = load()
    state = Path(c['service']['state_dir']) / 'mobile'
    mobile_token(c)
    if args.action == 'prepare':
        print('Mobile credential and private request ledger directory prepared. No network listener opened.')
    elif args.action == 'revoke':
        (state / 'enabled').unlink(missing_ok=True)
        (state / 'phone-token').write_text(secrets.token_urlsafe(48), encoding='ascii')
        (state / 'pairing.txt').unlink(missing_ok=True)
        print('Phone credential revoked. The bridge closes automatically; completed actions are not undone. Pair again before enabling.')
    elif args.action == 'pair':
        address = tailscale_ip()
        # Display only in the owner-opened local pairing window, never startup logs.
        (state / 'enabled').write_text('enabled', encoding='ascii')
        details = f'Computer address: http://{address}:{PORT}\nPhone token: {mobile_token(c)}\n'
        (state / 'pairing.txt').write_text(details, encoding='ascii')
        print(details)
    elif args.action == 'status':
        try:
            print(json.dumps({'tailscale': tailscale_ip(), 'enabled': (state / 'enabled').exists()}))
        except RuntimeError as error:
            print(str(error))
            raise SystemExit(1)
    else:
        if not (state / 'enabled').exists():
            raise SystemExit('Pair locally first. Bridge is disabled.')
        address = tailscale_ip()
        asyncio.run(serve_bridge(c, address))


if __name__ == '__main__':
    main()
