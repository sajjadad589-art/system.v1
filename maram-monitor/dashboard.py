"""Read-only Maram dashboard using the layout and palette of ISP Control."""
from datetime import datetime, timedelta, timezone
from html import escape

BAGHDAD = timezone(timedelta(hours=3))

def time_label(value):
    if value is None:
        return 'ما وصلت قراءة بعد'
    return datetime.fromisoformat(value).astimezone(BAGHDAD).strftime('%Y-%m-%d %H:%M:%S') + ' (UTC+03)'

def render_dashboard(rows):
    real = [row for row in rows if row['source']=='rb951-pilot']
    demos = [row for row in rows if row['source']=='synthetic']
    state_labels = {'recent':'قراءة حديثة','stale':'العينة قديمة','waiting':'بانتظار عينة'}
    def render_card(row):
        state=row['state']
        if state=='recent':
            detail=f"المعالج {row['cpu_percent']:g}% · الذاكرة {row['ram_percent']:g}%"
            uptime=f"مدة التشغيل: {row['uptime_seconds']} ثانية"
        else:
            detail=state_labels[state]
            uptime='ما نعرض نسب قديمة كأنها قياس حالي'
        return (
            '<article class="device"><strong dir="ltr">'+escape(row['device'])+'</strong>'
            '<span class="pill '+escape(state)+'">'+escape(state_labels[state])+'</span>'
            '<p>'+escape(detail)+'</p><p class="muted">'+escape(uptime)+'</p>'
            '<time dir="ltr">'+escape(time_label(row['observed_at']))+'</time></article>'
        )
    live_cards = ''.join(map(render_card,real)) or '<p class="muted">ربط الراوتر الفعلي غير مفعّل على هذه النسخة.</p>'
    demo_cards=''.join(map(render_card,demos))
    return '''<!doctype html><html lang="ar" dir="rtl">
<meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<meta http-equiv="refresh" content="30"><title>ISP Control | مرام</title>
<style>
:root{color-scheme:dark;--bg:#061225;--panel:#0c213e;--panel2:#102b4e;--line:#244b79;--text:#f6f9ff;--muted:#a9bdd8;--blue:#9bd7ff}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--text);font:1rem system-ui,sans-serif;line-height:1.6}
a{color:var(--blue)}a:focus-visible,button:focus-visible{outline:3px solid var(--blue);outline-offset:3px}
.top{display:flex;justify-content:space-between;align-items:center;padding:1rem 1.5rem;border-bottom:1px solid var(--line);background:var(--panel)}
.brand{font:bold 1.25rem system-ui}.layout{display:grid;grid-template-columns:13rem minmax(0,1fr);max-width:76rem;margin:auto}
nav{padding:1.25rem;border-inline-end:1px solid var(--line)}nav a{display:block;margin-bottom:.65rem;padding:.45rem .6rem;border-radius:.5rem;background:var(--panel2);text-decoration:none}
main{padding:1.25rem;min-width:0}.section{margin-block:1.3rem}.muted,time{color:var(--muted)}
.summary,.device,.gates li{background:var(--panel);border:1px solid var(--line);border-radius:.8rem;padding:.8rem 1rem}
.devices,.gates{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,15rem),1fr));gap:.75rem}
.device p{margin:.55rem 0}.pill{display:inline-block;margin-inline-start:.6rem;padding:.13rem .55rem;background:#41351e;border-radius:99rem;color:#ffe5a2}.recent{background:#123c35;color:#b6f8d0}
.gates{list-style:none;padding:0}.gates li strong{display:block}button{font:inherit;color:var(--text);background:var(--panel2);border:1px solid var(--line);border-radius:.5rem;padding:.35rem .7rem}
@media(max-width:44rem){.layout{display:block}nav{display:flex;flex-wrap:wrap;gap:.4rem;border:0;padding:.75rem 1rem 0}nav a{margin:0}.top,main{padding:.85rem 1rem}}
</style>
<header class="top"><span class="brand" dir="ltr">ISP Control</span>
<form method="post" action="/logout"><button>تسجيل الخروج</button></form></header>
<div class="layout"><nav aria-label="أقسام المراقبة">
<a href="#overview">الرئيسية</a><a href="#routers">الأجهزة والراوترات</a>
<a href="#pending">حالة الربط</a><a href="#demo">بيانات الاختبار</a></nav>
<main><section class="summary" id="overview"><h1>مراقبة الشبكة على مرام</h1>
<p>قراءة فقط. تتحدّث الصفحة كل 30 ثانية؛ وصول القياس لا يعني تشغيل كل خدمات البرج.</p><a href="/">حدّث هسه</a></section>
<section class="section" id="routers"><h2>الأجهزة والراوترات</h2><div class="devices">'''+live_cards+'''</div>
<p class="muted">RB1100 بعده غير مربوط. غياب القياس مو دليل على انقطاع إنترنت المشتركين.</p></section>
<section class="section" id="pending"><h2>حالة الربط</h2><ul class="gates">
<li><strong>المشتركون والباقات</strong><span class="muted">بعدهم ما اننقلوا</span></li>
<li><strong>الاشتراكات والمدفوعات</strong><span class="muted">بعدها ما اننقلت</span></li>
<li><strong>أوامر الراوتر والتنبيهات</strong><span class="muted">معطّلة بهالنسخة</span></li></ul></section>
<section class="section" id="demo"><h2>بيانات الاختبار</h2><div class="devices">'''+demo_cards+'''</div></section></main></div></html>'''
