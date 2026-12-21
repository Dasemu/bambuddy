# Installing the fork (native, systemd, LXC)

No Docker. Tested target: an unprivileged LXC with **Debian 13**; Debian 12,
Ubuntu 22.04 and Ubuntu 24.04 are accepted too. Debian 11 is not: its Python
3.9 is older than the 3.11 Bambuddy needs.

## Install

```bash
apt-get update && apt-get install -y git
git clone https://github.com/Dasemu/bambuddy.git /root/bambuddy-src
/root/bambuddy-src/deploy/fork/install.sh --port 8000 --tz Europe/Madrid
```

This runs upstream's `install/install.sh` (packages, Node 22 for the build,
the `bambuddy` user, `/opt/bambuddy`, `bambuddy.service`), switches the
checkout to the fork, and installs:

| Unit | Purpose |
| --- | --- |
| `bambuddy.service` | The web app, port 8000 (upstream unit) |
| `bambuddy-fork-deploy.path` / `.service` | Runs `deploy/fork/update.sh` when the deploy endpoint asks |
| `bambuddy-fork-backup.timer` / `.service` | Daily backup at 03:30 |

Settings for the scripts are in `/etc/default/bambuddy-fork`.

Then open `http://<lxc-ip>:8000`, **enable authentication and create the
admin account** (the deploy endpoint refuses to work without it), and set
the currency to EUR in the settings.

## Printer (Bambu Lab P1S)

1. On the printer: Settings → Network → enable **LAN Only** mode, then
   **Developer Mode**. Since the 2025 firmware, P1-series printers only
   accept third-party control in Developer Mode; cloud features and the
   Bambu Handy app stop working.
2. Note the printer's IP, **Access Code** and serial number.
3. Give the printer a fixed IP (DHCP reservation).
4. In the slicer, enable "Store sent files on external storage" so Bambuddy
   can read the 3MF (grams per filament) from the SD card.
5. In Bambuddy, add the printer with IP, access code and serial.

Network: the LXC must reach the printer on TCP 8883 (MQTT over TLS), 990
(FTPS) and 6000 (P1S camera). Only port 8000 needs to be reachable from
your LAN or reverse proxy; nothing has to be exposed to the internet.

## Deploying a new version

- From the app: `POST /api/v1/business/system/deploy` with
  `{"ref": "main"}` (admin, authentication on). `GET` on the same path shows
  the status and the last log. A button follows in phase 2.
- On the server: `deploy/fork/update.sh [branch-or-tag]`.

Each deploy takes a `predeploy` backup, checks out the ref from the fork,
installs dependencies, builds the frontend, restarts and waits for the health
check. On failure it puts back the previous commit and database.

## Backups

- `deploy/fork/backup.sh [daily|predeploy|manual]` writes
  `/var/backups/bambuddy/bambuddy-<kind>-<timestamp>.tar.gz`: a consistent
  SQLite copy (or `pg_dump` with `DATABASE_URL`), the data directory, `.env`
  and the deployed commit.
- Kept: 14 daily, 8 weekly (Sunday), 10 predeploy; manual ones are kept.
- Restore: `deploy/fork/restore.sh <archive>` (takes a safety backup first).
- Copy `/var/backups/bambuddy` off the LXC too, for example with a Proxmox
  backup of the container.
