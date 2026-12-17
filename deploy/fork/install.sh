#!/usr/bin/env bash
# Install this fork natively (no Docker) on Debian 12/13 or Ubuntu 22.04/24.04,
# for example inside an LXC container. Run as root from a checkout of the fork:
#
#   git clone https://github.com/Dasemu/bambuddy.git /root/bambuddy-src
#   /root/bambuddy-src/deploy/fork/install.sh [--port 8000] [--path /opt/bambuddy]
#
# 1. Runs upstream's install/install.sh, which installs packages (Python, Node
#    22, ffmpeg), creates the service user, the venv and bambuddy.service.
#    It clones upstream; step 2 switches the checkout to the fork.
# 2. Points origin at the fork, adds the upstream remote, deploys fork main.
# 3. Installs the fork's systemd units: deploy request watcher and daily backup.
set -Eeuo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_DIR="$(cd "$SCRIPT_DIR/../.." && pwd)"

INSTALL_DIR="/opt/bambuddy"
PORT="8000"
TZ_NAME="Europe/Madrid"
while [ $# -gt 0 ]; do
  case "$1" in
    --path) INSTALL_DIR="$2"; shift 2 ;;
    --port) PORT="$2"; shift 2 ;;
    --tz) TZ_NAME="$2"; shift 2 ;;
    *) echo "Unknown option: $1" >&2; exit 1 ;;
  esac
done

[ "$(id -u)" -eq 0 ] || { echo "Run as root." >&2; exit 1; }
. /etc/os-release
case "$ID:$VERSION_ID" in
  debian:12 | debian:13 | ubuntu:22.04 | ubuntu:24.04) ;;
  *) echo "Unsupported system $PRETTY_NAME; use Debian 12/13 or Ubuntu 22.04/24.04." >&2; exit 1 ;;
esac

apt-get update -qq
apt-get install -y -qq curl git ca-certificates >/dev/null

cat >/etc/default/bambuddy-fork <<CONF
INSTALL_DIR=$INSTALL_DIR
SERVICE_NAME=bambuddy
SERVICE_USER=bambuddy
DATA_DIR=$INSTALL_DIR/data
BACKUP_DIR=/var/backups/bambuddy
PORT=$PORT
FORK_REPO_URL=https://github.com/Dasemu/bambuddy.git
UPSTREAM_REPO_URL=https://github.com/maziggy/bambuddy.git
CONF
# shellcheck source=deploy/fork/lib.sh
. "$SCRIPT_DIR/lib.sh"

log "Step 1/3: upstream installer"
bash "$SRC_DIR/install/install.sh" --yes --path "$INSTALL_DIR" --port "$PORT" --tz "$TZ_NAME"

log "Step 2/3: switch the checkout to the fork"
as_service_user git -C "$INSTALL_DIR" remote set-url origin "$FORK_REPO_URL"
as_service_user git -C "$INSTALL_DIR" remote add upstream "$UPSTREAM_REPO_URL" 2>/dev/null ||
  as_service_user git -C "$INSTALL_DIR" remote set-url upstream "$UPSTREAM_REPO_URL"
ensure_env_line FORK_BLOCK_UPSTREAM_UPDATER true
mkdir -p "$DEPLOY_DIR"
chown "$SERVICE_USER:$SERVICE_USER" "$DEPLOY_DIR"
"$SRC_DIR/deploy/fork/update.sh" main

log "Step 3/3: fork systemd units"
for unit in bambuddy-fork-deploy.path bambuddy-fork-deploy.service bambuddy-fork-backup.service bambuddy-fork-backup.timer; do
  sed -e "s|INSTALL_PATH|$INSTALL_DIR|g" -e "s|DATA_DIR|$DATA_DIR|g" \
    "$INSTALL_DIR/deploy/fork/systemd/$unit" >"/etc/systemd/system/$unit"
done
systemctl daemon-reload
systemctl enable --now bambuddy-fork-deploy.path bambuddy-fork-backup.timer

log "Done. Open http://<lxc-ip>:$PORT, create the admin account, then add the P1S"
log "(LAN-only + Developer Mode, IP, access code, serial). See docs/fork-install.md."
