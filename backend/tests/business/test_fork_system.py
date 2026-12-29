"""Fork-only: upstream updater guard and the fork deploy endpoint."""

import json

import pytest
from httpx import AsyncClient

from backend.app.business import deploy

pytestmark = pytest.mark.integration

ADMIN_PW = "ForkAdmin1!"  # noqa: S105  # pragma: allowlist secret


async def _admin_headers(client: AsyncClient) -> dict[str, str]:
    await client.post(
        "/api/v1/auth/setup",
        json={"auth_enabled": True, "admin_username": "forkadmin", "admin_password": ADMIN_PW},
    )
    resp = await client.post("/api/v1/auth/login", json={"username": "forkadmin", "password": ADMIN_PW})
    assert resp.status_code == 200, resp.text
    return {"Authorization": f"Bearer {resp.json()['access_token']}"}


@pytest.fixture
def deploy_dir(tmp_path, monkeypatch):
    directory = tmp_path / "fork-deploy"
    directory.mkdir()
    monkeypatch.setenv("FORK_DEPLOY_DIR", str(directory))
    return directory


class TestUpstreamUpdaterGuard:
    async def test_apply_blocked_when_flag_on(self, async_client: AsyncClient, monkeypatch):
        monkeypatch.setenv("FORK_BLOCK_UPSTREAM_UPDATER", "true")
        resp = await async_client.post("/api/v1/updates/apply")
        assert resp.status_code == 409
        assert "fork" in resp.json()["detail"]

    async def test_apply_blocked_with_trailing_slash(self, async_client: AsyncClient, monkeypatch):
        monkeypatch.setenv("FORK_BLOCK_UPSTREAM_UPDATER", "1")
        resp = await async_client.post("/api/v1/updates/apply/")
        assert resp.status_code == 409

    async def test_check_never_offers_upstream(self, async_client: AsyncClient, db_session, monkeypatch):
        from backend.app.api.routes.settings import set_setting

        monkeypatch.setenv("FORK_BLOCK_UPSTREAM_UPDATER", "true")
        await set_setting(db_session, "check_updates", "true")
        await db_session.commit()
        body = (await async_client.get("/api/v1/updates/check")).json()
        assert body["update_available"] is False
        assert body["latest_version"] is None

    async def test_apply_passes_through_when_flag_off(self, monkeypatch):
        """Against a stand-in app: the real route would update this checkout and restart."""
        from fastapi import FastAPI
        from httpx import ASGITransport

        from backend.app.business.updater_guard import UpstreamUpdaterGuard

        app = FastAPI()
        app.add_middleware(UpstreamUpdaterGuard)
        app.post("/api/v1/updates/apply")(lambda: "upstream")
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            monkeypatch.setenv("FORK_BLOCK_UPSTREAM_UPDATER", "false")
            assert (await client.post("/api/v1/updates/apply")).json() == "upstream"
            monkeypatch.setenv("FORK_BLOCK_UPSTREAM_UPDATER", "true")
            assert (await client.post("/api/v1/updates/apply")).status_code == 409

    async def test_other_update_routes_untouched(self, async_client: AsyncClient, monkeypatch):
        monkeypatch.setenv("FORK_BLOCK_UPSTREAM_UPDATER", "true")
        resp = await async_client.get("/api/v1/updates/version")
        assert resp.status_code == 200


class TestBusinessStartup:
    async def test_disables_upstream_update_checks(self, async_client: AsyncClient, monkeypatch):
        from backend.app.business import business_startup

        monkeypatch.setenv("FORK_BLOCK_UPSTREAM_UPDATER", "true")
        await business_startup()
        resp = await async_client.get("/api/v1/settings")
        assert resp.status_code == 200
        assert resp.json()["check_updates"] is False

    async def test_leaves_setting_alone_when_flag_off(self, async_client: AsyncClient, monkeypatch):
        from backend.app.business import business_startup

        monkeypatch.delenv("FORK_BLOCK_UPSTREAM_UPDATER", raising=False)
        await business_startup()
        resp = await async_client.get("/api/v1/settings")
        assert resp.json()["check_updates"] is True


