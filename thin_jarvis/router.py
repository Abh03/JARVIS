from __future__ import annotations
import asyncio,json,re
from datetime import datetime
from zoneinfo import ZoneInfo
from .adapters.base import Event
from .windows import WindowsActions,ActionError,OutcomeUnknown
from .browser import MusicBrowser
from .gmail import Gmail
from .local_commands import match_local
from .desktop_controls import DesktopControls
from .local_timers import LocalTimers
from .wake_control import disable_wake
from .extended_controls import ExtendedControls

def readonly_email_request(text):
    """Avoid treating the nouns 'email' and 'message' as a request to send."""
    return bool(re.match(r'(?i)^(?:please\s+)?(?:review|read|find|search|summarize|list|show|check)\b',text.strip())
                and re.search(r'(?i)\b(?:gmail|emails?|messages?|mailbox|inbox|threads?)\b',text)
                and not re.search(r'(?i)\b(?:delete|remove|erase|format|wipe|purchase|buy|checkout|send|forward|reply|draft|compose|change|connect|disconnect|archive|mark|move|label)\b',text))

class Router:
    def __init__(self,c,memory,windows=None,browser=None,gmail=None):
        self.c=c;self.memory=memory;self.windows=windows or WindowsActions();self.browser=browser or MusicBrowser(c);self.gmail=gmail or Gmail(c)
        self.controls=DesktopControls(c);self.timers=LocalTimers(self.controls.timer_alert)
        self.extended=ExtendedControls(c)
    def normalize(self,text):
        text=' '.join(text.strip().casefold().split()).rstrip('?.!')
        for _ in range(5):
            new=self.c['aliases'].get(text,text)
            if new==text:return text
            text=new
        raise ActionError('Alias cycle or excessive alias depth')
    def route(self,text):
        # Match the original owner input before aliases/normalization. Aliases may
        # never turn an unrelated request into confirmation of an external write.
        if m:=re.fullmatch(r'(?i)(confirm|cancel) gmail ([a-f0-9]{32})',text.strip()):
            return ('gmail-commit' if m[1].lower()=='confirm' else 'gmail-cancel',m[2].lower())
        t=self.normalize(text)
        # Sensitive controls match the actual owner words, never an alias that
        # could turn a short phrase into a shutdown or close command.
        raw=' '.join(text.strip().casefold().split()).rstrip('?.!')
        local=match_local(raw,self.c)
        if local and local[0] in {'power','close-app','wake-disable','local-help'}:return local
        local=match_local(t,self.c)
        if local:
            if local[0] in {'power','close-app','wake-disable'}:return ('local-help',None)
            return local
        if t in {'what time is it','time','current time','tell me the time'}:return ('time',None)
        if t in {'date','today','what is the date','what day is it','what is today\'s date'}:return ('date',None)
        if t in {'mute','unmute'}:return ('mute',t=='mute')
        polite=re.sub(r'^please\s+|\s+please$','',t)
        generic=r'(?:(?:the|my|current) )?(?:music|media|video|song|playback)'
        if re.fullmatch(r'(?:play|resume|continue|unpause)(?: '+generic+r')?(?: playback)?',polite):return ('media','resume')
        if re.fullmatch(r'pause(?: '+generic+r')?(?: playback)?|stop '+generic,polite):return ('media','pause')
        if polite in {'toggle playback','toggle music','play pause','play/pause'}:return ('media','toggle')
        if polite in {'next','next track','next song','previous','previous track','previous song'}:return ('media',polite.split()[0])
        if t in {'stop','cancel'}:return ('stop',None)
        if t in {"summarize today's unread emails",'summarize today’s unread emails','summarize todays unread emails'}:return ('gmail',None)
        if t=='browser-login':return ('browser-login',None)
        # Handoffs are agent tools, never durable facts or media commands.
        if re.search(r'\bhandoffs?\b|\bcheckpoints?\b',t):return ('ai',None)
        if m:=re.fullmatch(r'(?:set )?volume(?: to)? (\d{1,3})%?',t):return ('volume',int(m[1]))
        if m:=re.fullmatch(r'open (?!playlist )(?:(?:app )?)(.+)',t):
            name=m[1]
            if name.startswith('project '):
                project=name[8:]
                if project in self.c['projects']:return ('project',project)
                return ('ai',None)
            if name in self.c['apps']:return ('app',name)
            if name in self.c['projects']:return ('vscode',name)
            return ('ai',None)
        if m:=re.fullmatch(r'(?:play|open) playlist (.+)',t):return ('playlist',m[1])
        if m:=re.fullmatch(r'(?:play|search youtube music for) (.+)',t):return ('music',m[1])
        if m:=re.fullmatch(r'choose music (\d+)',t):return ('choose',int(m[1]))
        if m:=re.fullmatch(r'run routine (.+)',t):return ('routine',m[1])
        if m:=re.fullmatch(r'remember ([\w .-]+) = (.+)',text.strip(),re.I):return ('remember',(m[1],m[2]))
        if m:=re.fullmatch(r'forget ([\w .-]+)',text.strip(),re.I):return ('forget',m[1])
        return ('ai',None)
    async def local(self,kind,arg,channel='local',depth=0):
        if kind=='window':return await asyncio.to_thread(self.extended.window,*arg)
        if kind=='keyboard':return await asyncio.to_thread(self.extended.keyboard,arg)
        if kind=='browser-key':return await asyncio.to_thread(self.extended.keyboard,arg,browser=True)
        if kind=='app-audio':return await asyncio.to_thread(self.extended.app_audio,*arg)
        if kind=='audio-output':return await asyncio.to_thread(self.extended.audio_output,*arg)
        if kind=='resources':return await asyncio.to_thread(self.extended.resources,arg)
        if kind=='file-search':return await asyncio.to_thread(self.extended.find_files,arg)
        if kind=='display':return await asyncio.to_thread(self.extended.display,arg)
        if kind=='folder':return await self.windows.open_project(self.c['folders'][arg])
        if kind=='wake-disable':
            await asyncio.to_thread(disable_wake,self.c)
            return 'Wake-word listening disabled. Use the activity dashboard or voice launcher to enable it again.'
        if kind=='listening-mode':return 'Continuous listening is controlled by the voice listener. Say keep listening or stop listening to me.'
        if kind=='desktop':return await asyncio.to_thread(self.controls.desktop,arg)
        if kind=='system':return await asyncio.to_thread(self.controls.system,arg)
        if kind=='brightness':return await asyncio.to_thread(self.controls.brightness,*arg)
        if kind=='brightness-step':return await asyncio.to_thread(self.controls.brightness,'step',arg)
        if kind=='volume-step':return await asyncio.to_thread(self.windows.volume,delta=arg)
        if kind=='vscode':return await self.controls.vscode(arg)
        if kind=='close-app':return await asyncio.to_thread(self.controls.close_app,arg)
        if kind=='power':return await self.controls.power(arg)
        if kind=='timer':return await self.timers.command(*arg)
        if kind=='local-help':return 'Use restart my laptop, shut down my laptop, or close or stop APP NAME with an exact configured application name. No action was taken.'
        if kind in {'gmail-commit','gmail-cancel'}:
            scope='personal' if channel in {'local','voice'} else channel
            operation=self.gmail.writes.commit if kind=='gmail-commit' else self.gmail.writes.cancel
            result=await asyncio.to_thread(operation,arg,scope)
            return json.dumps(result,ensure_ascii=False)
        if kind=='time':return datetime.now(ZoneInfo(self.c['service']['timezone'])).strftime('It is %I:%M:%S %p (%Z).')
        if kind=='date':return datetime.now(ZoneInfo(self.c['service']['timezone'])).strftime('Today is %A, %B %d, %Y.')
        if kind=='volume':return await asyncio.to_thread(self.windows.volume,value=arg)
        if kind=='mute':return await asyncio.to_thread(self.windows.volume,mute=arg)
        if kind=='media':return await self.windows.media(arg)
        if kind=='app':return await self.windows.open_app(self.c['apps'][arg])
        if kind=='project':
            if arg not in self.c['projects']:raise ActionError('Project is not configured')
            return await self.windows.open_project(self.c['projects'][arg])
        if kind=='unknown-open':raise ActionError('Application or project alias is not configured')
        if kind=='playlist':return await self.browser.playlist(arg)
        if kind=='music':return await self.browser.search(arg,channel)
        if kind=='choose':return await self.browser.choose(arg,channel)
        if kind=='browser-login':return await self.browser.login()
        if kind=='remember':self.memory.put(arg[0],arg[1],source='owner:'+channel);return 'Memory saved and verified.'
        if kind=='forget':self.memory.forget(arg);return 'Memory forgotten and verified.'
        if kind=='routine':
            if depth or arg not in self.c['routines']:raise ActionError('Routine is absent or nested')
            steps=self.c['routines'][arg]
            if not isinstance(steps,list) or len(steps)>10:raise ActionError('Routine must contain at most ten commands')
            parsed=[self.route(s) for s in steps]
            allowed={'time','date','volume','volume-step','mute','media','app','project','vscode','brightness','brightness-step','system','playlist','music'}
            if any(k not in allowed for k,a in parsed):raise ActionError('Routine contains a non-local or unsupported step')
            results=[]
            for k,a in parsed:
                try:results.append(await self.local(k,a,channel,depth+1))
                except Exception as error:
                    raise OutcomeUnknown(f'Routine stopped after {len(results)} verified step(s). The failing step may have executed; no steps were replayed.') from error
            return '\n'.join(results)
        raise ActionError('Unsupported local action')
    async def close(self):
        await self.timers.close();await self.controls.close();await self.browser.close()

