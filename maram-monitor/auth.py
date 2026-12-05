"""Single-admin PIN plus replay-protected TOTP, with persistent rate limits."""
import base64
from contextlib import closing
import hashlib
import hmac
import re
import secrets
import sqlite3
import struct

SESSION_TTL = 3600
LOCK_SECONDS = 900
MAX_FAILURES = 5

def totp(secret, counter):
    value = hmac.digest(secret, struct.pack('>Q', counter), 'sha1')
    pos = value[-1] & 15
    return f'{(int.from_bytes(value[pos:pos+4], "big") & 0x7fffffff) % 1000000:06d}'

class Auth:
    def __init__(self, path, pin, base32_secret, now):
        if not re.fullmatch(r'[0-9]{6}', pin):
            raise ValueError('ISP_STAGE_PIN must contain exactly six ASCII digits')
        if not re.fullmatch(r'[A-Z2-7]{32,104}', base32_secret):
            raise ValueError('Set a dedicated uppercase Base32 secret')
        try:
            secret = base64.b32decode(base32_secret+'='*(-len(base32_secret)%8))
        except ValueError:
            raise ValueError('Invalid authenticator setup key') from None
        if not 20 <= len(secret) <= 64 or base64.b32encode(secret).decode().rstrip('=')!=base32_secret:
            raise ValueError('Invalid authenticator setup key')
        self.path,self.secret,self.pin,self.now=path,secret,pin,now
        self.session_key=hmac.digest(secret,b'isp-stage-session-v2:'+pin.encode(),'sha256')
        with closing(self.db()) as c, c:
            c.execute('''CREATE TABLE IF NOT EXISTS auth_state (
                id INTEGER PRIMARY KEY CHECK(id=1), failures INTEGER NOT NULL,
                window_start INTEGER NOT NULL, locked_until INTEGER NOT NULL,
                last_totp INTEGER NOT NULL)''')
            c.execute('INSERT OR IGNORE INTO auth_state VALUES (1,0,0,0,-1)')
            c.execute('''CREATE TABLE IF NOT EXISTS auth_sessions (
                token_hash BLOB PRIMARY KEY, expires INTEGER NOT NULL)''')
    def db(self):
        return sqlite3.connect(self.path,timeout=2)
    def login(self,pin,code):
        t=int(self.now())
        with closing(self.db()) as c, c:
            c.execute('BEGIN IMMEDIATE')
            failures,started,locked,last=c.execute(
                'SELECT failures,window_start,locked_until,last_totp FROM auth_state WHERE id=1').fetchone()
            if t<locked:
                return 429,None,locked-t
            if not started or t-started>=LOCK_SECONDS:
                started,failures=t,0
            counter=t//30
            matches=[i for i in (counter-1,counter,counter+1)
                     if i>=0 and hmac.compare_digest(totp(self.secret,i),code)]
            if not (hmac.compare_digest(self.pin,pin) and matches and max(matches)>last):
                failures+=1
                locked=(t+LOCK_SECONDS) if failures>=MAX_FAILURES else 0
                c.execute('UPDATE auth_state SET failures=?,window_start=?,locked_until=? WHERE id=1',
                          (failures,started,locked))
                return (429,None,LOCK_SECONDS) if locked else (401,None,None)
            c.execute('UPDATE auth_state SET failures=0,window_start=0,locked_until=0,last_totp=? WHERE id=1',
                      (max(matches),))
            c.execute('DELETE FROM auth_sessions WHERE expires<=?',(t,))
            token=secrets.token_urlsafe(32)
            c.execute('INSERT INTO auth_sessions VALUES (?,?)',(self.token_hash(token),t+SESSION_TTL))
            return 303,token,None
    def token_hash(self,token):
        return hmac.digest(self.session_key,token.encode(),'sha256')
    def session(self,token):
        if not re.fullmatch(r'[A-Za-z0-9_-]{43}',token):
            return False
        with closing(self.db()) as c:
            return c.execute('SELECT 1 FROM auth_sessions WHERE token_hash=? AND expires>?',
                             (self.token_hash(token),int(self.now()))).fetchone() is not None
    def logout(self,token):
        if re.fullmatch(r'[A-Za-z0-9_-]{43}',token):
            with closing(self.db()) as c,c:
                c.execute('DELETE FROM auth_sessions WHERE token_hash=?',(self.token_hash(token),))
