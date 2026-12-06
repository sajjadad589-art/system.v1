#!/usr/bin/env python3
"""Create the first owner through GoTrue on the sealed local ISP restore target."""
import base64
from getpass import getpass
from ipaddress import IPv4Address
import json
from pathlib import Path
import re
import secrets
import subprocess
import sys
from urllib.error import HTTPError, URLError
from urllib.request import Request, build_opener, ProxyHandler, HTTPRedirectHandler

BASE=Path('/opt/isp-maram-restore-v1')
NET='isp_maram_restore_v1_default'
AUTH='isp_maram_restore_v1-auth-1'
DB='isp_maram_restore_v1-db-1'

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self,*_args,**_kw):
        return None
opener=build_opener(ProxyHandler({}),NoRedirect())

def run(*cmd,source=None):
    result=subprocess.run(cmd,input=source,text=True,capture_output=True,timeout=15,check=False)
    if result.returncode:
        raise ValueError(f'Private check failed for {cmd[-1] if cmd[0:2]==("docker","inspect") else "database/host access"}')
    return result.stdout.strip()

def sql(statement):
    return run('docker','exec','-i',DB,'psql','-XqAt','-v','ON_ERROR_STOP=1','-U','postgres','-d','postgres',source=statement)

def http(path, headers=None, data=None):
    req=Request(origin+path,headers=headers or {},data=data)
    with opener.open(req,timeout=12) as rsp:
        return rsp.status,rsp.read(131072)

try:
    n=json.loads(run('docker','network','inspect',NET))[0]
    if n['Internal'] is not True or n['Labels'].get('com.docker.compose.project')!='isp_maram_restore_v1':
        raise ValueError('Target network is not the isolated ISP network.')
    c=json.loads(run('docker','inspect',AUTH))[0]
    db=json.loads(run('docker','inspect',DB))[0]
    for expected,obj in [('auth',c),('db',db)]:
        if (obj['Config']['Labels'].get('com.docker.compose.project')!='isp_maram_restore_v1'
            or obj['Config']['Labels'].get('com.docker.compose.service')!=expected
            or set(obj['NetworkSettings']['Networks'])!={NET}
            or any((obj['NetworkSettings'].get('Ports') or {}).values())):
            raise ValueError('This is not the sealed ISP restore stack.')
    ip=IPv4Address(c['NetworkSettings']['Networks'][NET]['IPAddress'])
    if not ip.is_private or not c['State']['Running']:
        raise ValueError('Auth is not running privately.')
    origin=f'http://{ip}:9999'
    if http('/health')[0]!=200:
        raise ValueError('Health check failed.')
    if sql("""select current_setting('cron.launch_active_jobs',true)='off'
        and not exists(select 1 from auth.users)
        and not exists(select 1 from public.profiles)
        and not exists(select 1 from public.router_commands)
        and not exists(select 1 from private.bootstrap_config)
        and to_regprocedure('extensions.crypt(text,text)') is not null;""")!='t':
        raise ValueError('First-owner initialization is only allowed on the fresh, idle stack.')
    keys=[line.split('=',1)[1].strip() for line in (BASE/'.env').read_text().splitlines()
          if line.startswith('SERVICE_ROLE_KEY=')]
    if len(keys)!=1 or not re.fullmatch(r'[A-Za-z0-9_.-]{40,2048}',keys[0]):
        raise ValueError('Private Auth service credential not available.')
    key=keys[0]
    part=key.split('.')[1]
    if json.loads(base64.urlsafe_b64decode(part+'='*(-len(part)%4))).get('role')!='service_role':
        raise ValueError('Unexpected Auth service credential role.')
    email=input('New ISP administrator email: ').strip().lower()
    username=(input('Username [sajjad]: ').strip() or 'sajjad').lower()
    if not re.fullmatch(r'[^@\s]+@[^@\s]+\.[^@\s]+',email) or not re.fullmatch(r'[a-z0-9._-]{3,32}',username):
        raise ValueError('Invalid email or username.')
    pin=getpass('New six-digit PIN (private stack only): ')
    if not re.fullmatch(r'[0-9]{6}',pin) or pin in {'000000','111111','123456','654321','112233'}:
        raise ValueError('Choose an unpredictable six-digit PIN.')
    if getpass('Repeat PIN: ')!=pin:
        raise ValueError('PIN did not match.')
    token=secrets.token_urlsafe(32)
    sql(f"""insert into private.bootstrap_config(singleton,initial_owner_token_hash,owner_claimed)
        values(true,extensions.crypt('{token}',extensions.gen_salt('bf')),false);""")
    try:
        payload=json.dumps({'email':email,'password':pin,'email_confirm':True,
            'user_metadata':{'username':username,'setup_token':token}}).encode()
        status,_=http('/admin/users',{'Authorization':'Bearer '+key,'Content-Type':'application/json'},payload)
        if status not in (200,201):
            raise ValueError('Auth did not confirm creation.')
    except (ValueError,HTTPError,URLError,TimeoutError):
        # A disconnected client could lose the response after commit.
        if sql(f"select count(*) from public.profiles where username='{username}' and role='OWNER';")!='1':
            sql(f"""delete from private.bootstrap_config where not owner_claimed and
                extensions.crypt('{token}',initial_owner_token_hash)=initial_owner_token_hash;""")
            raise ValueError('Private Auth rejected the owner creation; bootstrap token cleaned up.')
    if sql(f"""select count(*)=1 and exists (select 1 from private.bootstrap_config
        where owner_claimed and initial_owner_token_hash is null)
        from public.profiles where username='{username}' and role='OWNER';""")!='t':
        raise ValueError('Owner verification failed. Do not retry without checking the local database.')
    print('ISP_OWNER_READY: first owner created on the isolated stack. No access ports opened.')
except (ValueError,OSError,HTTPError,URLError,TimeoutError,subprocess.TimeoutExpired,KeyError,IndexError) as e:
    # Do not echo HTTP bodies, env values, email addresses, tokens or PINs.
    msg=str(e) if type(e) is ValueError and not isinstance(e,json.JSONDecodeError) else 'Private connectivity or configuration check failed.'
    print(msg,file=sys.stderr)
    sys.exit(1)
