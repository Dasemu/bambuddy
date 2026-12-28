# Installing the fork on Windows

The fork has its own Windows installer, built from this repository by
`.github/workflows/fork-windows-installer.yml` and published as a GitHub
release of the fork. It is upstream's installer (`installers/windows/`) with
the fork's code inside: Python 3.13, the frontend, ffmpeg and a `Bambuddy`
Windows service on port 8000. Data lives in `C:\ProgramData\Bambuddy\`, the
program in `C:\Program Files\Bambuddy\`.

For the Linux (LXC, systemd) install see [fork-install.md](fork-install.md).

**Never run upstream's `bambuddy-windows-x64-setup.exe`** on this PC. It has
the same AppId and installs plain upstream over the fork: the data stays, the
business module goes until the fork's installer is run again.

## Checklist

1. A Windows 10 or 11 (64-bit) PC that stays on, on the printer's LAN, with a
   fixed IP (a DHCP reservation in the router is enough). Turn off sleep in
   Settings → System → Power: while it sleeps Bambuddy does not follow prints.
2. Download `bambuddy-fork-<version>-windows-x64-setup.exe` from the latest
   release at <https://github.com/Dasemu/bambuddy/releases/latest> and run it.
   It is not code-signed, so SmartScreen asks once: "More info" → "Run anyway".
   Keep the firewall rule ticked if other devices (a phone) will open it.
3. Open `http://localhost:8000` (or `http://<pc-ip>:8000` from another
   device), enable authentication in Settings and create the admin. The
   update button needs authentication on.
4. Settings → Copia de seguridad → **Copias de seguridad programadas**: turn
   on a daily backup, and point it at another disk or a NAS if you have one.
5. Prepare the P1S and add it, as in
   [fork-install.md → Printer](fork-install.md#printer-bambu-lab-p1s).
6. Print something small and open Negocio → Impresiones 15 minutes after it
   ends: the print must appear with its grams and cost.
7. In Filamento enter the price of each roll (spool → Color y coste), in
   Ajustes the default filament and electricity prices, and check the rest in
   Negocio → Tarifas.

## Updating

Ajustes → Actualizaciones → **Actualizar el servidor** installs the latest full
release of the fork (prereleases are skipped). The card shows the installed
version and the log of the last update. Behind the button:

1. The service writes `request.json` to `C:\ProgramData\Bambuddy\data\fork-deploy\`
   and starts the `BambuddyForkUpdate` scheduled task
   (`backend/app/business/windows/start-update.ps1`). A task, because the
   update stops the service, and NSSM kills the service's child processes.
2. The task runs `backend/app/business/windows/update.ps1` as SYSTEM:
   - finds the release and downloads its installer, checking the `.sha256`
     published next to it;
   - makes sure the installer of the installed version is at hand (downloads
     it from its release if needed), to be able to go back;
   - stops the service, copies `bambuddy.db` (and `-wal`/`-shm`), runs the
     new installer silently and waits for `/health` and the new version;
   - if that fails: reinstalls the previous version, puts the database copy
     back and starts the service again.
3. Installers and database copies (last 5) go to `C:\ProgramData\BambuddyFork\`,
   which only SYSTEM and administrators can write. `status.json` and
   `last.log` stay in the deploy directory for the web page.

Nothing updates by itself. Updating by hand is the same as installing: run a
newer installer over the old one; the data is kept.

### Making a release

Every push to `main` publishes one: merges, the weekly upstream sync and
direct pushes alike. The workflow builds on GitHub's Windows runner (about 15
minutes), tags the commit `fork-<APP_VERSION>-<n>` with the next free `n`
(for example `fork-1.4.0-2`) and publishes the release with the installer and
its `.sha256`. Runs on `main` go one at a time, so numbers never clash.

To release a specific tag by hand: **Actions → Fork Windows installer → Run
workflow** with that tag, push a `fork-*` tag, or publish a release with a new
`fork-*` tag in the web UI.

A tag with `-test` or `-rc` in it is published as a prerelease, which the
button ignores (install it by hand to try it). A run with no tag only uploads
the installer as a build artifact.

Upstream's own `windows-installer.yml` only runs on `v*` tags, which the fork
never pushes.

## Backups and restore

- Daily: upstream's scheduled backup (checklist step 4) makes a ZIP of the
  database and all data. Restore it in Settings → Copia de seguridad →
  Restaurar.
- Before each update: the database copy in
  `C:\ProgramData\BambuddyFork\backups\pre-update-<date>\`. To put one back by
  hand, in an administrator PowerShell:

  ```powershell
  Stop-Service Bambuddy
  Copy-Item C:\ProgramData\BambuddyFork\backups\pre-update-<date>\* C:\ProgramData\Bambuddy\data\ -Force
  Start-Service Bambuddy
  ```

  Delete `bambuddy.db-wal` and `bambuddy.db-shm` in the data directory first
  if the copy has none.

## Troubleshooting

- Service logs: `C:\ProgramData\Bambuddy\logs\`.
- Update log: Ajustes → Actualizaciones, or
  `C:\ProgramData\Bambuddy\data\fork-deploy\last.log`; the installer's own
  log is `C:\ProgramData\BambuddyFork\installer.log`.
- "Could not start the Windows updater": the service must run as LocalSystem
  (the installer's default) to register the scheduled task.
- "The installed version is unknown": the running build was not made by the
  fork workflow (no `build_info.json`). Install a fork release by hand once.
