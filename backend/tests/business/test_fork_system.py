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

    async def test_apply_passes_through_when_flag_off(self, async_client: AsyncClient, monkeypatch):
        monkeypatch.setenv("FORK_BLOCK_UPSTREAM_UPDATER", "false")
        resp = await async_client.post("/api/v1/updates/apply")
        assert resp.status_code != 409 or "fork" not in resp.text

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
