# Lessons learned

Short notes on things that were not obvious. Newest first.

## 2026-12-22: Windows installer

- Upstream ships a Windows installer (Inno Setup + NSSM, `installers/windows/`)
  that copies the source without `.git`, so the git updater is off there and
  upstream's update check links upstream's `.exe`, which would replace the
  fork. The fork builds the same installer from its own repo instead.
- An updater started by the service cannot be its child: NSSM kills the
  service's process tree on stop, and the installer stops the service. It runs
  as a scheduled task.
- `C:\ProgramData\Bambuddy` is writable by every local user (the installer
  grants users-modify), so anything that SYSTEM executes, such as the
  downloaded installer, lives in a SYSTEM/Administrators-only directory.
- Built-in Windows account names are translated (Administradores); ACLs use
  SIDs.
- In PowerShell, `Write-Output` inside a function becomes part of its return
  value; log with `Write-Host`. Windows PowerShell 5.1 writes a BOM with
  `-Encoding UTF8`, so files read by Python are written with .NET
  `UTF8Encoding($false)` and read with `utf-8-sig`.

## 2026-12-22: sales, dashboard, deploy rehearsal

- In `update.sh`, `die` exits without firing the ERR trap, so a failed health
  check used to leave the new, broken version running. Failures after the
  checkout must call `rollback` directly.
- A deploy rehearsal without systemd works with a `systemctl` stand-in on
  PATH that starts uvicorn as the service user, plus a bare clone as the fork
  remote (`FORK_REPO_URL` accepts a path). In the cloud sandbox the service
  user can't read root's CA bundle: copy it and repoint the `*_CA_*` / `SSL_*`
  variables.
- Stored times are naive UTC; months on the dashboard and times in CSV use
  `FORK_TIMEZONE`, else `TZ` (upstream's unit sets it), else Europe/Madrid.
- Spanish spreadsheets expect `;` and a decimal comma: the CSV default is
  that style with a UTF-8 BOM, `style=standard` gives plain CSV.
- The full backend suite with upstream's `-n 30` runs out of memory in the
  cloud container; `-n 6` takes ~18 minutes.

## 2026-12-21: screens

- i18next's store exists only after `init()`, so the module registers its
  namespace by importing upstream's `i18n/index.ts`, not bare `i18next`.
- Upstream's locale backend ignores the namespace it is asked for. Bundles the
  module adds with `addResourceBundle` (es, en) are never fetched; another
  language falls back to the English bundle.
- Adding `es` keys to upstream's `translation` namespace before Spanish loads
  would stop the backend from ever loading upstream's Spanish file. The module
  keeps its own namespace for that reason too.
- Upstream tests list the whole sidebar order; a vitest setup file mocks the
  module's nav entry away instead of editing those tests.
- Product photos are behind admin auth, so `<img src>` can't load them; they
  are fetched with the token and shown through an object URL.
- `npm ci` needs `cdn.sheetjs.com` (xlsx). In a sandbox that blocks it,
  install with xlsx from npm (`xlsx@0.18.5`, `--no-save`) and restore the
  lockfile; never commit that change.

## 2026-12-21: cost core

- `PlainSerializer` also runs in `model_dump()` unless `when_used="json"`;
  without it amounts turned into strings inside the backend.
- Objects built in the request are not re-read from the database, so the
  `Money` column's rounding does not apply to them: inputs are quantized to
  4 decimals at the schema boundary instead.
- A relationship added to a fresh row in an async session is not loaded:
  reading `allocation.product` raised `MissingGreenlet`. Set the object, not
  only its id.
- Upstream's `test_sqlite_autoincrement` scans every model for integer
  columns named `*archive_id`, `*printer_id` or `*_by_id` without a foreign
  key. Fork tables name such references `upstream_*_ref` instead.
- Randomised invariants use a seeded `random.Random`, since Hypothesis is
  not among upstream's dev dependencies.

## 2026-12-17: fork setup

- Upstream's updater does `git reset --hard <upstream tag>` on native installs.
  `check_updates=false` only hides the banner; `/updates/apply` still works.
  The fork blocks it with an ASGI middleware instead of editing `updates.py`.
- The updater block is opt-in through `FORK_BLOCK_UPSTREAM_UPDATER` so that
  upstream's own updater tests run unchanged. The server must have it set: the
  deploy scripts write it into `.env` on every deploy.
- `require_admin_if_auth_enabled()` returns `None` when authentication is off.
  Anything dangerous (the deploy endpoint) must refuse a `None` user itself.
- `deploy/fork/update.sh` checks out a new version of itself. Bash reads a
  script while running it, so the script re-executes from a temp copy first.
- The upstream installer clones `maziggy/bambuddy` with no option to change
  the URL; the fork installer runs it, then repoints `origin` to the fork.
- New tables appear through upstream's `Base.metadata.create_all` when the
  models are imported before `init_db()`; later column changes need the fork's
  own migrations, since upstream has no Alembic.
- Upstream locale files (~10k lines each, 16 of them) are checked for key
  parity; adding keys there would conflict on every sync. The module will use
  its own i18n namespace.
