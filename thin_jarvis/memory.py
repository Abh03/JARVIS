from __future__ import annotations
import json,re,sqlite3,time
from pathlib import Path

SECRET = re.compile(r'(?i)(password|api[_ -]?key|access[_ -]?token|refresh[_ -]?token|bearer\s|-----BEGIN|sk-[a-z0-9]|credential|secret)')

class Memory:
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.row_factory=sqlite3.Row
        self.db.executescript('''CREATE TABLE IF NOT EXISTS facts(key TEXT PRIMARY KEY,value TEXT NOT NULL,kind TEXT NOT NULL,source TEXT NOT NULL,updated REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS sessions(channel TEXT PRIMARY KEY,provider TEXT,session TEXT);
        CREATE TABLE IF NOT EXISTS session_activity(scope TEXT PRIMARY KEY,last_activity REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS reset_sessions(session TEXT PRIMARY KEY,reset_at REAL NOT NULL);
        CREATE TABLE IF NOT EXISTS requests(id TEXT PRIMARY KEY,status TEXT NOT NULL,updated REAL NOT NULL);''')
        self.db.commit()
    def put(self,key,value,kind='preference',source='owner:local'):
        if kind not in {'preference','laptop','project','routine'}: raise ValueError('Invalid memory kind')
        if not source.startswith(('owner:','import:')): raise ValueError('Memory requires owner provenance')
        if not key.strip() or len(key)>100 or not value.strip() or len(value)>2000: raise ValueError('Invalid memory length')
        if SECRET.search(key+' '+value): raise ValueError('Credentials cannot be stored in memory')
        self.db.execute('INSERT INTO facts VALUES(?,?,?,?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value,kind=excluded.kind,source=excluded.source,updated=excluded.updated',(key,value,kind,source,time.time()));self.db.commit()
        return self.get(key)
    def get(self,key):
        row=self.db.execute('SELECT * FROM facts WHERE key=?',(key,)).fetchone()
        return dict(row) if row else None
    def list(self): return [dict(r) for r in self.db.execute('SELECT * FROM facts ORDER BY key')]
    def forget(self,key):
        self.db.execute('DELETE FROM facts WHERE key=?',(key,));self.db.commit()
        return self.get(key) is None
    def relevant(self,text,bound=2400):
        terms=set(re.findall(r'\w+',text.casefold()))-{'the','a','is','it','what','my','please','to','of','and'}
        ranked=[]
        for f in self.list():
            words=set(re.findall(r'\w+',(f['key']+' '+f['value']).casefold()))
            score=len(terms & words)
            if f['kind']=='preference': score+=1
            if score: ranked.append((score,f))
        selected=[]
        for _,f in sorted(ranked,key=lambda x:(-x[0],x[1]['key'])):
            candidate=selected+[f]
            if len(json.dumps(candidate,ensure_ascii=False))<=bound: selected=candidate
        return selected
    def session(self,channel,provider):
        r=self.db.execute('SELECT session FROM sessions WHERE channel=? AND provider=?',(channel,provider)).fetchone()
        return r[0] if r and not self.session_is_reset(r[0]) else None
    def session_is_reset(self,session):
        return self.db.execute('SELECT 1 FROM reset_sessions WHERE session=?',(session,)).fetchone() is not None
    def reset_session(self,session):
        scopes=[r[0] for r in self.db.execute('SELECT channel FROM sessions WHERE session=?',(session,))]
        with self.db:
            self.db.execute('INSERT OR IGNORE INTO reset_sessions VALUES(?,?)',(session,time.time()))
            self.db.execute('DELETE FROM sessions WHERE session=?',(session,))
            self.db.executemany('DELETE FROM session_activity WHERE scope=?',[(scope,) for scope in scopes])
        return scopes
    def save_session(self,channel,provider,session):
        if self.session_is_reset(session):raise ValueError('This conversation was reset; start a new session')
        self.db.execute('INSERT OR REPLACE INTO sessions VALUES(?,?,?)',(channel,provider,session));self.db.commit()
    def touch_session(self,scope,timeout=3600,busy=False,now=None):
        stamp=time.time() if now is None else now
        row=self.db.execute('SELECT last_activity FROM session_activity WHERE scope=?',(scope,)).fetchone()
        expired=bool(row and stamp-row[0]>=timeout and not busy)
        with self.db:
            if expired:self.db.execute('DELETE FROM sessions WHERE channel=?',(scope,))
            self.db.execute('INSERT OR REPLACE INTO session_activity VALUES(?,?)',(scope,stamp))
        return expired
    def claim(self,ident):
        try: self.db.execute('INSERT INTO requests VALUES(?,?,?)',(ident,'active',time.time()));self.db.commit();return True
        except sqlite3.IntegrityError: return False
    def finish(self,ident,status):
        self.db.execute('UPDATE requests SET status=?,updated=? WHERE id=?',(status,time.time(),ident));self.db.commit()
    def close(self): self.db.close()


def was_session_reset(path,session):
    path=Path(path)
    if not path.is_file():return False
    with sqlite3.connect(path.resolve().as_uri()+'?mode=ro',uri=True) as db:
        exists=db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='reset_sessions'").fetchone()
        return bool(exists and db.execute('SELECT 1 FROM reset_sessions WHERE session=?',(session,)).fetchone())
