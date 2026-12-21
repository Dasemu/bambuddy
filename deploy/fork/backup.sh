#!/usr/bin/env bash
# Back up the Bambuddy database and data directory.
#
#   backup.sh [daily|predeploy|manual]
#
# SQLite is copied with the online backup API, so the service keeps running.
# PostgreSQL (DATABASE_URL in .env) is dumped with pg_dump. Retention:
# 14 daily (plus 8 Sunday copies kept as weekly), 10 predeploy, manual kept.
# Prints the path of the archive it wrote on the last line of stdout.
set -Eeuo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=deploy/fork/lib.sh
. "$SCRIPT_DIR/lib.sh"
require_root

kind="${1:-manual}"
case "$kind" in daily | predeploy | manual) ;; *) die "Unknown backup kind: $kind" ;; esac
if [ "$kind" = daily ] && [ "$(date +%u)" = 7 ]; then kind=weekly; fi

mkdir -p "$BACKUP_DIR"
chmod 700 "$BACKUP_DIR"
stamp="$(date +%Y%m%d-%H%M%S)"
work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
meta="$work/meta"
mkdir -p "$meta"

database_url="$(grep -E '^DATABASE_URL=' "$INSTALL_DIR/.env" 2>/dev/null | cut -d= -f2- || true)"
if [ -n "$database_url" ]; then
  command -v pg_dump >/dev/null || die "DATABASE_URL is set but pg_dump is not installed."
  pg_url="${database_url/postgresql+asyncpg/postgresql}"
  pg_dump --format=custom --file "$meta/database.pgdump" "$pg_url"
else
  db="$DATA_DIR/bambuddy.db"
  [ -f "$db" ] || die "Database not found: $db"
  "$INSTALL_DIR/venv/bin/python3" -I - "$db" "$meta/bambuddy.db" <<'PY'
import sqlite3
import sys

src = sqlite3.connect(f"file:{sys.argv[1]}?mode=ro", uri=True)
dst = sqlite3.connect(sys.argv[2])
with dst:
    src.backup(dst)
dst.close()
src.close()
PY
fi

git -C "$INSTALL_DIR" rev-parse HEAD >"$meta/commit.txt" 2>/dev/null || true
cp -a "$INSTALL_DIR/.env" "$meta/env" 2>/dev/null || true

# Layout: data/ = the data directory without the live database files,
# meta/ = database snapshot, deployed commit and .env.
data_parent="$(dirname "$DATA_DIR")"
data_name="$(basename "$DATA_DIR")"
archive="$BACKUP_DIR/bambuddy-$kind-$stamp.tar.gz"
tar --create --gzip --file "$archive" \
  --exclude="$data_name/bambuddy.db" --exclude="$data_name/bambuddy.db-wal" \
  --exclude="$data_name/bambuddy.db-shm" --exclude="$data_name/fork-deploy" \
  --transform "s,^$data_name,data," \
  -C "$data_parent" "$data_name" \
  -C "$work" meta
chmod 600 "$archive"

prune() {
  local pattern="$1" keep="$2"
  find "$BACKUP_DIR" -maxdepth 1 -type f -name "$pattern" -printf '%T@ %p\n' |
    sort -rn | tail -n +"$((keep + 1))" | cut -d' ' -f2- | xargs -r rm -f --
}
prune 'bambuddy-daily-*.tar.gz' 14
prune 'bambuddy-weekly-*.tar.gz' 8
prune 'bambuddy-predeploy-*.tar.gz' 10

log "Backup written: $archive"
echo "$archive"
