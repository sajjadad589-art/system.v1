#!/usr/bin/env bash
# Source database backup only. Execute in your authenticated SSH session on Maram.
set -euo pipefail
umask 077
for tool in python3 curl sha256sum tar gpg docker; do
  command -v "$tool" >/dev/null || { echo "Missing tool: $tool"; exit 1; }
done
[ -t 0 ] || { echo 'Use an interactive SSH terminal.'; exit 1; }
tag=v3.5.0
sha=bde26c74b368a8f564e931fd2094c1549405ed62e047e42238eb8e38a9fa869c
image=supabase/postgres:17.6.1.136
base=/opt/isp-maram-restore-v1
[ -d "$base" ] || { echo 'Isolated target directory does not exist.'; exit 1; }
docker image inspect "$image" >/dev/null
tmp=$(mktemp -d /dev/shm/isp-source.XXXXXX)
bin=$(mktemp -d)
out=$(mktemp -d "$base/source-archive.XXXXXX")
trap 'rm -rf -- "$tmp" "$bin"' EXIT
mkdir -m 700 "$tmp/gnupg" "$tmp/home"
read -rsp 'Paste Session pooler address (from ISP Connect), then Enter: ' uri; printf '\n'
configured=$(python3 -c '
import re,sys
from urllib.parse import urlsplit
u=urlsplit(sys.stdin.read().strip())
assert u.scheme in ("postgresql","postgres")
assert re.fullmatch(r"aws-[0-9]+-[a-z0-9-]+\.pooler\.supabase\.com",u.hostname or "")
assert u.username=="postgres.varccsjoydhlfazaizqs" and u.port==5432 and u.path=="/postgres"
print(u.hostname)
' <<<"$uri") || { echo 'Not the Session pooler address for the verified ISP project.'; exit 1; }
unset uri
read -rsp 'Source Supabase database password, then Enter: ' source_password; printf '\n'
[ -n "$source_password" ] || { echo 'No database password entered.'; exit 1; }
python3 -c '
import sys
from pathlib import Path
pw=sys.stdin.read().rstrip("\n").replace("\\","\\\\").replace(":","\\:")
Path(sys.argv[1]).write_text(f"{sys.argv[2]}:5432:postgres:postgres.varccsjoydhlfazaizqs:{pw}\n")
' "$tmp/source.pgpass" "$configured" <<<"$source_password"
unset source_password
chmod 600 "$tmp/source.pgpass"
read -rsp 'Create a backup passphrase (at least 16 characters); keep it safe: ' lock; printf '\n'
read -rsp 'Repeat the backup passphrase: ' again; printf '\n'
[ "$lock" = "$again" ] && [ "${#lock}" -ge 16 ] || { echo 'Passphrases did not match or were too short.'; exit 1; }
unset again
curl -fLsS --max-time 120 "https://github.com/supabase/cli/releases/download/$tag/supabase_linux_amd64.tar.gz" -o "$bin/cli.tgz"
printf '%s  %s\n' "$sha" "$bin/cli.tgz" | sha256sum -c --status
tar -xzf "$bin/cli.tgz" -C "$bin" supabase
cd "$bin"
dummy="postgresql://postgres.varccsjoydhlfazaizqs:NOT_A_REAL_PASSWORD@$configured:5432/postgres"
for kind in roles schema data; do
    opts=()
    if [ "$kind" = roles ]; then opts+=(--role-only); fi
    if [ "$kind" = data ]; then opts+=(--data-only --use-copy); fi
    if ! HOME="$tmp/home" ./supabase db dump "--remote=$dummy" --dry-run "${opts[@]}" >"$tmp/$kind.raw" 2>"$tmp/cli.err"; then
        echo "Could not prepare the official $kind export."; exit 1
    fi
    sed '/^export PGPASSWORD="NOT_A_REAL_PASSWORD"$/d' "$tmp/$kind.raw" >"$tmp/$kind.run"
    grep -q '^pg_dump' "$tmp/$kind.run"
    ! grep -Eq '(^export PGPASSWORD=|NOT_A_REAL_PASSWORD)' "$tmp/$kind.run" || { echo 'Unsafe generated connection settings; no export attempted.'; exit 1; }
    echo "Exporting $kind to an encrypted file on Maram..."
    if ! docker run --rm --network bridge -i --entrypoint bash \
        -e PGSSLMODE=verify-full -e PGSSLROOTCERT=system -e PGCONNECT_TIMEOUT=12 \
        -e PGPASSFILE=/run/isp-source.pgpass -e 'PGOPTIONS=-c default_transaction_read_only=on' \
        -v "$tmp/source.pgpass:/run/isp-source.pgpass:ro" "$image" -s \
        <"$tmp/$kind.run" 2>"$tmp/export.err" \
        | gpg --homedir "$tmp/gnupg" --batch --pinentry-mode loopback --no-symkey-cache \
          --passphrase-fd 3 --symmetric --cipher-algo AES256 -o "$out/$kind.sql.gpg" 3<<<"$lock"; then
        if grep -qi 'password authentication failed' "$tmp/export.err"; then echo 'Database password rejected.'
        elif grep -Eqi 'SSL|certificate' "$tmp/export.err"; then echo 'Database TLS verification failed. Do not disable it.'
        else echo "Export of $kind failed; do not restore this archive."; fi
        exit 1
    fi
    gpg --homedir "$tmp/gnupg" --batch --pinentry-mode loopback --no-symkey-cache \
        --passphrase-fd 3 --decrypt "$out/$kind.sql.gpg" 3<<<"$lock" >/dev/null 2>"$tmp/gpg.err"
done
unset lock
(cd "$out"; sha256sum roles.sql.gpg schema.sql.gpg data.sql.gpg > SHA256SUMS)
touch "$out/COMPLETE"
printf 'ISP_BACKUP_READY: %s\n' "$out"
echo 'No data was restored, no jobs enabled, and the source was not modified.'
