# Lessons learned

Short notes on things that were not obvious. Newest first.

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