class TestDeployEndpoint:
    async def test_refused_while_auth_disabled(self, async_client: AsyncClient, deploy_dir):
        resp = await async_client.post("/api/v1/business/system/deploy", json={"ref": "main"})
        assert resp.status_code == 403
        assert not (deploy_dir / deploy.REQUEST_FILE).exists()

    async def test_requires_login_when_auth_enabled(self, async_client: AsyncClient, deploy_dir):
        await _admin_headers(async_client)
        resp = await async_client.post("/api/v1/business/system/deploy", json={"ref": "main"})
        assert resp.status_code == 401

    async def test_admin_request_writes_request_file(self, async_client: AsyncClient, deploy_dir):
        headers = await _admin_headers(async_client)
        resp = await async_client.post("/api/v1/business/system/deploy", json={"ref": "v1.4.0-fork.1"}, headers=headers)
        assert resp.status_code == 202, resp.text
        written = json.loads((deploy_dir / deploy.REQUEST_FILE).read_text())
        assert written["ref"] == "v1.4.0-fork.1"
        assert written["requested_by"] == "forkadmin"

        second = await async_client.post("/api/v1/business/system/deploy", json={}, headers=headers)
        assert second.status_code == 409

        status = await async_client.get("/api/v1/business/system/deploy", headers=headers)
        assert status.status_code == 200
        assert status.json()["pending"]["ref"] == "v1.4.0-fork.1"

    async def test_rejects_bad_ref(self, async_client: AsyncClient, deploy_dir):
        headers = await _admin_headers(async_client)
        resp = await async_client.post(
            "/api/v1/business/system/deploy", json={"ref": "--upload-pack=x"}, headers=headers
        )
        assert resp.status_code == 409
        assert not (deploy_dir / deploy.REQUEST_FILE).exists()


class TestDeployHelpers:
    @pytest.mark.parametrize("ref", ["main", "v1.4.0", "sync/v1.4.1", "release-2026.12"])
    def test_valid_refs(self, ref):
        assert deploy.is_valid_ref(ref)

    @pytest.mark.parametrize("ref", ["", "-x", "a..b", "a b", "a;rm", "x.lock", "a/", "$(id)", "a" * 101])
    def test_invalid_refs(self, ref):
        assert not deploy.is_valid_ref(ref)

    def test_missing_directory(self, tmp_path):
        with pytest.raises(deploy.DeployError):
            deploy.request_deploy("main", None, base=tmp_path / "absent")

    def test_running_status_blocks_new_request(self, tmp_path):
        (tmp_path / deploy.STATUS_FILE).write_text(json.dumps({"state": "running"}))
        with pytest.raises(deploy.DeployError):
            deploy.request_deploy("main", None, base=tmp_path)

    def test_status_reports_log_tail(self, tmp_path):
        (tmp_path / deploy.LOG_FILE).write_text("\n".join(f"line {i}" for i in range(500)))
        (tmp_path / deploy.STATUS_FILE).write_text(json.dumps({"state": "success"}))
        status = deploy.deploy_status(base=tmp_path)
        assert status["configured"] is True
        assert status["status"]["state"] == "success"
        assert status["log_tail"].splitlines()[-1] == "line 499"
        assert len(status["log_tail"].splitlines()) == deploy.LOG_TAIL_LINES


