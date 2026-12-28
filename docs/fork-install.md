# Installing the fork (native, systemd, LXC)

For a Windows PC see [fork-windows.md](fork-windows.md).

## Checklist

What the person with the server and the printer does, in order:

1. Create an LXC (Proxmox or similar): Debian 12 or 13, unprivileged, 2 GB
   RAM, 2 cores, 16 GB disk, a fixed IP on the printer's LAN. It needs
   outbound internet to github.com, pypi.org, registry.npmjs.org,
   deb.nodesource.com and cdn.sheetjs.com (the frontend build fetches one
   package from there).
2. In the LXC, as root, run the three install commands below (about
   10–15 minutes).
3. Open `http://<lxc-ip>:8000`, enable authentication and create the admin.
4. Prepare the P1S (LAN Only, Developer Mode, access code, serial, fixed IP,
   SD card, "Store sent files on external storage") and add it in Bambuddy.
5. Print something small and open Negocio → Impresiones 15 minutes after it
   ends: the print must appear with its grams and cost.
6. In Filamento enter the price of each roll (spool → Color y coste), in
   Ajustes the default filament and electricity prices, and check the rest in
   Negocio → Tarifas.
7. Back up the container (for example a Proxmox scheduled backup) so that
   `/var/backups/bambuddy` also lives outside it.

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

- From the app: Ajustes → Actualizaciones → "Actualizar el servidor" (deploys
  `main`). Same as `POST /api/v1/business/system/deploy` with
  `{"ref": "main"}` (admin, authentication on); `GET` on the same path shows
  the status and the last log.
- On the server: `deploy/fork/update.sh [branch-or-tag]`.

Each deploy takes a `predeploy` backup, checks out the ref from the fork,
installs dependencies, builds the frontend, restarts and waits for the health
check. On failure (including a service that does not come back healthy
within two minutes) it puts back the previous commit and database.

Rehearsed on 2026-12-22 against a simulated install (service user, venv,
bare fork remote, systemctl stand-in): a successful deploy, a ref that does
not exist, a failing frontend build and a version that crashes on start. Each
failure left the previous version running with its data restored. Not
rehearsed: the real systemd units and upstream's installer, which need the
LXC.

## Backups

- `deploy/fork/backup.sh [daily|predeploy|manual]` writes
  `/var/backups/bambuddy/bambuddy-<kind>-<timestamp>.tar.gz`: a consistent
  SQLite copy (or `pg_dump` with `DATABASE_URL`), the data directory, `.env`
  and the deployed commit.
- Kept: 14 daily, 8 weekly (Sunday), 10 predeploy; manual ones are kept.
- Restore: `deploy/fork/restore.sh <archive>` (takes a safety backup first).
- Copy `/var/backups/bambuddy` off the LXC too, for example with a Proxmox
  backup of the container.
