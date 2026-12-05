import base64
from http.client import HTTPConnection
import json
import tempfile
import threading
import unittest
from server import make_server

class StagingTest(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path=self.temp.name+'/test.sqlite3'
        self.now=1700000000
        self.user='test'
        self.password='p'*32
        self.key='k'*32
        self.basic='Basic '+base64.b64encode(f'{self.user}:{self.password}'.encode()).decode()
        self.bearer='Bearer '+self.key
        self.sample={'device':'demo-rb951','cpu_percent':22.5,'ram_percent':35,'uptime_seconds':400}
        self.start()

    def start(self):
        self.server=make_server(('127.0.0.1',0),self.path,self.user,self.password,self.key,lambda:self.now)
        self.thread=threading.Thread(target=self.server.serve_forever,kwargs={'poll_interval':0.01})
        self.thread.start()
        self.addCleanup(self.stop)

    def stop(self):
        if self.thread.is_alive():
            self.server.shutdown()
            self.thread.join()
            self.server.server_close()

    def request(self,path,auth=None,payload=None):
        c=HTTPConnection('127.0.0.1',self.server.server_port,timeout=2)
        try:
            headers={} if auth is None else {'Authorization':auth}
            if payload is not None: headers['Content-Type']='application/json'
            c.request('GET' if payload is None else 'POST',path,
                      None if payload is None else json.dumps(payload),headers)
            r=c.getresponse()
            return r.status,r.read()
        finally: c.close()

    def test_auth_and_isolation(self):
        self.assertEqual(self.request('/healthz')[0],200)
        self.assertEqual(self.request('/')[0],401)
        self.assertEqual(self.request('/api/telemetry',self.bearer)[0],401)
        self.assertEqual(self.request('/api/demo/sample',self.basic,self.sample)[0],401)
        for p in ('/functions/v1/isp-router-commands','/api/commands','/api/subscribers'):
            self.assertEqual(self.request(p,self.bearer,self.sample)[0],404)

    def test_rejects_real_identity_and_extra_fields(self):
        for sample in ({**self.sample,'device':'rb1100'},{**self.sample,'command':'bad'},
                       {**self.sample,'ram_percent':float('nan')},{**self.sample,'cpu_percent':True}):
            self.assertEqual(self.request('/api/demo/sample',self.bearer,sample)[0],400)

    def test_fresh_stale_and_persistence(self):
        self.assertEqual(self.request('/api/demo/sample',self.bearer,self.sample)[0],200)
        self.stop()
        self.start()
        self.assertIn(b'22.5%',self.request('/',self.basic)[1])
        data=json.loads(self.request('/api/telemetry',self.basic)[1])
        self.assertEqual(data['devices'][0]['state'],'recent')
        self.assertEqual(data['devices'][1]['state'],'waiting')
        self.now+=181
        data=json.loads(self.request('/api/telemetry',self.basic)[1])
        self.assertEqual(data['devices'][0]['state'],'stale')
        self.assertIsNone(data['devices'][0]['cpu_percent'])

    def test_credentials_cannot_overlap(self):
        with self.assertRaises(ValueError):
            make_server(('127.0.0.1',0),self.path,self.user,self.password,self.password)

if __name__=='__main__':
    unittest.main()
