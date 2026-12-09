"""Finite local grammar for desktop shortcuts. Never evaluates arbitrary keys/code."""
import re
from .local_commands import number

def app_name(name,c):
    raw=name
    name=re.sub(r'^(?:the|my) ','',name)
    name=re.sub(r' (?:app|application)$','',name)
    name={'vscode':'vs code','visual studio code':'vs code','google chrome':'chrome',
          'microsoft edge':'edge','microsoft word':'word','microsoft excel':'excel',
          'file explorer':'explorer'}.get(name,name)
    return name if name in c['apps'] else raw


def match_extended(t,c):
    t=re.sub(r'^please\s+|\s+please$','',t)
    simple={
        'new tab':('browser-key','new-tab'), 'open a new tab':('browser-key','new-tab'),
        'open new tab':('browser-key','new-tab'),
        'close tab':('browser-key','close-tab'), 'close this tab':('browser-key','close-tab'),
        'reopen closed tab':('browser-key','reopen-tab'), 'reopen the last closed tab':('browser-key','reopen-tab'),
        'refresh':('browser-key','refresh'), 'refresh this page':('browser-key','refresh'),
        'go back':('browser-key','back'), 'go forward':('browser-key','forward'),
        'next tab':('browser-key','next-tab'), 'previous tab':('browser-key','previous-tab'),
        'save this file':('keyboard','save'), 'save file':('keyboard','save'),
        'undo':('keyboard','undo'), 'redo':('keyboard','redo'),
        'copy':('keyboard','copy'), 'paste':('keyboard','paste'), 'select all':('keyboard','select-all'),
        'turn off the display':('display','off'), 'turn off my display':('display','off'),
        'turn off the screen':('display','off'),
        'put my laptop to sleep':('power','sleep'), 'put the laptop to sleep':('power','sleep'),
        'put the device to sleep':('power','sleep'), 'put my computer to sleep':('power','sleep'),
        'cancel device sleep':('power','cancel'),
        'what is using my ram':('resources','memory'), 'which app is using the most ram':('resources','memory'),
        'which app is using the most memory':('resources','memory'),
        'what is using my cpu':('resources','cpu'), 'which app is using the most cpu':('resources','cpu'),
        'list audio outputs':('audio-output',('list',None)), 'audio output devices':('audio-output',('list',None)),
        'current audio output':('audio-output',('current',None)),
    }
    if t in simple:return simple[t]
    if m:=re.fullmatch(r"(?:what is|what's|what’s) using (?:my|the) (ram|memory|cpu)",t):return ('resources','cpu' if m[1]=='cpu' else 'memory')
    if m:=re.fullmatch(r'(?:switch to|focus|bring forward) (?:the )?(.+)',t):
        name=app_name(m[1],c)
        if name in c['apps']:return ('window',('focus',name))
        return ('audio-output',('switch',name))
    if m:=re.fullmatch(r'(?:set|switch) (?:the )?audio output to (.+)',t):return ('audio-output',('switch',m[1]))
    if m:=re.fullmatch(r'(minimize|maximize|restore) (?:(?:the|this|current) window|(.+))',t):return ('window',(m[1],app_name(m[2],c) if m[2] else None))
    if m:=re.fullmatch(r'snap (?:(?:the|this|current) window|(.+?)) (?:to the |to |)(left|right)',t):
        return ('window',('snap-'+m[2],app_name(m[1],c) if m[1] else None))
    if m:=re.fullmatch(r'(mute|unmute) (.+)',t):
        if m[2] in {'my microphone','the microphone','microphone','mic','my mic'}:return None
        return ('app-audio',(app_name(m[2],c),m[1],None))
    if m:=re.fullmatch(r'set (.+?) volume to (.+?)(?: percent|%)?',t):
        return ('app-audio',(app_name(m[1],c),'volume',number(m[2])))
    if m:=re.fullmatch(r'press (.+)',t):return ('keyboard',m[1])
    if m:=re.fullmatch(r'open (?:the |my )?(.+?)(?: folder)?',t):
        if m[1] in c.get('folders',{}):return ('folder',m[1])
    if m:=re.fullmatch(r'(?:find|search for) (?:a |the )?file (?:named |called )?(.+)',t):return ('file-search',m[1])
    if m:=re.fullmatch(r'find my (.+)',t):return ('file-search',m[1])
    return None
