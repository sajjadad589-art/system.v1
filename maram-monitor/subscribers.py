"""Minimal subscriber snapshot for the authenticated Maram trial."""
from contextlib import closing
from datetime import datetime, timezone
from html import escape
import json
import re
import sqlite3
from uuid import UUID, uuid5

FIELDS={'id','name','package','account_status','subscription_status','expires_at'}
LIMIT=65536

def canonical_time(value):
    if not isinstance(value,str) or len(value)>40:
        raise ValueError('invalid timestamp')
    t=datetime.fromisoformat(value)
    if t.tzinfo is None or not 2000 <= t.year <= 2099:
        raise ValueError('invalid timestamp')
    return t.astimezone(timezone.utc).isoformat()

def label(value,n,nullable=False):
    if value is None and nullable:
        return None
    if not isinstance(value,str) or not 1<=len(value.strip())<=n or len(value)>n or any(ord(c)<32 for c in value):
        raise ValueError('invalid field')
    return value.strip()

def validate(raw):
    data=json.loads(raw)
    if not isinstance(data,dict) or set(data)!={'as_of','subscribers'}:
        raise ValueError('invalid snapshot')
    if not isinstance(data['subscribers'],list) or not 1<=len(data['subscribers'])<=250:
        raise ValueError('invalid row count')
    checked=[]
    seen=set()
    for row in data['subscribers']:
        if not isinstance(row,dict) or set(row)!=FIELDS or not isinstance(row['id'],str):
            raise ValueError('invalid row shape')
        uid=str(UUID(row['id']))
        if uid in seen:
            raise ValueError('duplicate subscriber')
        seen.add(uid)
        state=row['account_status']
        if not isinstance(state,str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,31}',state):
            raise ValueError('invalid account state')
        sub=row['subscription_status']
        if sub is not None and (not isinstance(sub,str) or not re.fullmatch(r'[A-Z][A-Z0-9_]{0,31}',sub)):
            raise ValueError('invalid subscription state')
        checked.append((uid,label(row['name'],160),label(row['package'],100,True),
                        row['account_status'],sub,canonical_time(row['expires_at']) if row['expires_at'] is not None else None))
    return canonical_time(data['as_of']),checked

class Snapshot:
    def __init__(self,path):
        self.path=path
        with closing(sqlite3.connect(path,timeout=2)) as c,c:
            c.execute('''create table if not exists maram_subscribers(
                id text primary key, name text not null, package text,
                account_status text not null, subscription_status text, expires_at text)''')
            c.execute('create table if not exists maram_subscriber_snapshot (id integer primary key check(id=1), as_of text not null)')
    def replace(self,raw):
        as_of,rows=validate(raw)
        with closing(sqlite3.connect(self.path,timeout=2)) as c,c:
            c.execute('begin immediate')
            current=c.execute('select as_of from maram_subscriber_snapshot where id=1').fetchone()
            if current and datetime.fromisoformat(as_of)<datetime.fromisoformat(current[0]):
                raise ValueError('older snapshot')
            c.execute('delete from maram_subscribers')
            c.executemany('insert into maram_subscribers values (?,?,?,?,?,?)',rows)
            c.execute('insert into maram_subscriber_snapshot values(1,?) on conflict(id) do update set as_of=excluded.as_of',(as_of,))
    def page(self):
        with closing(sqlite3.connect(self.path,timeout=2)) as c,c:
            c.execute('begin')
            last=c.execute('select as_of from maram_subscriber_snapshot where id=1').fetchone()
            rows=c.execute('select name,package,account_status,subscription_status,expires_at from maram_subscribers order by name,id').fetchall()
        return (last[0] if last else None),rows

def render_subscribers(snapshot,allow_import,router_enabled=False):
    as_of,rows=snapshot
    content='<div class="calm-head"><div><h1>إدارة المشتركين</h1><p>لقطة مؤرخة للقراءة فقط. ليست حالة اتصال مباشرة.</p></div></div>'
    if router_enabled:
        content=content.replace('إدارة المشتركين</h1>','إدارة المشتركين · RB1100</h1>').replace('لقطة مؤرخة للقراءة فقط. ليست حالة اتصال مباشرة.','القائمة من راوتر RB1100 للقراءة فقط. الحالة تعني تفعيل الحساب، وليست حالة اتصاله.')
    if as_of:
        content+='<div class="activity-strip">آخر لقطة: '+escape(as_of)+'</div>'
    localized={'ACTIVE':'فعال','EXPIRED':'منتهي','SUSPENDED':'موقوف','CANCELLED':'ملغى','PENDING':'بانتظار'}
    if rows:
        content+='<div class="calm-table"><table><thead><tr><th>المشترك</th><th>الباقة</th><th>حالة الحساب</th><th>حالة الاشتراك</th><th>تاريخ الانتهاء</th></tr></thead><tbody>'
        content+=''.join('<tr>'+''.join('<td>'+escape(v or '—')+'</td>' for v in [n,p,localized.get(a,a),localized.get(s,s),e[:10] if e else None])+'</tr>' for n,p,a,s,e in rows)
        content+='</tbody></table></div>'
    else:
        content+='<div class="empty">لا توجد لقطة مستوردة بعد.</div>'
    if allow_import:
        content+='''<div class="activity-strip"><h2>استيراد لقطة محدودة</h2>
<form method="post" action="/subscribers/import" autocomplete="off">
<label for="snapshot">الصق JSON من استعلام التصدير المعتمد فقط</label><br>
<textarea class="input" rows="6" id="snapshot" name="snapshot" required maxlength="45000"></textarea><br>
<button class="btn primary">استبدال لقطة مرام الحالية</button></form></div>'''
    return content

ROSTER_NAMESPACE=UUID('81726707-8897-4df7-a02d-95cbe89d638f')

def router_snapshot(raw,received):
    """Normalize an outbound read-only RB1100 PPPoE account listing."""
    msg=json.loads(raw)
    if not isinstance(msg,dict) or set(msg)!={'accounts'} or not isinstance(msg['accounts'],list) or not 1<=len(msg['accounts'])<=250:
        raise ValueError('invalid router snapshot')
    accounts=[]
    for row in msg['accounts']:
        if not isinstance(row,dict) or set(row)!={'account','profile','disabled'} or type(row['disabled']) is not bool:
            raise ValueError('invalid router fields')
        account=label(row['account'],120)
        profile=label(row['profile'],100,True)
        accounts.append({'id':str(uuid5(ROSTER_NAMESPACE,account)), 'name':account,
            'package':profile,'account_status':'SUSPENDED' if row['disabled'] else 'ACTIVE',
            'subscription_status':None,'expires_at':None})
    return json.dumps({'as_of':datetime.fromtimestamp(received,timezone.utc).isoformat(),'subscribers':accounts})
