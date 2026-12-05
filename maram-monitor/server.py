"""Independent ISP telemetry trial. Does not provide any router action routes."""
import base64
from contextlib import closing
from datetime import datetime, timezone
import hashlib
import hmac
import html
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import math
import os
import re
import sqlite3
import time

DEVICES = ('demo-rb951', 'demo-rb1100')
FIELDS = {'device', 'cpu_percent', 'ram_percent', 'uptime_seconds'}
MAX_BODY = 512
STALE_AFTER = 180

def digest(value):
    return hashlib.sha256(value.encode()).digest()

def db(path):
    return sqlite3.connect(path, timeout=2)

def make_server(address, path, user, password, key, now=time.time):
    if (not re.fullmatch(r'[A-Za-z0-9_-]{3,40}', user)
        or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}', password)
        or not re.fullmatch(r'[A-Za-z0-9_-]{32,128}', key) or password == key):
        raise ValueError('Set independent, randomly generated URL-safe staging credentials')
    with closing(db(path)) as c, c:
        c.execute('''CREATE TABLE IF NOT EXISTS latest_demo (
            device TEXT PRIMARY KEY, cpu REAL, ram REAL, uptime INTEGER, received REAL)''')
    basic = digest('Basic '+base64.b64encode(f'{user}:{password}'.encode()).decode())
    bearer = digest('Bearer '+key)

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_args):
            pass  # Do not log credentials, telemetry or arbitrary client-supplied paths.

        def send_content(self, status, data, content='application/json', authenticate=False):
            if content == 'application/json':
                data = json.dumps(data, ensure_ascii=False, allow_nan=False)
            payload = data.encode()
            self.send_response(status)
            self.send_header('Content-Type', content+'; charset=utf-8')
            self.send_header('Content-Length', str(len(payload)))
            self.send_header('Cache-Control', 'no-store')
            self.send_header('X-Content-Type-Options', 'nosniff')
            self.send_header('Referrer-Policy', 'no-referrer')
            self.send_header('Content-Security-Policy', "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; form-action 'none'; base-uri 'none'")
            if authenticate:
                self.send_header('WWW-Authenticate', 'Basic realm="ISP Maram staging"')
            self.end_headers()
            self.wfile.write(payload)

        def authorized(self, expected):
            values = self.headers.get_all('Authorization', [])
            return len(values) == 1 and len(values[0]) <= 512 and hmac.compare_digest(digest(values[0]), expected)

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
            if self.path not in ('/', '/api/telemetry'):
                self.send_content(404, {'error':'not_found'})
                return
            if not self.authorized(basic):
                self.send_content(401, {'error':'authentication_required'}, authenticate=True)
                return
            try:
                with closing(db(path)) as c:
                    observed = {r[0]:r[1:] for r in c.execute('SELECT device,cpu,ram,uptime,received FROM latest_demo')}
            except sqlite3.Error:
                self.send_content(503, {'error':'store_unavailable'})
                return
            rows = []
            for device in DEVICES:
                sample = observed.get(device)
                fresh = sample and 0 <= now()-sample[3] <= STALE_AFTER
                rows.append({'device':device,
                             'state':'recent' if fresh else ('stale' if sample else 'waiting'),
                             'observed_at':datetime.fromtimestamp(sample[3], timezone.utc).isoformat() if sample else None,
                             'cpu_percent':sample[0] if fresh else None,
                             'ram_percent':sample[1] if fresh else None,
                             'uptime_seconds':sample[2] if fresh else None})
            if self.path == '/api/telemetry':
                self.send_content(200, {'mode':'synthetic-only', 'devices':rows})
                return
            def label(r):
                if r['state'] != 'recent':
                    return 'العينة قديمة' if r['state']=='stale' else 'بانتظار عينة'
                return f"المعالج {r['cpu_percent']:g}% · الذاكرة {r['ram_percent']:g}%"
            cards = ''.join('<article><h2 dir="ltr">'+html.escape(r['device'])+'</h2><p>'+
                            html.escape(label(r))+'</p><small dir="ltr">'+html.escape(r['observed_at'] or '')+
                            '</small></article>' for r in rows)
            page = '''<!doctype html><html lang="ar" dir="rtl"><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>ISP Control | تجربة مرام</title><style>
body{font:1.1rem system-ui;background:#111b2b;color:#e4f1ff;max-width:42rem;margin:2rem auto;padding:1rem}
article{background:#1a293f;border-radius:1rem;padding:1rem;margin:1rem 0}h2{text-align:right}a{color:#a5daff}
</style><h1>ISP Control على مرام</h1>
<p>نسخة اختبار ببيانات وهمية. لا تعرض حالة البرج الفعلية، ولا ترسل أوامر لأي راوتر.</p>
'''+cards+'<p><a href="/">تحديث القياسات</a></p></html>'
            self.send_content(200, page, content='text/html')

        def do_POST(self):
            if self.path != '/api/demo/sample':
                self.send_content(404, {'error':'not_found'})
                return
            if not self.authorized(bearer):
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
                if type(data) is not dict or set(data)!=FIELDS or data['device'] not in DEVICES:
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
                    c.execute('''INSERT INTO latest_demo VALUES (?, ?, ?, ?, ?)
                        ON CONFLICT(device) DO UPDATE SET cpu=excluded.cpu, ram=excluded.ram,
                        uptime=excluded.uptime, received=excluded.received''',
                        (data['device'],data['cpu_percent'],data['ram_percent'],data['uptime_seconds'],now()))
            except sqlite3.Error:
                self.send_content(503, {'error':'store_unavailable'})
                return
            self.send_content(200, {'status':'accepted'})

        def setup(self):
            self.request.settimeout(6)
            super().setup()

    return ThreadingHTTPServer(address, Handler)

if __name__ == '__main__':
    os.umask(0o077)
    make_server(('0.0.0.0', 8080), os.environ.get('ISP_STAGE_DB','/data/stage.sqlite3'),
                os.environ['ISP_STAGE_USER'], os.environ['ISP_STAGE_PASSWORD'],
                os.environ['ISP_STAGE_INGEST_TOKEN']).serve_forever()
