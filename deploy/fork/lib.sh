#!/usr/bin/env bash
# Shared helpers for the fork's deploy scripts. Sourced, not run.
# Settings come from /etc/default/bambuddy-fork (written by install.sh);
# every value below can also be overridden from the environment.

# shellcheck disable=SC1091
[ -r /etc/default/bambuddy-fork ] && . /etc/default/bambuddy-fork

INSTALL_DIR="${INSTALL_DIR:-/opt/bambuddy}"
SERVICE_NAME="${SERVICE_NAME:-bambuddy}"
SERVICE_USER="${SERVICE_USER:-bambuddy}"
DATA_DIR="${DATA_DIR:-$INSTALL_DIR/data}"
BACKUP_DIR="${BACKUP_DIR:-/var/backups/bambuddy}"
PORT="${PORT:-8000}"
FORK_REPO_URL="${FORK_REPO_URL:-https://github.com/Dasemu/bambuddy.git}"
UPSTREAM_REPO_URL="${UPSTREAM_REPO_URL:-https://github.com/maziggy/bambuddy.git}"
DEPLOY_DIR="${FORK_DEPLOY_DIR:-$DATA_DIR/fork-deploy}"
HEALTH_URL="${HEALTH_URL:-http://127.0.0.1:$PORT/api/v1/updates/version}"

log() { printf '[bambuddy-fork] %s %s\n' "$(date '+%F %T')" "$*"; }
warn() { printf '[bambuddy-fork] %s WARNING: %s\n' "$(date '+%F %T')" "$*" >&2; }
die() {
  printf '[bambuddy-fork] %s ERROR: %s\n' "$(date '+%F %T')" "$*" >&2
  exit 1
}

require_root() { [ "${EUID:-$(id -u)}" -eq 0 ] || die "Run as root."; }

# Run a command as the service user inside the install dir (git refuses
# repositories owned by another user, and build output must stay theirs).
as_service_user() { runuser -u "$SERVICE_USER" -- "$@"; }

# Same rule as backend/app/business/deploy.py: branch or tag names only.
valid_ref() {
  local ref="$1"
  [[ "$ref" =~ ^[A-Za-z0-9._/-]{1,100}$ ]] || return 1
  [[ "$ref" != -* && "$ref" != *..* && "$ref" != */ && "$ref" != *.lock ]]
}

# Make sure a KEY=VALUE line is present in the service .env.
ensure_env_line() {
  local key="$1" value="$2" env_file="$INSTALL_DIR/.env"
  touch "$env_file"
  if grep -q "^${key}=" "$env_file"; then
    sed -i "s|^${key}=.*|${key}=${value}|" "$env_file"
  else
    printf '%s=%s\n' "$key" "$value" >>"$env_file"
  fi
  chown "$SERVICE_USER:$SERVICE_USER" "$env_file"
  chmod 600 "$env_file"
}

wait_healthy() {
  local tries="${1:-60}"
  for _ in $(seq "$tries"); do
    if curl --silent --fail --max-time 3 "$HEALTH_URL" >/dev/null 2>&1; then
      return 0
    fi
    sleep 2
  done
  return 1
}
