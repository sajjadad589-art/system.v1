"""Original ISP Control shell and style, bound to the read-only Maram view."""
from datetime import datetime, timedelta, timezone
from html import escape
from pathlib import Path

HERE=Path(__file__).parent
SHELL=(HERE/'legacy-shell.html').read_text(encoding='utf-8')
CSS=(HERE/'legacy.css').read_text(encoding='utf-8')
BAGHDAD=timezone(timedelta(hours=3))
STATES={'recent':'قراءة حديثة','stale':'العينة قديمة','waiting':'بانتظار عينة'}
SECTIONS=(
    ('active','♙','إدارة المشتركين','إدارة جميع حالات المشتركين والتجديد والتعديل',''),
    ('online','◉','المشتركون المتصلون','عرض IP والسرعة والحالة المباشرة','green'),
    ('packages','▰','الاشتراكات والباقات','الباقات والأسعار والمدة والتجديد','purple'),
    ('devices','⌁','الأجهزة والراوترات','حالة الراوترات والموارد',''),
    ('payments','▥','المدفوعات','الدفعات وسجل التسديد','orange'),
    ('alerts','♢','التنبيهات','انقطاع الأجهزة وانتهاء الاشتراكات','red'),
    ('appTests','◈','قائمة الاختبار','اختبارات الخدمة عند توفرها',''),
    ('usageInsights','▤','مراقبة الاستهلاك','عرض الاستهلاك الحالي لكل مشترك',''),
)

def heading(title,detail):
    return ('<div class="calm-head"><div><h1>'+escape(title)+'</h1><div class="muted">'+
            escape(detail)+'</div></div></div>')

def summary(real):
    cards=[]
    fresh=sum(r['state']=='recent' for r in real)
    for key,icon,title,caption,color in SECTIONS:
        target={'devices':'/devices','active':'/subscribers'}.get(key)
        cards.append(
            '<div class="section-entry '+color+'"'+('' if target else ' aria-disabled="true"')+'><div>'+
            '<div class="section-icon">'+icon+'</div><h3>'+title+'</h3><p>'+caption+'</p></div>'+
            ('<form method="get" action="'+target+'"><button class="btn small">فتح القسم</button></form>'
             if target else '<div class="open-link">غير مربوط بمرام بعد</div>')+'</div>'
        )
    return heading('مرحباً بك في ISP Control','نسخة مرام الاختبارية · المراقبة فقط')+(
        '<div class="section-grid">'+''.join(cards)+'</div>'+
        '<div class="activity-strip"><b>آخر الحالات</b><div class="empty compact-empty">'+
        ('توجد قراءة حديثة من RB951' if fresh else 'ماكو قراءة فعلية حديثة')+
        ' · تنفيذ الأوامر غير مفعّل</div></div>'
    )

def card(row):
    fresh=row['state']=='recent'
    cpu=f"{row['cpu_percent']:g}%" if fresh else '—'
    ram=f"{row['ram_percent']:g}%" if fresh else '—'
    uptime=f"{row['uptime_seconds']} ثانية" if fresh else '—'
    at=row['observed_at']
    at=datetime.fromisoformat(at).astimezone(BAGHDAD).strftime('%Y-%m-%d %H:%M:%S') if at else '—'
    def metric(label,value,bar=False):
        return ('<div class="device-metric"><span>'+label+'</span><b>'+escape(value)+'</b>'+
                ('<div class="progress-line"><i style="width:'+escape(value)+'"></i></div>' if bar and fresh else '')+'</div>')
    return ('<div class="device-calm-card"><div class="device-calm-head"><div><h3>'+escape(row['device'])+
        '</h3><small>'+('MikroTik' if row['source']=='rb951-pilot' else 'تجريبي')+'</small></div>'+
        '<span class="badge">'+STATES[row['state']]+'</span></div><div class="device-metrics">'+
        metric('CPU',cpu,True)+metric('RAM',ram,True)+metric('وقت التشغيل',uptime)+
        metric('الجلسات','غير مربوطة')+'</div><div class="device-foot"><span>آخر قراءة (بغداد): '+
        escape(at)+'</span><span>حالة الإنترنت: غير مقاسة</span></div></div>')

def devices(real,demos):
    fresh=sum(r['state']=='recent' for r in real)
    return heading('الأجهزة والراوترات','قراءات مرام؛ فقدان العينة مو دليل على انقطاع الإنترنت')+(
        '<div class="soft-stats"><div class="soft-stat green"><div class="stat-icon">⌁</div><div><b>'+
        str(fresh)+'</b><span>أجهزة ذات قراءة حديثة</span></div></div>'+
        '<div class="soft-stat"><div class="stat-icon">↯</div><div><b>معطّلة</b><span>قناة تنفيذ الأوامر</span></div></div></div>'+
        '<div class="device-card-grid">'+
        (''.join(map(card,real)) or '<div class="empty">استقبال RB951 غير مفعّل.</div>')+
        '</div><div class="activity-strip">RB1100 غير مربوط بعد. <a href="/devices">تحديث</a></div>'+
        '<div class="activity-strip"><h2>بيانات الاختبار</h2><div class="device-card-grid">'+
        ''.join(map(card,demos))+'</div></div>'
    )

def render_dashboard(rows,page='dashboard',override=None):
    real=[r for r in rows if r['source']=='rb951-pilot']
    demos=[r for r in rows if r['source']=='synthetic']
    content=override if override is not None else (devices(real,demos) if page=='devices' else summary(real))
    shell=SHELL.replace('<!-- CONTENT -->',content)
    for tab in ('dashboard','devices','active'):
        shell=shell.replace('<!-- ACTIVE_'+tab+' -->','class="active" aria-current="page"' if tab==page else '')
    return ('<!doctype html><html lang="ar" dir="rtl"><head><meta charset="utf-8">'+
            '<meta name="viewport" content="width=device-width, initial-scale=1, viewport-fit=cover">'+
            ('<meta http-equiv="refresh" content="30">' if page=='devices' else '')+
            '<title>ISP Control</title><link rel="stylesheet" href="/assets/legacy.css"></head><body>'+
            shell+'</body></html>')
