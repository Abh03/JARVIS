"""Local account registry. OAuth tokens are encrypted for the current Windows user."""
from __future__ import annotations

import ctypes
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from .windows import ActionError


def protect(data: bytes, decrypt=False) -> bytes:
    if os.name != 'nt':
        raise ActionError('Gmail credential storage requires Windows DPAPI on this installation.')
    from ctypes import wintypes

    class Blob(ctypes.Structure):
        _fields_ = [('size', wintypes.DWORD), ('data', ctypes.POINTER(ctypes.c_ubyte))]

    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    crypt = ctypes.WinDLL('crypt32', use_last_error=True)
    kernel = ctypes.WinDLL('kernel32', use_last_error=True)
    kernel.LocalFree.argtypes = [ctypes.c_void_p]
    kernel.LocalFree.restype = ctypes.c_void_p
    if decrypt:
        operation = crypt.CryptUnprotectData
        operation.argtypes = [ctypes.POINTER(Blob), ctypes.c_void_p, ctypes.c_void_p,
                              ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        args = (ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target))
    else:
        operation = crypt.CryptProtectData
        operation.argtypes = [ctypes.POINTER(Blob), wintypes.LPCWSTR, ctypes.c_void_p,
                              ctypes.c_void_p, ctypes.c_void_p, wintypes.DWORD, ctypes.POINTER(Blob)]
        args = (ctypes.byref(source), 'JARVIS Gmail', None, None, None, 1, ctypes.byref(target))
    operation.restype = wintypes.BOOL
    if not operation(*args):
        raise ActionError('Gmail credential protection failed. Reconnect under the original Windows user.')
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        kernel.LocalFree(ctypes.cast(target.data, ctypes.c_void_p))


class AccountStore:
    def __init__(self, state):
        self.path = Path(state) / 'gmail-accounts.sqlite3'

    @contextmanager
    def db(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        try:
            connection.execute('''CREATE TABLE IF NOT EXISTS accounts(
                id TEXT PRIMARY KEY, alias TEXT UNIQUE NOT NULL, email TEXT UNIQUE NOT NULL,
                token BLOB NOT NULL, status TEXT NOT NULL)''')
            if 'scopes' not in {r[1] for r in connection.execute('PRAGMA table_info(accounts)')}:
                connection.execute("ALTER TABLE accounts ADD COLUMN scopes TEXT NOT NULL DEFAULT '[]'")
            with connection:
                yield connection
        finally:
            connection.close()

    def accounts(self):
        if not self.path.exists():
            return []
        with self.db() as db:
            rows=[dict(row) for row in db.execute('SELECT id,alias,email,status,scopes FROM accounts ORDER BY alias')]
            for row in rows:row['scopes']=json.loads(row['scopes'])
            return rows

    def resolve(self, selector=''):
        accounts = self.accounts()
        matches = [a for a in accounts if selector.casefold() in
                   {a['id'], a['alias'], a['email'].casefold()}] if selector else accounts
        if len(matches) != 1:
            raise ActionError('Choose one connected Gmail account by alias or email; use gmail-accounts to list them.')
        return matches[0]

    def save(self, alias, email, credential_json):
        import uuid
        if not re.fullmatch(r'[a-z][a-z0-9_-]{0,31}', alias) or alias == 'all':
            raise ActionError('Account alias must be 1–32 lowercase letters, digits, underscores or hyphens; all is reserved.')
        email = email.casefold()
        encrypted = protect(credential_json.encode('utf-8'))
        with self.db() as db:
            old = db.execute('SELECT id,email FROM accounts WHERE alias=?', (alias,)).fetchone()
            if old and old['email'] != email:
                raise ActionError('That alias belongs to another mailbox. Use a different alias or disconnect it first.')
            same = db.execute('SELECT id,alias FROM accounts WHERE email=?', (email,)).fetchone()
            if same and same['alias'] != alias:
                raise ActionError('That mailbox is already connected under a different alias.')
            ident = old['id'] if old else uuid.uuid4().hex
            db.execute('INSERT OR REPLACE INTO accounts(id,alias,email,token,status,scopes) VALUES(?,?,?,?,?,?)',
                       (ident, alias, email, encrypted, 'connected; not probed',json.dumps(json.loads(credential_json).get('scopes',[]))))
        return self.resolve(ident)

    def credentials(self, ident):
        with self.db() as db:
            row = db.execute('SELECT token FROM accounts WHERE id=?', (ident,)).fetchone()
        if row is None:
            raise ActionError('Gmail account was disconnected.')
        return json.loads(protect(bytes(row['token']), decrypt=True).decode('utf-8'))

    def update(self, ident, credential_json):
        encrypted = protect(credential_json.encode('utf-8'))
        with self.db() as db:
            if db.execute('UPDATE accounts SET token=?,status=?,scopes=? WHERE id=?',
                          (encrypted, 'connected; not probed',json.dumps(json.loads(credential_json).get('scopes',[])), ident)).rowcount != 1:
                raise ActionError('Gmail account was disconnected.')

    def status(self, ident, status):
        with self.db() as db:
            db.execute('UPDATE accounts SET status=? WHERE id=?', (status, ident))

    def disconnect(self, selector):
        account = self.resolve(selector)
        with self.db() as db:
            db.execute('PRAGMA secure_delete=ON')
            db.execute('DELETE FROM accounts WHERE id=?', (account['id'],))
        return {'disconnected': account['alias'], 'provider_revoked': False}