class TestWindowsInstaller:
    """The fork's Windows installer: no git checkout, updates via a scheduled task."""

    @pytest.fixture
    def windows(self, monkeypatch, tmp_path):
        from backend.app.business import config

        monkeypatch.setattr(config.sys, "platform", "win32")
        monkeypatch.setattr(config.app_settings, "app_dir", tmp_path / "app")
        monkeypatch.delenv("FORK_BLOCK_UPSTREAM_UPDATER", raising=False)
        calls: list[list[str]] = []

        class Done:
            returncode = 0
            stdout = ""
            stderr = ""

        def fake_run(command, **kwargs):
            calls.append(command)
            return Done()

        monkeypatch.setattr(deploy.subprocess, "run", fake_run)
        return calls

    def test_detects_installer_layout(self, windows, tmp_path):
        from backend.app.business import config

        assert config.is_windows_installer_install()
        (tmp_path / "app" / ".git").mkdir(parents=True)
        assert not config.is_windows_installer_install()

    def test_blocks_upstream_updater_by_default(self, windows, monkeypatch):
        from backend.app.business import config

        assert config.block_upstream_updater()
        monkeypatch.setenv("FORK_BLOCK_UPSTREAM_UPDATER", "false")
        assert not config.block_upstream_updater()

    def test_linux_default_unchanged(self, monkeypatch):
        from backend.app.business import config

        monkeypatch.delenv("FORK_BLOCK_UPSTREAM_UPDATER", raising=False)
        monkeypatch.setattr(config.sys, "platform", "linux")
        assert not config.block_upstream_updater()

    def test_request_creates_directory_and_starts_task(self, windows, tmp_path, monkeypatch):
        monkeypatch.setenv("FORK_GITHUB_REPO", "someone/bambuddy")
        directory = tmp_path / "fork-deploy"
        request = deploy.request_deploy("main", "admin", base=directory)

        assert request["ref"] == "main"
        assert json.loads((directory / deploy.REQUEST_FILE).read_text())["requested_by"] == "admin"
        [command] = windows
        assert command[command.index("-File") + 1].endswith("start-update.ps1")
        assert command[command.index("-DeployDir") + 1] == str(directory)
        assert command[command.index("-Repo") + 1] == "someone/bambuddy"

    def test_failed_launch_removes_request(self, windows, tmp_path, monkeypatch):
        class Failed:
            returncode = 1
            stdout = ""
            stderr = "Access is denied."

        monkeypatch.setattr(deploy.subprocess, "run", lambda command, **kwargs: Failed())
        with pytest.raises(deploy.DeployError, match="Access is denied"):
            deploy.request_deploy("main", None, base=tmp_path)
        assert not (tmp_path / deploy.REQUEST_FILE).exists()

    def test_stale_request_does_not_block(self, windows, tmp_path):
        import os
        import time

        stale = tmp_path / deploy.REQUEST_FILE
        stale.write_text("{}")
        old = time.time() - deploy.STALE_REQUEST_SECONDS - 60
        os.utime(stale, (old, old))
        deploy.request_deploy("main", None, base=tmp_path)
        assert len(windows) == 1

    def test_fresh_request_still_blocks(self, windows, tmp_path):
        (tmp_path / deploy.REQUEST_FILE).write_text("{}")
        with pytest.raises(deploy.DeployError, match="pending"):
            deploy.request_deploy("main", None, base=tmp_path)

    def test_status_reports_platform_and_build(self, windows, tmp_path, monkeypatch):
        info = tmp_path / "build_info.json"
        info.write_bytes(b'\xef\xbb\xbf{"tag": "fork-1.4.0-1", "commit": "abc"}')
        monkeypatch.setattr(deploy, "BUILD_INFO_FILE", info)
        (tmp_path / deploy.STATUS_FILE).write_bytes(b'\xef\xbb\xbf{"state": "success"}')

        status = deploy.deploy_status(base=tmp_path / "absent")
        assert status["configured"] is True
        assert status["platform"] == "windows"
        assert status["installed"]["tag"] == "fork-1.4.0-1"

        status = deploy.deploy_status(base=tmp_path)
        assert status["status"]["state"] == "success"

    def test_linux_status_has_no_build(self, tmp_path):
        status = deploy.deploy_status(base=tmp_path)
        assert status["platform"] == "linux"
        assert status["installed"] is None
