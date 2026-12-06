"""Independent ISP telemetry trial. Does not provide any router action routes."""
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import hmac
import html
from http.cookies import SimpleCookie, CookieError
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
import re
import sqlite3
import time
from urllib.parse import parse_qs, urlsplit
from auth import Auth, SESSION_TTL
from dashboard import CSS, render_dashboard
from subscribers import Snapshot, render_subscribers, router_snapshot, LIMIT as SNAPSHOT_LIMIT

DEVICES = ('demo-rb951', 'demo-rb1100')
METRICS = {'cpu_percent', 'ram_percent', 'uptime_seconds'}
FIELDS = METRICS | {'device'}
RB951_GAP = 30
MAX_BODY = 512
STALE_AFTER = 180

def digest(value):
    return hashlib.sha256(value.encode()).digest()

def db(path):
    return sqlite3.connect(path, timeout=2)

def make_server(address, path, pin, secret, key, origin, now=time.time, rb951_key=None, allow_import=False, roster_key=None):
    u=urlsplit(origin)
    if u.scheme!='https' or not u.hostname or u.username or u.password or u.path or u.query or u.fragment or origin!=f'https://{u.netloc}':
        raise ValueError('Set the exact HTTPS ISP_STAGE_ORIGIN, without a trailing slash')
    if not re.fullmatch(r'[A-Za-z0-9_-]{32,128}', key) or hmac.compare_digest(secret,key):
        raise ValueError('Set a separate random URL-safe ingestion token')
    if rb951_key is not None and (not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',rb951_key)
            or hmac.compare_digest(rb951_key,key) or hmac.compare_digest(rb951_key,secret)):
        raise ValueError('Set a dedicated RB951 telemetry token, different from both staging secrets')
    pilot = digest('Bearer '+rb951_key) if rb951_key is not None else None
    auth=Auth(path,pin,secret,now)
    with closing(db(path)) as c, c:
        c.execute('''CREATE TABLE IF NOT EXISTS latest_demo (
            device TEXT PRIMARY KEY, cpu REAL, ram REAL, uptime INTEGER, received REAL)''')
        c.execute('''CREATE TABLE IF NOT EXISTS latest_rb951 (
            id INTEGER PRIMARY KEY CHECK(id=1), cpu REAL, ram REAL, uptime INTEGER, received REAL)''')
    if roster_key is not None and (not re.fullmatch(r'[A-Za-z0-9_-]{32,128}',roster_key)
       or any(hmac.compare_digest(roster_key,k) for k in (key,secret,rb951_key or ''))):
        raise ValueError('Set a distinct RB1100 roster token')
    roster_bearer=digest('Bearer '+roster_key) if roster_key else None
    allow_import=allow_import and roster_bearer is None
    snapshots=Snapshot(path+'.rb1100' if roster_bearer is not None else path)
    bearer = digest('Bearer '+key)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass  # Do not log credentials, telemetry or arbitrary client-supplied paths.

        def send_content(self, status, data, content='application/json', headers=()):
            if content == 'application/json':
                data = json.dumps(data, ensure_ascii=False, allow_nan=False)
            payload = data.encode()
            self.send_response(status)
            self.send_header('Content-Type', content+'; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'same-origin')
            self.send_header('Content-Security-Policy', "default-src 'none'; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; form-action 'self'; base-uri 'none'")
            for k,v in headers:
                self.send_header(k,v)
            self.end_headers()
            self.wfile.write(payload)

        def authorized(self, expected):
            values = self.headers.get_all('Authorization', [])
            return len(values) == 1 and len(values[0]) <= 512 and hmac.compare_digest(digest(values[0]), expected)

        def cookie(self):
            values=self.headers.get_all('Cookie',[])
            if len(values)!=1 or len(values[0])>4096:
                return ''
            try:
                jar=SimpleCookie()
                jar.load(values[0])
                return jar['__Host-isp-stage'].value if '__Host-isp-stage' in jar else ''
            except CookieError:
                return ''

        def show_login(self, status=200, note='', headers=()):
            page='''<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>دخول ISP Control</title>
<style>body{font:1.1rem system-ui;background:#111b2b;color:#e4f1ff;max-width:32rem;margin:2rem auto;padding:1rem}label,input,button{display:block;margin:.7rem 0}input,button{font:inherit;padding:.5rem}</style>
<h1>دخول ISP Control</h1><p>نسخة المراقبة التجريبية</p>'''+ (
                ('<p role="alert">'+html.escape(note)+'</p>' if note else '')+'''
<form method="post" action="/login" autocomplete="off">
<label>الرمز الثابت <input name="pin" required type="password" inputmode="numeric" pattern="[0-9]{6}" maxlength="6"></label>
<label>رمز تطبيق المصادقة <input name="otp" required type="text" inputmode="numeric" autocomplete="one-time-code" pattern="[0-9]{6}" maxlength="6"></label>
<button>دخول</button></form></html>''')
            self.send_content(status,page,content='text/html',headers=headers)

        def do_GET(self):
            if self.path == '/healthz':
                try:
                    with closing(db(path)) as c:
                        c.execute('SELECT 1 FROM latest_demo LIMIT 1').fetchall()
                except sqlite3.Error:
                    self.send_content(503, {'status':'unavailable'})
                    return
                self.send_content(200, {'status':'ok', 'mode':'demo-read-only'})
                return
            if self.path=='/assets/legacy.css':
                self.send_content(200,CSS,content='text/css')
                return
            if self.path=='/login':
                self.show_login()
                return
            if self.path not in ('/', '/devices','/subscribers','/api/telemetry'):
                self.send_content(404, {'error':'not_found'})
                return
            try:
                if not auth.session(self.cookie()):
                    if self.path in ('/','/devices','/subscribers'):
                        self.send_content(303,{'status':'login_required'},headers=(('Location','/login'),))
                    else:
                        self.send_content(401,{'error':'authentication_required'})
                    return
                if self.path=='/subscribers':
                    page=render_subscribers(snapshots.page(),allow_import,roster_bearer is not None)
                    self.send_content(200,render_dashboard([], 'active',page),content='text/html')
                    return
                with closing(db(path)) as c:
                    observed = {r[0]:r[1:] for r in c.execute('SELECT device,cpu,ram,uptime,received FROM latest_demo')}
                    if pilot is not None:
                        observed['RB951'] = c.execute('SELECT cpu,ram,uptime,received FROM latest_rb951 WHERE id=1').fetchone()
            except sqlite3.Error:
                self.send_content(503, {'error':'store_unavailable'})
                return
            rows = []
            for device in DEVICES + (('RB951',) if pilot is not None else ()):
                sample = observed.get(device)
                fresh = sample and 0 <= now()-sample[3] <= STALE_AFTER
                rows.append({'device':device, 'source':'rb951-pilot' if device=='RB951' else 'synthetic',
                             'state':'recent' if fresh else ('stale' if sample else 'waiting'),
                             'observed_at':datetime.fromtimestamp(sample[3], timezone.utc).isoformat() if sample else None,
                             'cpu_percent':sample[0] if fresh else None,
                             'ram_percent':sample[1] if fresh else None,
                             'uptime_seconds':sample[2] if fresh else None})
            if self.path == '/api/telemetry':
                self.send_content(200, {'mode':'pilot-read-only' if pilot is not None else 'synthetic-only', 'devices':rows})
                return
            self.send_content(200,render_dashboard(rows,'devices' if self.path=='/devices' else 'dashboard'),content='text/html')

        def do_POST(self):
            if self.path=='/api/pilot/rb1100/subscribers':
                if not roster_bearer:
                    self.send_content(404,{'error':'not_enabled'})
                    return
                if not self.authorized(roster_bearer):
                    self.send_content(401,{'error':'authentication_required'})
                    return
                lengths=self.headers.get_all('Content-Length',[])
                size=lengths[0] if len(lengths)==1 else ''
                if (self.headers.get('Transfer-Encoding') or self.headers.get_content_type()!='application/json'
                    or not re.fullmatch(r'[0-9]{1,5}',size) or not 1<=int(size)<=SNAPSHOT_LIMIT):
                    self.send_content(400,{'error':'invalid_request'})
                    return
                try:
                    snapshots.replace(router_snapshot(self.rfile.read(int(size)),now()))
                    self.send_content(200,{'status':'accepted'})
                except (ValueError,UnicodeError,OSError,RecursionError):
                    self.send_content(400,{'error':'invalid_router_snapshot'})
                except sqlite3.Error:
                    self.send_content(503,{'error':'store_unavailable'})
                return
            if self.path=='/subscribers/import':
                if not allow_import:
                    self.send_content(404,{'error':'not_enabled'})
                    return
                if self.headers.get_all('Origin',[])!=[origin]:
                    self.send_content(403,{'error':'invalid_origin'})
                    return
                try:
                    if not auth.session(self.cookie()):
                        self.send_content(401,{'error':'authentication_required'})
                        return
                    lengths=self.headers.get_all('Content-Length',[])
                    size=lengths[0] if len(lengths)==1 else ''
                    if (self.headers.get('Transfer-Encoding') or self.headers.get_content_type()!='application/x-www-form-urlencoded'
                        or not re.fullmatch(r'[0-9]{1,5}',size) or not 1<=int(size)<=SNAPSHOT_LIMIT):
                        self.send_content(400,{'error':'invalid_request'})
                        return
                    f=parse_qs(self.rfile.read(int(size)).decode('ascii'),strict_parsing=True,max_num_fields=1)
                    if set(f)!={'snapshot'} or len(f['snapshot'])!=1:
                        raise ValueError('invalid field count')
                    snapshots.replace(f['snapshot'][0])
                    self.send_content(303,{'status':'imported'},headers=(('Location','/subscribers'),))
                except (ValueError,UnicodeError,OSError,RecursionError):
                    self.send_content(400,{'error':'invalid_snapshot'})
                except sqlite3.Error:
                    self.send_content(503,{'error':'store_unavailable'})
                return
            if self.path in ('/login','/logout'):
                if self.headers.get_all('Origin',[])!=[origin]:
                    self.send_content(403,{'error':'invalid_origin'})
                    return
                try:
                    if self.path=='/logout':
                        auth.logout(self.cookie())
                        self.send_content(303,{'status':'logged_out'},headers=(
                            ('Location','/login'),('Set-Cookie','__Host-isp-stage=; Max-Age=0; Path=/; Secure; HttpOnly; SameSite=Strict')))
                        return
                    lengths=self.headers.get_all('Content-Length',[])
                    size=lengths[0] if len(lengths)==1 else ''
                    if (self.headers.get('Transfer-Encoding') or self.headers.get_content_type()!='application/x-www-form-urlencoded'
                        or not re.fullmatch(r'[0-9]{1,3}',size) or not 1<=int(size)<=128):
                        self.show_login(400,'أدخل الرمزين.')
                        return
                    try:
                        fields=parse_qs(self.rfile.read(int(size)).decode('ascii'), strict_parsing=True,max_num_fields=2)
                    except (ValueError,OSError):
                        fields={}
                    if (set(fields)!={'pin','otp'} or any(len(vals)!=1 or not re.fullmatch(r'[0-9]{6}',vals[0]) for vals in fields.values())):
                        self.show_login(400,'أدخل الرمزين، ستة أرقام لكل واحد.')
                        return
                    status,token,retry=auth.login(fields['pin'][0],fields['otp'][0])
                    if token:
                        self.send_content(303,{'status':'signed_in'},headers=(
                            ('Location','/'),
                            ('Set-Cookie',f'__Host-isp-stage={token}; Max-Age={SESSION_TTL}; Path=/; Secure; HttpOnly; SameSite=Strict')))
                    elif retry:
                        self.show_login(status,'محاولات كثيرة. انتظر قليلاً وحاول مرة ثانية.',(('Retry-After',str(retry)),))
                    else:
                        self.show_login(status,'الرمزان غير صحيحين أو رمز المصادقة مستخدم سابقاً.')
                except sqlite3.Error:
                    self.send_content(503,{'error':'store_unavailable'})
                return
            if self.path == '/api/demo/sample':
                device='demo'
                expected=bearer
            elif self.path == '/api/pilot/rb951/telemetry' and pilot is not None:
                device='rb951'
                expected=pilot
            else:
                self.send_content(404, {'error':'not_found'})
                return
            if not self.authorized(expected):
                self.send_content(401, {'error':'authentication_required'})
                return
            lengths = self.headers.get_all('Content-Length', [])
            size = lengths[0] if len(lengths)==1 else ''
            if (self.headers.get('Transfer-Encoding') or self.headers.get_content_type()!='application/json'
                or not re.fullmatch(r'[0-9]{1,3}',size) or not 1 <= int(size) <= MAX_BODY):
                self.send_content(400, {'error':'invalid_request'})
                return
            try:
                data = json.loads(self.rfile.read(int(size)))
                if type(data) is not dict or set(data)!=(FIELDS if device=='demo' else METRICS):
                    raise ValueError()
                if device=='demo' and data['device'] not in DEVICES:
                    raise ValueError()
                if not all(type(data[k]) in (int,float) and 0<=data[k]<=100 and math.isfinite(data[k])
                           for k in ('cpu_percent','ram_percent')):
                    raise ValueError()
                if type(data['uptime_seconds']) is not int or not 0 <= data['uptime_seconds'] <= 10**9:
                    raise ValueError()
            except (ValueError, UnicodeError, OSError, RecursionError):
                self.send_content(400, {'error':'invalid_sample'})
                return
            try:
                with closing(db(path)) as c, c:
                    values=(data['cpu_percent'],data['ram_percent'],data['uptime_seconds'],now())
                    if device=='demo':
                        c.execute('''INSERT INTO latest_demo VALUES (?, ?, ?, ?, ?)
                            ON CONFLICT(device) DO UPDATE SET cpu=excluded.cpu, ram=excluded.ram,
                            uptime=excluded.uptime, received=excluded.received''', (data['device'],*values))
                        accepted=True
                    else:
                        changed=c.execute('''INSERT INTO latest_rb951 VALUES (1, ?, ?, ?, ?)
                            ON CONFLICT(id) DO UPDATE SET cpu=excluded.cpu, ram=excluded.ram,
                            uptime=excluded.uptime, received=excluded.received
                            WHERE excluded.received-latest_rb951.received>=?''', (*values,RB951_GAP))
                        accepted=changed.rowcount==1
            except sqlite3.Error:
                self.send_content(503, {'error':'store_unavailable'})
                return
            if not accepted:
                self.send_content(429,{'error':'sample_too_soon'},headers=(('Retry-After',str(RB951_GAP)),))
                return
            self.send_content(200, {'status':'accepted'})

        def setup(self):
            self.request.settimeout(6)
            super().setup()

    return ThreadingHTTPServer(address, Handler)

if __name__ == '__main__':
    os.umask(0o077)
    make_server(('0.0.0.0', 8080), os.environ.get('ISP_STAGE_DB','/data/stage.sqlite3'),
                os.environ['ISP_STAGE_PIN'], os.environ['ISP_STAGE_TOTP_SECRET'],
                os.environ['ISP_STAGE_INGEST_TOKEN'], os.environ['ISP_STAGE_ORIGIN'],
                rb951_key=os.environ.get('ISP_RB951_TELEMETRY_TOKEN'),
                allow_import=os.environ.get('ISP_STAGE_SUBSCRIBER_IMPORT')=='true',
                roster_key=os.environ.get('ISP_RB1100_SUBSCRIBER_TOKEN')).serve_forever()
