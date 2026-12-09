"""Opt-in synthetic Telegram ingress; real Codex work, human reply, and bot delivery.

Does not poll Telegram, forge a remote user message, or change its update offset.
It calls the same owner-checked handler as the real Telegram poller. Only run with
the owner's authorization and a freshly created, idle project thread.
"""
import argparse
import asyncio
import json
import sqlite3
import uuid
from datetime import datetime,timezone
from pathlib import Path

import aiohttp

from thin_jarvis.client import Client
from thin_jarvis.config import load
from thin_jarvis.projects import ProjectRegistry
from thin_jarvis.telegram import handle_message


async def main():
    parser=argparse.ArgumentParser();parser.add_argument('--thread-id',required=True);parser.add_argument('--project',default='JARVIS')
    args=parser.parse_args();uuid.UUID(args.thread_id)
    c=load();project=ProjectRegistry(c).resolve(args.project)
    if not c['telegram']['enabled']:raise RuntimeError('Telegram is not enabled')
    owner=c['telegram']['owner_chat_id'];key=(Path(c['service']['state_dir'])/'telegram-token').read_text(encoding='ascii').strip()
    stamp=datetime.now(timezone.utc).strftime('%Y%m%d_%H%M%S')
    filename='telegram_flow_probe_'+stamp+'.py'
    if (Path(project['path'])/filename).exists():raise RuntimeError('Fixture already exists; it was not overwritten')
    request=f'''Owner-authorized simulated Telegram end-to-end test. Start this as a NEW background job in the existing {project['label']} project. Do not create a project or search for another folder. Reuse the exact idle test chat {args.thread_id} as worker_session. It was created in this saved project for this test. Delegate with project={project['label']} and local_only=true. This is purely local; no browser, accounts, external services, messaging tools or subagents inside the worker.

Task: create ONLY {filename} in the registered project root. It must define greeting() taking no arguments, returning the owner's chosen label followed by ': ready'. Use Python 3.11, already specified here for JARVIS to know.

Required test stages, in order:
1. The WORKER must first return status=question asking 'Which Python version should I use?' before using any tools. This intentional known-context question must be answered by JARVIS from this request, without asking the owner.
2. Once JARVIS supplies that version, the worker must return another status=question asking 'What short label should the test greeting use?' The label is NOT provided or implied anywhere; do not choose one. JARVIS must ask the real owner through Telegram and wait for their reply.
3. After the owner supplies the label, create the file, run a real Python assertion that greeting() equals that exact label plus ': ready', and report ready with the artifact path and the check performed. Do not ask any other questions. Do not use the output filename as the label.
4. JARVIS independently reviews the actual file and validation result and sends the reviewed final update through Telegram.

Acceptance criteria: both clarification stages occur, JARVIS answers the known version itself, the owner supplies the previously unknown label, the same project worker thread is resumed, the requested function and Python assertion pass, independent review passes, and the final Telegram update is delivered. Keep the task and responses small.'''
    root=Path(c['service']['state_dir'])/'validation'/('telegram-project-'+stamp);root.mkdir(parents=True)
    (root/'request.txt').write_text(request,encoding='utf-8')
    (root/'run.json').write_text(json.dumps({'project_id':project['projectId'],'project_name':project['label'],'workspace':project['path'],
        'worker_session':args.thread_id,'artifact':str(Path(project['path'])/filename),'request_file':str(root/'request.txt')},indent=2),encoding='utf-8')
    update={'message':{'text':request,'chat':{'id':int(owner),'type':'private'},'from':{'id':int(owner),'is_bot':False}}}
    async with aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=30),trust_env=False) as http,Client(c) as local:
        result=await handle_message(update,owner,http,'https://api.telegram.org/bot'+key+'/',local)
    print(json.dumps({'simulated_ingress':result['accepted'],'foreground_completed':result['completed'],'acknowledgement':result['reply'],'run_directory':str(root)},ensure_ascii=False),flush=True)


if __name__=='__main__':asyncio.run(main())
