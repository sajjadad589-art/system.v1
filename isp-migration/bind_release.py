"""Prepare original ISP files for a new API. Does not deploy, export, or run legacy JS."""
import argparse
import base64
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from urllib.parse import urlsplit

ORIGINAL_ORIGIN='https://varccsjoydhlfazaizqs.supabase.co'
ORIGINAL_INDEX_BLOB='0cbea8d0af8df3a5ac76a3a677f064f8b3ab6305'
TEXT={'.html','.json','.js','.webmanifest','.css','.svg','.txt'}
BINARY={'.png','.ico','.jpg','.jpeg','.webp','.gif','.woff2','.woff'}

def blob_sha(data):
    return hashlib.sha1(b'blob '+str(len(data)).encode()+b'\0'+data).hexdigest()

def check_config(origin,key):
    u=urlsplit(origin)
    if (u.scheme!='https' or not re.fullmatch(r'[a-z0-9-]+(?:\.[a-z0-9-]+)+',u.netloc)
        or u.netloc.endswith('.supabase.co') or origin!=f'https://{u.netloc}'):
        raise ValueError('Use an exact, non-Supabase-hosted HTTPS origin; no slash, path or port')
    if re.fullmatch(r'sb_publishable_[A-Za-z0-9_-]{16,100}',key):
        return
    if re.fullmatch(r'[A-Za-z0-9_-]{8,512}\.[A-Za-z0-9_-]{8,512}\.[A-Za-z0-9_-]{20,512}',key):
        try:
            part=key.split('.')[1]
            if json.loads(base64.urlsafe_b64decode(part+'='*(-len(part)%4))).get('role')=='anon':
                return
        except (ValueError,UnicodeError,AttributeError):
            pass
    raise ValueError('Only an anon or publishable browser key is permitted')

def build(source,dest,origin,key,expected_blob=ORIGINAL_INDEX_BLOB):
    check_config(origin,key)
    source=source.resolve()
    if dest.exists() or dest.is_symlink() or dest.resolve().is_relative_to(source):
        raise ValueError('Create output in a new directory outside the old ISP files')
    raw=(source/'index.html').read_bytes()
    if blob_sha(raw)!=expected_blob:
        raise ValueError('Wrong ISP release; use the pinned production commit')
    match=re.search(rb"\bconst\s+SUPABASE_KEY\s*=\s*['\"](sb_publishable_[A-Za-z0-9_-]+)['\"]",raw)
    if not match or ORIGINAL_ORIGIN.encode() not in raw:
        raise ValueError('Expected original API configuration was not found')
    old_key=match[1]
    assembled=[]
    for f in sorted(source.rglob('*')):
        rel=f.relative_to(source)
        if f.is_symlink() or any(part.startswith('.') for part in rel.parts) or not f.is_file():
            continue
        suffix=f.suffix.lower()
        if suffix not in TEXT|BINARY:
            continue
        data=f.read_bytes()
        if suffix in TEXT:
            data=data.replace(ORIGINAL_ORIGIN.encode(),origin.encode()).replace(old_key,key.encode())
            if b'varccsjoydhlfazaizqs.supabase.co' in data:
                raise ValueError('Old managed ISP origin is still referenced')
        assembled.append((rel,data))
    if not assembled:
        raise ValueError('No original release files found')
    dest.mkdir(parents=True)
    try:
        for rel,data in assembled:
            f=dest/rel
            f.parent.mkdir(parents=True,exist_ok=True)
            f.write_bytes(data)
    except BaseException:
        shutil.rmtree(dest)
        raise
    print(f'Prepared {len(assembled)} original files. No deployment or source data transfer.')

if __name__=='__main__':
    cli=argparse.ArgumentParser()
    cli.add_argument('source',type=Path)
    cli.add_argument('output',type=Path)
    cli.add_argument('--api-origin',required=True)
    args=cli.parse_args()
    build(args.source,args.output,args.api_origin,os.environ.get('ISP_PUBLIC_ANON_KEY',''))
