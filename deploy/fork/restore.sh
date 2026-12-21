#!/usr/bin/env bash
# Restore a backup written by backup.sh. Stops the service, replaces the data
# directory contents and the database, then starts the service again.
#
#   restore.sh /var/backups/bambuddy/bambuddy-daily-20261217-033000.tar.gz
set -Eeuo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# shellcheck source=deploy/fork/lib.sh
. "$SCRIPT_DIR/lib.sh"
require_root

archive="${1:-}"
[ -f "$archive" ] || die "Usage: restore.sh <backup.tar.gz>"

work="$(mktemp -d)"
trap 'rm -rf "$work"' EXIT
tar --extract --gzip --file "$archive" -C "$work"

log "Taking a safety backup of the current state first"
"$SCRIPT_DIR/backup.sh" manual >/dev/null || warn "Safety backup failed; continuing"

systemctl stop "$SERVICE_NAME"
if [ -f "$work/meta/database.pgdump" ]; then
  database_url="$(grep -E '^DATABASE_URL=' "$INSTALL_DIR/.env" | cut -d= -f2-)"
  pg_restore --clean --if-exists --no-owner --dbname "${database_url/postgresql+asyncpg/postgresql}" "$work/meta/database.pgdump"
else
  [ -f "$work/meta/bambuddy.db" ] || die "Archive holds no database."
  rm -f "$DATA_DIR/bambuddy.db-wal" "$DATA_DIR/bambuddy.db-shm"
  install -o "$SERVICE_USER" -g "$SERVICE_USER" -m 640 "$work/meta/bambuddy.db" "$DATA_DIR/bambuddy.db"
fi
[ -d "$work/data" ] && cp -a "$work/data/." "$DATA_DIR/"
chown -R "$SERVICE_USER:$SERVICE_USER" "$DATA_DIR"
systemctl start "$SERVICE_NAME"
wait_healthy || die "Service did not become healthy after the restore; check: journalctl -u $SERVICE_NAME"
log "Restored $archive"
