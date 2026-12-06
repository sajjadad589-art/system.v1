#!/usr/bin/env python3
"""Verify the original ISP login and read path on the sealed Maram stack."""
import base64
from getpass import getpass
from ipaddress import IPv4Address
import json
from pathlib import Path
import re
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

PROJECT='isp_maram_restore_v1'
NETWORK=PROJECT+'_default'
BASE=Path('/opt/isp-maram-restore-v1')

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*_a,**_k):
        return None

client=build_opener(ProxyHandler({}),NoRedirect())
def docker(*args):
    return json.loads(subprocess.check_output(('docker',*args),text=True,stderr=subprocess.DEVNULL,timeout=12))[0]

def origin(service,port):
    c=docker('inspect',f'{PROJECT}-{service}-1')
    n=c['NetworkSettings']
    labels=c['Config']['Labels']
    if (labels.get('com.docker.compose.project')!=PROJECT
            or labels.get('com.docker.compose.service')!=service
            or set(n['Networks'])!={NETWORK}
            or any((n.get('Ports') or {}).values()) or not c['State']['Running']):
        raise ValueError('Expected isolated ISP service only.')
    ip=IPv4Address(n['Networks'][NETWORK]['IPAddress'])
    if not ip.is_private:
        raise ValueError('Not a private service IP.')
    return f'http://{ip}:{port}'

def get_json(base,path,key=None,body=None):
    headers={'Accept':'application/json'}
    if key:
        headers['Authorization']='Bearer '+key
    data=None
    if body is not None:
        headers['Content-Type']='application/json'
        data=json.dumps(body,separators=(',',':')).encode()
    with client.open(Request(base+path,data=data,headers=headers),timeout=12) as r:
        raw=r.read(131072)
        return json.loads(raw) if raw else None

step='private network check'
token=None
try:
    if docker('network','inspect',NETWORK)['Internal'] is not True:
        raise ValueError('Network is not internal.')
    auth=origin('auth',9999)
    rest=origin('rest',3000)
    keys=[l.split('=',1)[1].strip() for l in (BASE/'.env').read_text().splitlines() if l.startswith('ANON_KEY=')]
    if len(keys)!=1 or not re.fullmatch(r'[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+',keys[0]):
        raise ValueError('Compatible public client key unavailable.')
    key=keys[0]
    p=key.split('.')[1]
    if json.loads(base64.urlsafe_b64decode(p+'='*(-len(p)%4))).get('role')!='anon':
        raise ValueError('Only the public anon key is allowed for this check.')
    user=(input('ISP username [sajjad]: ').strip() or 'sajjad').lower()
    if not re.fullmatch(r'[a-z0-9._-]{3,32}',user):
        raise ValueError('Invalid ISP username.')
    step='original username resolver'
    email=get_json(rest,'/rpc/resolve_login_email',key,{'p_username':user})
    if not isinstance(email,str) or '@' not in email:
        raise ValueError('No owner email for that username.')
    pin=getpass('New ISP PIN: ')
    if not re.fullmatch(r'[0-9]{6}',pin):
        raise ValueError('Expected six digits.')
    step='Auth sign-in'
    session=get_json(auth,'/token?grant_type=password',key,{'email':email,'password':pin})
    del pin
    token=session['access_token']
    uid=session['user']['id']
    step='authenticated profile check'
    profile=get_json(rest,'/profiles?'+urlencode({'select':'username,role','id':'eq.'+uid}),token)
    if profile!=[{'username':user,'role':'OWNER'}]:
        raise ValueError('The signed-in owner profile did not match.')
    step='read-only subscribers page check'
    records=get_json(rest,'/subscribers?select=id&limit=1',token)
    if not isinstance(records,list):
        raise ValueError('Read failed.')
    print('ISP_LOGIN_READY: original resolver, new owner login, and subscriber read succeeded privately.')
except HTTPError as e:
    print(f'ISP_LOGIN_CHECK_FAILED at {step}: HTTP {e.code}',file=sys.stderr)
    sys.exit(1)
except (ValueError,URLError,OSError,KeyError,TypeError,subprocess.SubprocessError) as e:
    reason=str(e) if type(e) is ValueError else 'private health, key, or connection mismatch'
    print(f'ISP_LOGIN_CHECK_FAILED at {step}: {reason}',file=sys.stderr)
    sys.exit(1)
finally:
    if token:
        try:
            get_json(auth,'/logout?scope=local',token,{})
        except (HTTPError,ValueError,URLError,OSError):
            pass
