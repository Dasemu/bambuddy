# Fork notes

This repository is a fork of [maziggy/bambuddy](https://github.com/maziggy/bambuddy)
that adds a business module (costs, products, prices, stock and sales for
3D-printed figurines), a 3D editor and slicing with the Bambu Studio installed
on the server. It is licensed under AGPL-3.0, like upstream.

## Rules

- Track upstream **stable release tags** only (`vX.Y.Z` or `vX.Y.Z.N`), never
  upstream `main`, betas (`b1`) or daily builds.
- Fork code lives in its own directories (below). Upstream files are touched as
  little as possible, and every touched file is listed here.
- Never alter upstream tables, and do not store a value upstream already has:
  read it from there. Fork tables use the `biz_` prefix.
- Reuse upstream data, auth, UI components and i18n. Keep upstream code style.
- UI strings of the module are in Castilian Spanish; code, comments, docs and
  commits are in English. Commits follow Conventional Commits.

## Fork-only directories

| Path | Contents |
| --- | --- |
| `backend/app/business/` | Business module backend: costs, prices, products, prints; updater guard, deploy requests (see [fork-business.md](fork-business.md)) |
| `backend/app/business/windows/` | Windows updater run by the update button on the fork's Windows installer (see [fork-windows.md](fork-windows.md)) |
| `backend/tests/business/` | Tests of the module |
| `backend/app/local_slicer/` | Slicing with the slicer installed on the server (see [fork-editor-slicer.md](fork-editor-slicer.md)) |
| `backend/tests/local_slicer/` | Its tests |
| `backend/app/file_links/` | Links that download and upload files, for assistants connected over MCP (see [fork-file-links.md](fork-file-links.md)) |
| `backend/tests/file_links/` | Its tests |
| `frontend/src/business/` | Business module frontend: screens, API client, its own `business` i18n namespace (Spanish, English fallback), tests |
| `frontend/src/editor/` | 3D editor: model reading, cutting and writing, 3D view, its own `editor` i18n namespace, tests (see [fork-editor-slicer.md](fork-editor-slicer.md)) |
| `deploy/fork/` | Native install, deploy, backup and restore scripts, systemd units |
| `scripts/fork/` | Upstream sync and check scripts |
| `.github/workflows/fork-windows-installer.yml` | Builds and publishes the fork's Windows installer on `fork-*` tags |
| `docs/fork*.md`, `docs/LESSONS.md`, `docs/sync/` | Fork documentation and sync reports |

## Upstream files touched by the fork

`scripts/fork/sync-upstream.sh` reads this list: a merge conflict in any file
not listed here stops the weekly sync for a human to look at.

<!-- touched-files:start -->
- `backend/app/main.py`
- `backend/app/services/slicer_api.py`
- `backend/app/mcp_server/endpoint.py`
- `backend/app/mcp_server/tools.py`
- `backend/tests/unit/test_mcp_tools.py`
- `backend/tests/conftest.py`
- `backend/tests/unit/test_route_auth_coverage.py`
- `.env.example`
- `frontend/src/App.tsx`
- `frontend/src/components/Layout.tsx`
- `frontend/src/components/ModelViewerModal.tsx`
- `frontend/src/api/client.ts`
- `frontend/src/pages/FileManagerPage.tsx`
- `frontend/src/pages/SettingsPage.tsx`
- `frontend/src/components/spool-form/AdditionalSection.tsx`
- `frontend/scripts/check-i18n-parity.mjs`
- `frontend/vitest.config.ts`
<!-- touched-files:end -->

| File | Change |
| --- | --- |
| `backend/app/main.py` | One import of `backend.app.business`, `await business_startup()` after `init_db()`, `install_business_module(app)` before the SPA catch-all; one import and `await local_slicer_startup()` for the slicer; one import and `install_file_links(app)` for the file links. Each line is marked `fork:` |
| `backend/app/services/slicer_api.py` | One import and one branch that answers the slicer on this server in-process, marked `fork:` |
| `backend/app/mcp_server/endpoint.py` | A key's business permissions are added to its own, and two sentences of the instructions, marked `fork:` |
| `backend/app/mcp_server/tools.py` | The business permissions count as permissions an API key can hold, marked `fork:` |
| `backend/tests/unit/test_mcp_tools.py` | The same in the test that checks every tool's permissions, marked `fork:` |
| `backend/tests/conftest.py` | One import, so the test database has the business tables whatever ran before, marked `fork:` |
| `backend/tests/unit/test_route_auth_coverage.py` | The upload link's route in the list of routes whose token is the credential, marked `fork:` |
| `.env.example` | Fork section appended at the end |
| `.github/workflows/ci.yml` | Fetches upstream's release tags for the PostgreSQL check, and one ignored advisory without a fix, marked `fork:` |
| `frontend/package.json`, `frontend/package-lock.json` | Security updates of `papaparse` and `es-toolkit`; take upstream's version when it has them |
| `backend/tests/unit/test_filament_setting_overrides_3878.py`, `frontend/src/__tests__/pages/QueuePagePreheat3839.test.tsx` | They failed depending on the time; take upstream's version when it fixes them |
| `frontend/src/App.tsx` | Two lazy page imports and the `business/*` and `editor/:fileId?` routes, each marked `fork:` |
| `frontend/src/components/Layout.tsx` | Two imports, and `...editorNavItems` and `...businessNavItems` after the Stats entry, each marked `fork:` |
| `frontend/src/components/ModelViewerModal.tsx` | Optional `extraActions` prop shown before the slicer button, marked `fork:` |
| `frontend/src/components/spool-form/AdditionalSection.tsx` | One import and `<RollPriceField>` after the cost per kg, each marked `fork:` |
| `frontend/src/api/client.ts` | `updateAPIKey` and its type, marked `fork:` |
| `frontend/src/pages/SettingsPage.tsx` | API Keys tab: edit button, business permissions in the create form and their badge. `<UpdaterSlot>` around upstream's updater, which shows the fork's instead. Marked `fork:` |
| `frontend/src/pages/FileManagerPage.tsx` | "Edit in 3D" in a file's menu and in its 3D preview, marked `fork:` |
| `frontend/scripts/check-i18n-parity.mjs` | Check 5 (keys used in code exist in `en.ts`) skips `src/business/` and `src/editor/`, whose keys live in their own namespaces and are checked by their own `__tests__/i18n.test.ts` |
| `frontend/vitest.config.ts` | One extra setup file, `src/business/testing/hideFromUpstreamTests.ts`, that leaves the fork's entries out of the sidebar in upstream's tests (they list the whole sidebar) and keeps upstream's updater in Settings |

The frontend's i18n namespace is registered from `frontend/src/business/`
itself (`i18n/register.ts`), so `frontend/src/i18n/index.ts` and the upstream
locale files are not touched.

## Upstream updater

Upstream's in-app updater (`POST /api/v1/updates/apply`) runs
`git reset --hard <upstream tag>`, which would replace the fork with plain
upstream. With `FORK_BLOCK_UPSTREAM_UPDATER=true` (always set by the fork
deploy scripts):

- `backend/app/business/updater_guard.py` answers `409` to that endpoint, and
  "nothing new" to `GET /api/v1/updates/check`;
- `business_startup()` sets the upstream setting `check_updates` to `false`,
  so no "update available" banner offers upstream releases.

Settings shows the fork's updater (`business/components/ForkUpdater.tsx`) where
upstream's was, whatever the flag says.

On the fork's Windows installer the flag defaults to on (there is no `.env`
to write it into): upstream's check there would offer upstream's installer,
which also replaces the fork.

Deploy the fork with `POST /api/v1/business/system/deploy` (admin only, and
only with authentication enabled) or `deploy/fork/update.sh` on the server.
See [fork-install.md](fork-install.md) and, for Windows,
[fork-windows.md](fork-windows.md).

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
