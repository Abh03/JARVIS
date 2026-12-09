"""Interactive token entry and nonce-bound owner pairing; never prints credentials."""
from __future__ import annotations
import asyncio,json,queue,re,secrets,threading,tomllib,webbrowser
from pathlib import Path
import aiohttp
from .config import load
from .security import secure_directory


def paired_owner(update,nonce):
    msg=update.get('message',{});chat=msg.get('chat',{});sender=msg.get('from',{})
    if (chat.get('type')=='private' and chat.get('id')==sender.get('id')
            and not sender.get('is_bot',False) and msg.get('text')=='/start '+nonce):
        return str(chat['id'])
    return None


def configured_text(text,owner):
    if not owner.isdigit():raise ValueError('Invalid private owner ID')
    pattern=r'(?ms)(^\[telegram\]\s*\n)(.*?)(?=^\[|\Z)'
    match=re.search(pattern,text)
    if not match:raise ValueError('Missing Telegram configuration')
    section=match.group(2)
    section,n=re.subn(r'(?m)^enabled\s*=.*$', 'enabled = true',section)
    section,m=re.subn(r'(?m)^owner_chat_id\s*=.*$',f'owner_chat_id = "{owner}"',section)
    if n!=1 or m!=1:raise ValueError('Ambiguous Telegram configuration')
    result=text[:match.start(2)]+section+text[match.end(2):]
    tomllib.loads(result)
    return result


async def pair(c,key,events):
    state=secure_directory(c['service']['state_dir'])
    if c['telegram']['enabled']:raise ValueError('Telegram is already enabled; stop its listener before pairing.')
    if not re.fullmatch(r'\d+:[A-Za-z0-9_-]{20,}',key):raise ValueError('The bot token format is invalid.')
    base='https://api.telegram.org/bot'+key+'/'
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=35),trust_env=False) as http:
        async def call(method,data=None):
            async with http.post(base+method,json=data or {}) as response:body=await response.json()
            if not body.get('ok'):raise ValueError('Telegram rejected the request. Check the bot token and connection.')
            return body['result']
        bot=await call('getMe')
        webhook=await call('getWebhookInfo')
        if webhook.get('url'):raise ValueError('This bot has a webhook. Use a new dedicated bot for JARVIS.')
        nonce=secrets.token_urlsafe(24)
        url='https://t.me/'+bot['username']+'?start='+nonce
        events.put(('open',url))
        events.put(('message','In the bot chat opened for you, press Start. Waiting for your account…'))
        offset=0
        deadline=asyncio.get_running_loop().time()+600
        while asyncio.get_running_loop().time()<deadline:
            updates=await call('getUpdates',{'offset':offset,'timeout':20,'allowed_updates':['message']})
            for update in updates:
                offset=update['update_id']+1
                owner=paired_owner(update,nonce)
                if not owner:continue
                source=Path(c['_path']);original=source.read_text(encoding='utf-8')
                updated=configured_text(original,owner)
                # Back up configuration before enabling. Token never enters configuration or logs.
                backup=state/'config-before-telegram.toml'
                if not backup.exists():backup.write_text(original,encoding='utf-8')
                (state/'telegram-token').write_text(key,encoding='ascii')
                (state/'telegram-offset').write_text(str(offset),encoding='ascii')
                temporary=source.with_suffix('.telegram.tmp')
                temporary.write_text(updated,encoding='utf-8');temporary.replace(source)
                (state/'telegram-setup-result.json').write_text(json.dumps({'status':'paired','bot_username':bot['username'],'owner_chat_id':owner}),encoding='utf-8')
                events.put(('done','Linked @'+bot['username']+' to your account. Return to Codex so JARVIS can be restarted and tested.'))
                return
        raise ValueError('Pairing timed out. Reopen setup and try again.')


def main():
    import tkinter as tk
    from tkinter import ttk
    c=load();events=queue.Queue();window=tk.Tk();window.title('Connect Telegram to JARVIS')
    window.geometry('650x310');window.attributes('-topmost',True)
    frame=ttk.Frame(window,padding=22);frame.pack(fill='both',expand=True)
    ttk.Label(frame,text='Connect your private JARVIS bot',font=('Segoe UI',16)).pack(anchor='w')
    ttk.Label(frame,text='Create a bot with @BotFather → /newbot, then paste its API token below.\nThe token stays on this computer. Do not paste it into the Codex chat.',wraplength=600).pack(anchor='w',pady=12)
    entry=ttk.Entry(frame,show='•',width=75);entry.pack(fill='x');entry.focus_set()
    status=tk.StringVar(value='Waiting for your bot token.')
    ttk.Label(frame,textvariable=status,wraplength=595).pack(anchor='w',pady=12)
    def connect():
        key=entry.get().strip();entry.delete(0,'end');button.configure(state='disabled')
        status.set('Checking bot and preparing secure owner pairing…')
        def worker():
            try:asyncio.run(pair(c,key,events))
            except ValueError as error:events.put(('error',str(error)))
            except Exception:events.put(('error','Could not connect to Telegram. Check your connection and try again.'))
        threading.Thread(target=worker,daemon=True).start()
    button=ttk.Button(frame,text='Connect and open my bot',command=connect);button.pack(anchor='w')
    def drain():
        try:
            while True:
                kind,value=events.get_nowait()
                if kind=='open':webbrowser.open(value)
                else:
                    status.set(value)
                    if kind=='error':button.configure(state='normal')
                    if kind=='done':button.configure(text='Close',state='normal',command=window.destroy)
        except queue.Empty:pass
        window.after(200,drain)
    drain();window.mainloop()


if __name__=='__main__':main()
