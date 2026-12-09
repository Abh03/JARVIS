"""Exact, owner-controlled references to existing saved projects. Never creates one."""
from __future__ import annotations

import json
import re
from pathlib import Path


def name_key(value):
    return ''.join(re.findall(r'[a-z0-9]+',value.casefold()))


class ProjectError(ValueError):
    """Stop this routing turn and ask the owner; never search/create a fallback."""


PROJECT_POLICY='''
EXISTING PROJECTS: The runtime project registry is authoritative for saved project
names, aliases, IDs and folders. Use jarvis_project list/resolve, not web search,
filesystem hunting or Sites/Spaces discovery, to resolve an existing project.
PostureOS and Posture OS are the same alias. For named-project work, pass project
to jarvis_task delegate. Unknown, ambiguous, missing or unavailable projects need
one clarification; never guess, fall back to JARVIS, or repeat searches. A saved
project folder wins over an older open-folder alias; never substitute a similarly
named repository. A new CHAT in an existing project is not a new PROJECT.
Never create, register, clone, rename or replace a project unless the CURRENT owner
request explicitly asks for that project operation. A missing project or folder
is not authorization to create it. Registry tools are read-only; request explicit
owner intent before any project-creation tools or shell workarounds. The worker
and review cwd must be the selected project's exact verified existing folder.
If the owner supplies an existing Codex thread ID for the job, pass worker_session
only when that exact ID is in their current request; the runtime checks its cwd.
'''

PROJECT_TOOL={'type':'function','name':'jarvis_project','deferLoading':False,
    'description':'List or resolve authoritative existing saved project names and IDs. Read-only; never creates projects or folders. Exact normalized aliases only; unknown/ambiguous names require owner clarification, not further searching.',
    'inputSchema':{'type':'object','additionalProperties':False,
        'properties':{'action':{'type':'string','enum':['list','resolve']},'name':{'type':'string','maxLength':120}},'required':['action']}}


class ProjectRegistry:
    def __init__(self,config):
        self.path=Path(config['service']['state_dir'])/'project-registry.json'
        self.entries=[]
        if self.path.is_file():
            data=json.loads(self.path.read_text(encoding='utf-8'))
            if data.get('schemaVersion')!=1 or not isinstance(data.get('projects'),list):raise ValueError('Invalid project registry; no routing was attempted')
            for item in data['projects']:
                if not all(isinstance(item.get(k),str) and item[k] for k in ('projectId','label','path','hostId')):raise ValueError('Invalid project registry entry')
                if not Path(item['path']).is_absolute():raise ValueError('Registered project paths must be absolute')
                if item.get('projectKind')!='local':raise ValueError('This runtime currently supports registered local projects only')
                if not isinstance(item.get('aliases',[]),list) or any(not isinstance(a,str) for a in item.get('aliases',[])):raise ValueError('Invalid project aliases')
                self.entries.append(dict(item))

    def listing(self):
        return [{'id':p['projectId'],'name':p['label'],'path':p['path'],'aliases':p.get('aliases',[]),'host':p['hostId']} for p in self.entries]

    def resolve(self,name):
        if not isinstance(name,str) or not name.strip() or len(name)>120:raise ProjectError('An exact existing project name or ID is required')
        key=name_key(name)
        matches=[p for p in self.entries if name==p['projectId'] or any(name_key(alias)==key for alias in [p['label'],*p.get('aliases',[])])]
        if not matches:raise ProjectError('No registered project matches '+name+'. Please provide the exact existing name. No further searches or project creation were attempted.')
        if len(matches)!=1:raise ProjectError('Ambiguous registered project name. Please choose an exact project ID.')
        item=matches[0]
        if item['hostId']!='local':raise ProjectError('This saved project belongs to another host; no local folder was substituted')
        path=Path(item['path']).resolve()
        if not path.is_dir():raise ProjectError('The registered project folder is unavailable. It was not created or replaced.')
        return {**item,'path':str(path)}

    def execute(self,args):
        if not isinstance(args,dict) or set(args)-{'action','name'}:raise ValueError('Invalid project tool arguments')
        if args.get('action')=='list':return {'projects':self.listing(),'creation_allowed':False}
        if args.get('action')=='resolve':return {'project':self.resolve(args.get('name')),'creation_allowed':False}
        raise ValueError('Project registry is read-only; project creation requires an explicit owner request')

    def resolve_for_request(self,name,request):
        selected=self.resolve(name);mentioned=set()
        for project in self.entries:
            aliases='(?:'+'|'.join(re.escape(a).replace(r'\ ',r'\s+') for a in [project['label'],*project.get('aliases',[])])+')'
            explicit=re.search(r'(?i)\b(?:in|inside|within|under|for)\s+(?:the\s+)?(?:existing\s+)?(?:project\s+)?'+aliases+r'\b|\b'+aliases+r'\s+project\b|\bproject\s+'+aliases+r'\b',request)
            ordinary=project['label'].casefold()!='jarvis' and re.search(r'(?i)\b'+aliases+r'\b',request)
            if explicit or ordinary or project['projectId'] in request:mentioned.add(project['projectId'])
        if len(mentioned)>1:raise ProjectError('Multiple existing projects were named. Which one should own this task chat?')
        if mentioned and selected['projectId'] not in mentioned:raise ProjectError('The selected project does not match the owner request. Please confirm the intended registered project; no work was started.')
        return selected

    def folder_aliases(self,configured):
        result=dict(configured)
        for project in self.entries:
            for alias in [project['label'],*project.get('aliases',[])]:result[alias.strip().casefold()]=project['path']
            # Replace previous spellings, e.g. "posture os", with the saved root.
            for alias in list(result):
                if name_key(alias) in {name_key(a) for a in [project['label'],*project.get('aliases',[])]}:result[alias]=project['path']
        return result
