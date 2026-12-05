#!/usr/bin/env bash
# Fresh sealed restore target. No source access, public ports or production changes.
set -euo pipefail
umask 077
tag=self-hosted/v0.8.6
commit=d65dacdb74d173f73839c98c09d74ddcc88a6502
project=isp_maram_restore_v1
dest=/opt/isp-maram-restore-v1
for cmd in git python3 openssl docker; do command -v "$cmd" >/dev/null; done
docker compose version >/dev/null
test ! -e "$dest" && test ! -L "$dest" || { echo "Target already exists. Nothing changed."; exit 1; }
test -z "$(docker ps -aq --filter "label=com.docker.compose.project=$project")" || { echo "Compose project already exists. Nothing changed."; exit 1; }
tmp=$(mktemp -d /opt/isp-maram-setup.XXXXXX)
trap 'rm -rf -- "$tmp"' EXIT
git -c advice.detachedHead=false clone -q --depth 1 --filter=blob:none --sparse --branch "$tag" https://github.com/supabase/supabase.git "$tmp/upstream"
cd "$tmp/upstream"
test "$(git rev-parse HEAD)" = "$commit"
git sparse-checkout set docker
mkdir "$tmp/stack"
cp -a docker/. "$tmp/stack/"
cd "$tmp/stack"
cp .env.example .env
chmod 600 .env
sh utils/generate-keys.sh --update-env >/dev/null
python3 - <<'PY'
from pathlib import Path
import re
f=Path('docker-compose.yml')
s=f.read_text()
s,count=re.subn(r'(?m)^    ports:\n(?:^      - .*\n)+','',s)
assert count==2
s,count=re.subn(r'(?m)^    container_name: .*\n','',s)
assert count==11
assert not re.search(r'(?m)^networks:',s)
old='        "log_min_messages=fatal" # prevents Realtime polling queries from appearing in logs'
assert s.count(old)==1
s=s.replace(old,'        "log_min_messages=fatal",\n        "-c",\n        "cron.launch_active_jobs=off"')
s+='\nnetworks:\n  default:\n    internal: true\n'
f.write_text(s)
env=Path('.env').read_text()
for key in ('POSTGRES_PASSWORD','JWT_SECRET','DASHBOARD_PASSWORD','ANON_KEY','SERVICE_ROLE_KEY'):
    v=re.search(r'(?m)^'+key+r'=(.+)$',env)
    assert v and len(v[1])>=24, 'required private setup value absent'
PY
compose() { docker compose -p "$project" --env-file .env -f docker-compose.yml "$@"; }
compose config --format json | python3 -c '
import json,sys
c=json.load(sys.stdin)
assert c["name"]=="isp_maram_restore_v1"
assert c["networks"]["default"]["internal"] is True
assert not any(v.get("ports") or v.get("container_name") or v.get("network_mode") for v in c["services"].values())
assert c["services"]["db"]["image"]=="supabase/postgres:17.6.1.136"
assert "cron.launch_active_jobs=off" in c["services"]["db"]["command"]
'
cd /opt
test ! -e "$dest" && test ! -L "$dest"
mv -T -- "$tmp/stack" "$dest"
cd "$dest"
compose up -d --wait --wait-timeout 150 db
ok=$(compose exec -T db psql -XqAt -v ON_ERROR_STOP=1 -U postgres -d postgres \
    -c "select current_setting('server_version_num')::int / 10000 = 17 and current_setting('cron.launch_active_jobs',true) = 'off';")
if [ "$ok" != t ]; then
    compose stop db
    echo "Readiness check failed. The isolated database was stopped."
    exit 1
fi
echo "ISP_RESTORE_READY: PostgreSQL 17 on an isolated network, no public ports, jobs OFF."
echo "No source data was read or restored."
