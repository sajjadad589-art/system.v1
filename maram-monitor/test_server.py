import base64
from http.client import HTTPConnection
import json
import tempfile
import threading
import unittest
from urllib.parse import urlencode
from auth import totp
from server import make_server

class StagingTest(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.path=tmp.name+'/test.sqlite3'
        self.pin='504792'
        self.raw=b'12345678901234567890'
        self.secret=base64.b32encode(self.raw).decode()
        self.key='k'*32
        self.now=1700000000
        self.origin='https://isp.example.test'
        self.sample={'device':'demo-rb951','cpu_percent':22.5,'ram_percent':35,'uptime_seconds':400}
        self.rb951_key=None
        self.allow_import=False
        self.roster_key=None
        self.start()

    def start(self):
        server=make_server(('127.0.0.1',0),self.path,self.pin,self.secret,self.key,self.origin,lambda:self.now,rb951_key=self.rb951_key,allow_import=self.allow_import,roster_key=self.roster_key)
        thread=threading.Thread(target=server.serve_forever,kwargs={'poll_interval':0.01})
        thread.start()
        self.server,self.thread=server,thread
        self.addCleanup(self.stop)

    def stop(self):
        if self.thread.is_alive():
            self.server.shutdown()
            self.thread.join()
            self.server.server_close()

    def request(self,path,method='GET',headers=None,body=None):
        c=HTTPConnection('127.0.0.1',self.server.server_port,timeout=2)
        try:
            c.request(method,path,body,headers or {})
            r=c.getresponse()
            return r.status,dict(r.getheaders()),r.read()
        finally: c.close()

    def signin(self,pin=None,otp=None,origin=None):
        return self.request('/login','POST',{'Origin':self.origin if origin is None else origin,
            'Content-Type':'application/x-www-form-urlencoded'},
            urlencode({'pin':self.pin if pin is None else pin,
                       'otp':totp(self.raw,self.now//30) if otp is None else otp}))
    def session(self):
        status,headers,_=self.signin()
        self.assertEqual(status,303)
        ck=headers['Set-Cookie']
        for flag in ('Secure','HttpOnly','SameSite=Strict','Path=/'):
            self.assertIn(flag,ck)
        return {'Cookie':ck.split(';')[0]}
    def demo(self,sample):
        return self.request('/api/demo/sample','POST',{'Authorization':'Bearer '+self.key,
                            'Content-Type':'application/json'},json.dumps(sample))

    def test_auth_origin_and_exact_two_factors(self):
        self.assertEqual(self.request('/healthz')[0],200)
        self.assertEqual(self.request('/')[1]['Location'],'/login')
        self.assertEqual(self.request('/api/telemetry')[0],401)
        self.assertEqual(self.signin(origin='https://other.example.test')[0],403)
        self.assertEqual(self.signin(pin='')[0],400)
        self.assertEqual(self.signin(otp='')[0],400)
        self.assertEqual(self.signin(pin='000000')[0],401)
        self.assertEqual(self.signin(otp=totp(self.raw,self.now//30+90))[0],401)
        self.assertEqual(self.request('/',headers=self.session())[0],200)
        self.assertEqual(self.signin()[0],401)

    def test_rate_limit_and_replay_survive_restart(self):
        self.session()
        self.stop()
        self.start()
        self.assertEqual(self.signin()[0],401)
        for _ in range(3):
            self.assertEqual(self.signin(pin='000000')[0],401)
        self.assertEqual(self.signin(pin='000000')[0],429)
        self.stop()
        self.start()
        self.now+=30
        self.assertEqual(self.signin()[0],429)
        self.now+=900
        self.session()

    def test_logout_and_expiry(self):
        headers=self.session()
        self.assertEqual(self.request('/logout','POST',{**headers,'Origin':self.origin})[0],303)
        self.assertEqual(self.request('/api/telemetry',headers=headers)[0],401)
        self.now+=30
        headers=self.session()
        self.now+=3601
        self.assertEqual(self.request('/api/telemetry',headers=headers)[0],401)

    def test_data_isolation_persistence_and_staleness(self):
        for s in ({**self.sample,'device':'rb1100'},{**self.sample,'command':'bad'},
                  {**self.sample,'ram_percent':float('nan')},{**self.sample,'cpu_percent':True}):
            self.assertEqual(self.demo(s)[0],400)
        self.assertEqual(self.demo(self.sample)[0],200)
        for p in ('/functions/v1/isp-router-commands','/api/commands','/api/subscribers'):
            self.assertEqual(self.request(p,'POST',{'Authorization':'Bearer '+self.key},'{}')[0],404)
        self.stop()
        self.start()
        headers=self.session()
        self.assertIn(b'22.5%',self.request('/devices',headers=headers)[2])
        self.now+=181
        rows=json.loads(self.request('/api/telemetry',headers=headers)[2])['devices']
        self.assertEqual(rows[0]['state'],'stale')
        self.assertIsNone(rows[0]['cpu_percent'])

    def test_totp_known_vector_and_setup_validation(self):
        self.assertEqual(totp(self.raw,59//30),'287082')
        with self.assertRaises(ValueError):
            make_server(('127.0.0.1',0),self.path,self.pin,'bad-secret',self.key,self.origin)
        with self.assertRaises(ValueError):
            make_server(('127.0.0.1',0),self.path,self.pin,self.secret,self.key,'http://insecure.test')

    def test_pilot_is_disabled_by_default_and_requires_separate_token(self):
        path='/api/pilot/rb951/telemetry'
        def post(key, sample):
            return self.request(path,'POST',{'Authorization':'Bearer '+key,
                'Content-Type':'application/json'},json.dumps(sample))[0]
        sample={k:v for k,v in self.sample.items() if k!='device'}
        self.assertEqual(post(self.key,sample),404)
        self.stop()
        self.rb951_key='r'*48
        self.start()
        self.assertEqual(post(self.key,sample),401)
        self.assertEqual(post(self.rb951_key,{**sample,'device':'RB951'}),400)
        self.assertEqual(post(self.rb951_key,{**sample,'command':'none'}),400)
        self.assertEqual(post(self.rb951_key,sample),200)
        self.assertEqual(post(self.rb951_key,sample),429)
        self.stop()
        self.start()
        self.assertEqual(post(self.rb951_key,sample),429)
        self.assertEqual(self.request('/api/telemetry')[0],401)
        session=self.session()
        result=json.loads(self.request('/api/telemetry',headers=session)[2])
        self.assertEqual(result['mode'],'pilot-read-only')
        rows={row['device']:row for row in result['devices']}
        self.assertEqual(rows['RB951']['source'],'rb951-pilot')
        self.assertEqual(rows['RB951']['cpu_percent'],22.5)
        self.assertEqual(rows['demo-rb951']['state'],'waiting')
        page=self.request('/devices',headers=session)[2].decode()
        self.assertIn('الأجهزة والراوترات',page)
        self.assertIn('22.5%',page)
        self.assertLess(page.index('>RB951<'),page.index('>demo-rb951<'))
        self.assertIn('قناة تنفيذ الأوامر',page)
        self.assertIn('device-calm-card',page)
        self.assertIn('section-grid',self.request('/',headers=session)[2].decode())
        self.assertEqual(self.request('/assets/legacy.css')[1]['Content-Type'],'text/css; charset=utf-8')
        self.assertEqual(self.request('/devices')[1]['Location'],'/login')
        self.assertNotIn('supabase.co',page)
        self.assertNotIn('src="http',page)
        self.now+=181
        rows=json.loads(self.request('/api/telemetry',headers=session)[2])['devices']
        self.assertEqual(rows[-1]['state'],'stale')
        self.assertIsNone(rows[-1]['cpu_percent'])
        self.assertIn('العينة قديمة',self.request('/devices',headers=session)[2].decode())
        self.assertEqual(post(self.rb951_key,sample),200)

    def test_pilot_cannot_share_demo_token(self):
        with self.assertRaises(ValueError):
            make_server(('127.0.0.1',0),self.path,self.pin,self.secret,self.key,self.origin,
                        rb951_key=self.key)

    def test_subscriber_snapshot_is_private_and_rejects_secrets(self):
        path='/subscribers/import'
        raw={'as_of':'2026-12-05T12:01:00Z','subscribers':[{
            'id':'33cc0000-0000-4000-a000-000000000010','name':'<b>Fixture</b>','package':'Basic',
            'account_status':'ACTIVE','subscription_status':None,'expires_at':None}]}
        form=urlencode({'snapshot':json.dumps(raw)})
        headers={'Origin':self.origin,'Content-Type':'application/x-www-form-urlencoded'}
        self.assertEqual(self.request(path,'POST',headers,form)[0],404)
        self.stop()
        self.allow_import=True
        self.start()
        self.assertEqual(self.request('/subscribers')[1]['Location'],'/login')
        self.assertEqual(self.request(path,'POST',headers,form)[0],401)
        cookie=self.session()
        self.assertEqual(self.request(path,'POST',{**headers,**cookie,'Origin':'https://else.test'},form)[0],403)
        self.assertEqual(self.request(path,'POST',{**headers,**cookie},form)[0],303)
        self.stop()
        self.start()
        status,_,body=self.request('/subscribers',headers=cookie)
        self.assertEqual(status,200)
        self.assertIn(b'&lt;b&gt;Fixture&lt;/b&gt;',body)
        self.assertNotIn(raw['subscribers'][0]['id'].encode(),body)
        raw['subscribers'][0]['pppoe_password']='fake'
        rejected=urlencode({'snapshot':json.dumps(raw)})
        self.assertEqual(self.request(path,'POST',{**headers,**cookie},rejected)[0],400)
        self.assertIn(b'&lt;b&gt;Fixture&lt;/b&gt;',self.request('/subscribers',headers=cookie)[2])

    def test_rb1100_roster_is_opt_in_and_only_accepts_minimum_fields(self):
        path='/api/pilot/rb1100/subscribers'
        sample={'accounts':[{'account':'fixture-pppoe','profile':'Basic','disabled':False}]}
        def post(token,payload):
            return self.request(path,'POST',{'Authorization':'Bearer '+token,
                'Content-Type':'application/json'},json.dumps(payload))[0]
        self.assertEqual(post(self.key,sample),404)
        self.stop()
        self.roster_key='z'*48
        self.allow_import=True
        self.start()
        self.assertEqual(post(self.key,sample),401)
        self.assertEqual(post(self.roster_key,{'accounts':[]}),400)
        self.assertEqual(post(self.roster_key,{'accounts':[{**sample['accounts'][0],'password':'bad'}]}),400)
        self.assertEqual(post(self.roster_key,sample),200)
        auth=self.session()
        body=self.request('/subscribers',headers=auth)[2]
        self.assertIn(b'fixture-pppoe',body)
        self.assertIn(b'RB1100',body)
        self.assertNotIn(b'/subscribers/import',body)
        self.assertEqual(self.request('/functions/v1/isp-router-commands','POST',{},'{}')[0],404)
