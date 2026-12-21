# Fork notes

This repository is a fork of [maziggy/bambuddy](https://github.com/maziggy/bambuddy)
that adds a business module (costs, products, prices, stock and sales for
3D-printed figurines). It is licensed under AGPL-3.0, like upstream.

## Rules

- Track upstream **stable release tags** only (`vX.Y.Z` or `vX.Y.Z.N`), never
  upstream `main`, betas (`b1`) or daily builds.
- Fork code lives in its own directories (below). Upstream files are touched as
  little as possible, and every touched file is listed here.
- Never alter upstream tables. Fork tables use the `biz_` prefix.
- Reuse upstream data, auth, UI components and i18n. Keep upstream code style.
- UI strings of the module are in Castilian Spanish; code, comments, docs and
  commits are in English. Commits follow Conventional Commits.

## Fork-only directories

| Path | Contents |
| --- | --- |
| `backend/app/business/` | Business module backend: costs, prices, products, prints; updater guard, deploy requests (see [fork-business.md](fork-business.md)) |
| `backend/tests/business/` | Tests of the module |
| `frontend/src/business/` | Business module frontend (from phase 2) |
| `deploy/fork/` | Native install, deploy, backup and restore scripts, systemd units |
| `scripts/fork/` | Upstream sync and check scripts |
| `docs/fork*.md`, `docs/LESSONS.md`, `docs/sync/` | Fork documentation and sync reports |

## Upstream files touched by the fork

`scripts/fork/sync-upstream.sh` reads this list: a merge conflict in any file
not listed here stops the weekly sync for a human to look at.

<!-- touched-files:start -->
- `backend/app/main.py`
- `.env.example`
<!-- touched-files:end -->

| File | Change |
| --- | --- |
| `backend/app/main.py` | One import of `backend.app.business`, `await business_startup()` after `init_db()`, `install_business_module(app)` before the SPA catch-all. Each line is marked `fork:` |
| `.env.example` | Fork section appended at the end |

Planned for phase 2 (frontend): `frontend/src/App.tsx` (routes),
`frontend/src/components/Layout.tsx` (nav entry), `frontend/src/i18n/index.ts`
(register the `business` namespace), `frontend/scripts/check-i18n-parity.mjs`
(skip that namespace). They will be added to the list when they are changed.

## Upstream updater

Upstream's in-app updater (`POST /api/v1/updates/apply`) runs
`git reset --hard <upstream tag>`, which would replace the fork with plain
upstream. With `FORK_BLOCK_UPSTREAM_UPDATER=true` (always set by the fork
deploy scripts):

- `backend/app/business/updater_guard.py` answers `409` to that endpoint;
- `business_startup()` sets the upstream setting `check_updates` to `false`,
  so no "update available" banner offers upstream releases.

Deploy the fork with `POST /api/v1/business/system/deploy` (admin only, and
only with authentication enabled) or `deploy/fork/update.sh` on the server.
See [fork-install.md](fork-install.md).

## Syncing upstream

```bash
scripts/fork/sync-upstream.sh            # newest stable tag
scripts/fork/sync-upstream.sh --tag v1.4.1
```

The script creates `sync/<tag>` from `main`, merges the tag, runs
`scripts/fork/run-checks.sh` and writes `docs/sync/<tag>.md`. Exit codes:
`0` green, `3` nothing new, `10` conflicts in listed files (resolve, commit,
rerun checks), `11` conflict in an unlisted file, `12` checks failed.

A scheduled Claude task runs it every Monday at 06:00 Europe/Madrid. When
everything is green it merges `sync/<tag>` into `main` and pushes. When checks
fail, or a conflict falls outside the list, it leaves `main` alone, pushes the
branch and opens a pull request with the report. Deploying to the server stays
a manual step.
