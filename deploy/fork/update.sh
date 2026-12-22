#!/usr/bin/env bash
# Deploy a branch or tag of the fork onto this host.
#
#   update.sh [ref]          deploy a ref (default: main)
#   update.sh --from-request deploy what the web endpoint asked for
#                            (run by bambuddy-fork-deploy.service)
#
# Steps: backup, fetch from the fork, check out the ref, install Python
# dependencies, build the frontend, restart, health check. On any failure the
# previous commit and the pre-deploy database backup are put back.
set -Eeuo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"

# The checkout below rewrites this very file. Bash reads scripts as it runs
# them, so run from a private copy of deploy/fork/ instead.
if [ -z "${FORK_DEPLOY_COPY:-}" ]; then
  copy="$(mktemp -d /tmp/bambuddy-fork-deploy.XXXXXX)"
  cp -a "$SCRIPT_DIR/." "$copy/"
  FORK_DEPLOY_COPY="$copy" exec "$copy/update.sh" "$@"
fi
trap 'rm -rf "$FORK_DEPLOY_COPY"' EXIT
# shellcheck source=deploy/fork/lib.sh
. "$SCRIPT_DIR/lib.sh"
require_root

ref="main"
requested_by="console"
from_request=0
if [ "${1:-}" = "--from-request" ]; then
  from_request=1
  request="$DEPLOY_DIR/request.json"
  [ -f "$request" ] || die "No deploy request at $request"
  ref="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1]))["ref"])' "$request")"
  requested_by="$(python3 -I -c 'import json,sys; print(json.load(open(sys.argv[1])).get("requested_by") or "api")' "$request")"
  # Remove the trigger first, or the path unit would start us again.
  rm -f "$request"
elif [ -n "${1:-}" ]; then
  ref="$1"
fi
valid_ref "$ref" || die "Invalid branch or tag name: $ref"

mkdir -p "$DEPLOY_DIR"
chown "$SERVICE_USER:$SERVICE_USER" "$DEPLOY_DIR"
if [ "$from_request" -eq 1 ]; then
  exec > >(tee "$DEPLOY_DIR/last.log") 2>&1
fi

started_at="$(date -Is)"
write_status() {
  local state="$1" message="$2" commit
  commit="$(git -C "$INSTALL_DIR" rev-parse --short HEAD 2>/dev/null || echo unknown)"
  python3 -I - "$DEPLOY_DIR/status.json" "$state" "$message" "$ref" "$requested_by" "$started_at" "$commit" <<'PY'
import json, sys, datetime
path, state, message, ref, by, started, commit = sys.argv[1:8]
json.dump({"state": state, "message": message, "ref": ref, "requested_by": by,
           "started_at": started, "finished_at": None if state == "running" else
           datetime.datetime.now(datetime.timezone.utc).isoformat(), "commit": commit},
          open(path, "w"))
PY
  chown "$SERVICE_USER:$SERVICE_USER" "$DEPLOY_DIR/status.json"
}

old_commit=""
backup_file=""
code_changed=0
rollback() {
  local exit_code="$1"
  trap - ERR
  warn "Deploy of $ref failed (exit $exit_code)"
  if [ "$code_changed" -eq 1 ] && [ -n "$old_commit" ]; then
    warn "Rolling back to $old_commit"
    systemctl stop "$SERVICE_NAME" || true
    as_service_user git -C "$INSTALL_DIR" checkout --quiet --force --detach "$old_commit" || warn "Code rollback failed"
    as_service_user "$INSTALL_DIR/venv/bin/pip" install --quiet -r "$INSTALL_DIR/requirements.lock" || warn "pip rollback failed"
    if command -v npm >/dev/null; then
      (cd "$INSTALL_DIR/frontend" && as_service_user npm ci --silent && as_service_user npm run build --silent) ||
        warn "Frontend rollback build failed"
    fi
    if [ -n "$backup_file" ]; then
      "$SCRIPT_DIR/restore.sh" "$backup_file" || warn "Database restore failed; restore $backup_file by hand"
    else
      systemctl start "$SERVICE_NAME" || true
    fi
  fi
  write_status failed "Deploy failed with exit code $exit_code; rolled back to ${old_commit:0:12}"
  exit "$exit_code"
}
trap 'rollback $?' ERR

write_status running "Deploying $ref"
log "Deploying $ref (requested by $requested_by)"

cd "$INSTALL_DIR"
old_commit="$(as_service_user git rev-parse HEAD)"

backup_file="$("$SCRIPT_DIR/backup.sh" predeploy | tail -n 1)"

as_service_user git remote set-url origin "$FORK_REPO_URL"
as_service_user git fetch --quiet --prune --tags origin
if as_service_user git rev-parse --verify --quiet "refs/tags/$ref^{commit}" >/dev/null; then
  target="refs/tags/$ref"
elif as_service_user git rev-parse --verify --quiet "refs/remotes/origin/$ref^{commit}" >/dev/null; then
  target="refs/remotes/origin/$ref"
else
  warn "Ref not found on the fork: $ref"
  rollback 1
fi
new_commit="$(as_service_user git rev-parse "$target^{commit}")"
log "Target $target = $new_commit (current $old_commit)"

code_changed=1
as_service_user git checkout --quiet --force --detach "$new_commit"

log "Installing Python dependencies"
as_service_user "$INSTALL_DIR/venv/bin/pip" install --quiet -r requirements.lock

if command -v npm >/dev/null; then
  log "Building frontend"
  (cd frontend && as_service_user npm ci --silent && as_service_user npm run build --silent)
else
  warn "npm not found: using the static/ files from the repository"
fi

ensure_env_line FORK_BLOCK_UPSTREAM_UPDATER true

log "Restarting $SERVICE_NAME"
systemctl daemon-reload
systemctl restart "$SERVICE_NAME"
if ! wait_healthy; then
  # die would exit without the ERR trap, leaving the broken version running.
  warn "Service did not become healthy at $HEALTH_URL"
  rollback 1
fi

write_status success "Deployed $ref at ${new_commit:0:12}"
log "Deployed $ref at $new_commit"
