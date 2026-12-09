"""Recorded wake greetings selected by local time and recent conversation activity."""
from __future__ import annotations
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import json, random, sqlite3, time
from .status_io import read_json,write_json


class Greetings:
    def __init__(self,config):
        self.root=Path(config['service']['state_dir']);self.recordings=Path(config['voice']['recordings_dir'])/'Wake greetings'
        self.zone=ZoneInfo(config['service']['timezone']);self.path=self.root/'greeting-state.json'

    def last_activity(self):
        stamp=0
        try:stamp=float(read_json(self.path).get('last_activity',0))
        except (OSError,ValueError,TypeError):pass
        database=self.root/'memory.sqlite3'
        if database.exists():
            try:
                with sqlite3.connect(database.as_uri()+'?mode=ro',uri=True,timeout=.1) as db:
                    row=db.execute("SELECT last_activity FROM session_activity WHERE scope='personal'").fetchone()
                    if row:stamp=max(stamp,row[0])
            except sqlite3.Error:pass
        return stamp

    def touch(self,now=None):
        stamp=time.time() if now is None else now
        try:previous=read_json(self.path)
        except (OSError,ValueError):previous={}
        previous['last_activity']=stamp;write_json(self.path,previous)

    def select(self,now=None):
        stamp=time.time() if now is None else now
        default=self.recordings/'General'/'yes-sir.mp3'
        if stamp-self.last_activity()<=3600:return default
        hour=datetime.fromtimestamp(stamp,self.zone).hour
        period='Morning' if hour<12 else 'Afternoon' if hour<17 else 'Evening'
        options=sorted((self.recordings/period).glob('*.mp3'))
        try:last=read_json(self.path).get('last_clip')
        except (OSError,ValueError):last=None
        choices=[p for p in options if p.name!=last] or options
        selected=random.choice(choices) if choices else default
        write_json(self.path,{'last_activity':self.last_activity(),'last_clip':selected.name})
        return selected
