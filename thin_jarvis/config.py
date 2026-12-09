from __future__ import annotations
import os
from pathlib import Path
import tomllib
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]

def load(path=None):
    source = Path(path or os.environ.get('THIN_JARVIS_CONFIG', ROOT / 'config.toml')).resolve()
    with source.open('rb') as f:
        c = tomllib.load(f)
    if c['service']['host'] != '127.0.0.1':
        raise ValueError('service.host must be 127.0.0.1')
    if type(c['service']['port']) is not int or not 1024 <= c['service']['port'] <= 65535:
        raise ValueError('Invalid service port')
    if c['ai']['adapter'] not in {'fake', 'codex'}:
        raise ValueError('Unsupported adapter; no fallback is configured')
    if c['ai']['effort'] not in {'minimal','low','medium','high','xhigh','none'}:
        raise ValueError('Invalid effort')
    for key,default,allowed in [('sandbox','workspace-write',{'read-only','workspace-write','danger-full-access'}),('approval_policy','untrusted',{'untrusted','on-request','never'}),('web_search','live',{'disabled','cached','live'})]:
        c['ai'].setdefault(key,default)
        if c['ai'][key] not in allowed:raise ValueError(f'Invalid ai.{key}')
    c['ai'].setdefault('browser_mcp_enabled',False)
    if type(c['ai']['browser_mcp_enabled']) is not bool:raise ValueError('ai.browser_mcp_enabled must be boolean')
    c['ai'].setdefault('browser_executable',r'C:\Program Files\BraveSoftware\Brave-Browser\Application\brave.exe')
    if not isinstance(c['ai']['browser_executable'],str) or not Path(c['ai']['browser_executable']).is_absolute():raise ValueError('ai.browser_executable must be an absolute path')
    ZoneInfo(c['service']['timezone'])
    c.setdefault('sessions',{}).setdefault('idle_seconds',3600)
    coordination=c.setdefault('coordination',{})
    for key,default in [('enabled',True),('voice_notifications',True)]:
        coordination.setdefault(key,default)
        if type(coordination[key]) is not bool:raise ValueError(f'coordination.{key} must be boolean')
    for key,default,low,high in [('max_corrections',2,0,5),('max_worker_turns',10,1,30),('max_auto_answers',3,0,10),('max_job_seconds',1800,60,7200),('max_total_tokens',200000,1000,500000),('max_review_tokens',30000,1000,100000)]:
        coordination.setdefault(key,default)
        if type(coordination[key]) is not int or not low<=coordination[key]<=high:raise ValueError(f'Invalid coordination.{key}')
    if type(c['sessions']['idle_seconds']) is not int or not 60<=c['sessions']['idle_seconds']<=86400:
        raise ValueError('sessions.idle_seconds must be 60 to 86400')
    for section,key in [('service','state_dir'),('ai','workspace'),('browser','profile_dir'),('gmail','client_file'),('gmail','token_file'),('voice','recordings_dir'),('voice','whisper_model'),('voice','wake_model')]:
        if not Path(c[section][key]).is_absolute():
            raise ValueError(f'{section}.{key} must be absolute')
    for key in ('overlay_enabled','overlay_idle_visible'):
        if key in c['voice'] and type(c['voice'][key]) is not bool:raise ValueError(f'voice.{key} must be boolean')
    if 'tts' in c:
        import re
        t=c['tts']
        if t.get('primary')!='elevenlabs' or t.get('fallback')!='gemini':raise ValueError('TTS requires ElevenLabs with Gemini fallback')
        for key in ('elevenlabs_voice','elevenlabs_model','gemini_model','gemini_voice'):
            if not re.fullmatch(r'[A-Za-z0-9_.-]{1,100}',t.get(key,'')):raise ValueError(f'Invalid tts.{key}')
    if not 0.2 <= c['voice']['silence_seconds'] <= 3:
        raise ValueError('voice.silence_seconds must be between 0.2 and 3')
    if not 128 <= c['memory']['max_chars'] <= 12000:
        raise ValueError('Invalid memory bound')
    if not 5 <= c['ai']['timeout_seconds'] <= 600:
        raise ValueError('Invalid adapter timeout')
    if not 1 <= c['gmail']['max_messages'] <= 100:
        raise ValueError('Invalid Gmail message limit')
    c['gmail'].setdefault('access','read-write')
    if c['gmail']['access'] not in {'read-only','read-write'}:
        raise ValueError('gmail.access must be read-only or read-write')
    for name,path in {**c['apps'],**c['projects']}.items():
        if not Path(path).is_absolute(): raise ValueError(f'{name} requires an absolute path')
    from .projects import ProjectRegistry
    c['projects']=ProjectRegistry(c).folder_aliases(c['projects'])
    for name in (*c['apps'], *c['projects']):
        if name != name.strip().casefold():raise ValueError('App and project names must be lowercase and trimmed')
    controls=c.setdefault('controls',{})
    c.setdefault('folders',{})
    for name,path in c['folders'].items():
        if name!=name.strip().casefold() or not isinstance(path,str) or not Path(path).is_absolute():raise ValueError('Folder aliases require lowercase names and absolute paths')
    c.setdefault('audio_outputs',{})
    if any(not isinstance(name,str) or not isinstance(value,str) or not name or not value for name,value in c['audio_outputs'].items()):raise ValueError('Audio output aliases must map names to device names or IDs')
    search=c.setdefault('file_search',{})
    search.setdefault('roots',list(c['folders'].values())+list(c['projects'].values()))
    if not isinstance(search['roots'],list) or any(not isinstance(path,str) or not Path(path).is_absolute() for path in search['roots']):raise ValueError('File search roots must be absolute paths')
    for key in ('vscode_executable','screenshots_dir'):
        if key in controls and not Path(controls[key]).is_absolute():
            raise ValueError(f'controls.{key} must be an absolute path')
    for url in c['playlists'].values():
        from urllib.parse import urlparse
        u=urlparse(url)
        if u.scheme!='https' or u.netloc!='music.youtube.com' or u.path!='/playlist':
            raise ValueError('Playlists must use https://music.youtube.com/playlist')
    state=Path(c['service']['state_dir']).resolve()
    for section,key in [('browser','profile_dir'),('gmail','client_file'),('gmail','token_file')]:
        path=Path(c[section][key]).resolve()
        if not path.is_relative_to(state) or path==state:
            raise ValueError(f'{section}.{key} must be inside the private state directory')
    if state==state.parent or state==Path.home().resolve():
        raise ValueError('State directory must be a dedicated directory')
    if not isinstance(c['routines'],dict) or any(not isinstance(v,list) or any(not isinstance(step,str) for step in v) for v in c['routines'].values()):
        raise ValueError('Routines must be arrays of command strings')
    if any(not isinstance(k,str) or not isinstance(v,str) for k,v in c['aliases'].items()):
        raise ValueError('Aliases must map strings to command strings')
    c['_path'] = str(source)
    return c
