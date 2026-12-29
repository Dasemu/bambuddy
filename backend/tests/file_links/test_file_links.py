"""Links to download and upload files, as an assistant gets them over MCP."""

import json
from urllib.parse import urlsplit

import pytest
from httpx import AsyncClient
from sqlalchemy import update

from backend.app.file_links import grants
from backend.app.models.api_key import APIKey

pytestmark = pytest.mark.integration

ADMIN_PW = "AdminPass1!"
STL = b"solid cube\nfacet normal 0 0 1\nouter loop\nvertex 0 0 0\nvertex 1 0 0\nvertex 0 1 0\nendloop\nendfacet\nendsolid\n"
NAME = "pikachu más.stl"


@pytest.fixture
async def admin(async_client: AsyncClient) -> dict[str, str]:
    setup = {"auth_enabled": True, "admin_username": "forkadmin", "admin_password": ADMIN_PW}
    assert (await async_client.post("/api/v1/auth/setup", json=setup)).status_code == 200
    resp = await async_client.post("/api/v1/auth/login", json={"username": "forkadmin", "password": ADMIN_PW})
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    await async_client.patch("/api/v1/settings", json={"mcp_enabled": True}, headers=headers)
    return headers


async def _key(client: AsyncClient, admin: dict[str, str], **scopes) -> tuple[int, dict[str, str]]:
    created = (await client.post("/api/v1/api-keys/", json={"name": "assistant", **scopes}, headers=admin)).json()
    return created["id"], {"X-API-Key": created["key"]}


async def _rpc(client: AsyncClient, key: dict[str, str], method: str, params: dict, **headers) -> dict:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    accept = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}
    resp = await client.post("/mcp", json=body, headers={**accept, **key, **headers})
    assert resp.status_code == 200, resp.text
    return resp.json()["result"]


async def _call(client: AsyncClient, key: dict[str, str], name: str, arguments: dict, **headers) -> dict:
    result = await _rpc(client, key, "tools/call", {"name": name, "arguments": arguments}, **headers)
    assert not result.get("isError"), result
    return json.loads(result["content"][0]["text"])


async def _upload_link(client: AsyncClient, key: dict[str, str], **body) -> str:
    link = await _call(client, key, "create_library_upload_link", {"body": {"filename": NAME, **body}})
    return urlsplit(link["url"]).path


async def test_a_file_goes_up_and_down_without_the_key(async_client: AsyncClient, admin):
    _, key = await _key(async_client, admin)
    up = await _upload_link(async_client, key)
    sent = await async_client.put(up, content=STL)
    assert sent.status_code == 200, sent.text
    assert sent.json()["filename"] == NAME
    link = await _call(async_client, key, "create_library_download_link", {"file_id": sent.json()["id"]})
    assert link["filename"] == NAME
    got = await async_client.get(urlsplit(link["url"]).path)
    assert got.status_code == 200
    assert got.content == STL


async def test_an_upload_link_takes_one_file(async_client: AsyncClient, admin):
    _, key = await _key(async_client, admin)
    up = await _upload_link(async_client, key)
    assert (await async_client.put(up, content=b"")).status_code == 400  # a failure leaves it usable
    assert (await async_client.put(up, content=STL)).status_code == 200
    assert (await async_client.put(up, content=STL)).status_code == 403


async def test_an_expired_link_is_refused(async_client: AsyncClient, admin, monkeypatch):
    _, key = await _key(async_client, admin)
    monkeypatch.setattr(grants, "LIFETIME_SECONDS", -1)
    up = await _upload_link(async_client, key)
    assert (await async_client.put(up, content=STL)).status_code == 403


async def test_a_link_dies_with_its_key(async_client: AsyncClient, admin, db_session):
    key_id, key = await _key(async_client, admin)
    up = await _upload_link(async_client, key)
    await db_session.execute(update(APIKey).where(APIKey.id == key_id).values(can_manage_library=False))
    await db_session.commit()
    assert (await async_client.put(up, content=STL)).status_code == 403
    await async_client.delete(f"/api/v1/api-keys/{key_id}", headers=admin)
    assert (await async_client.put(up, content=STL)).status_code == 403


async def test_too_large_an_upload_is_refused(async_client: AsyncClient, admin, monkeypatch):
    _, key = await _key(async_client, admin)
    up = await _upload_link(async_client, key)
    monkeypatch.setattr("backend.app.file_links.api.MAX_UPLOAD_BYTES", 10)
    assert (await async_client.put(up, content=STL)).status_code == 413


async def test_tools_follow_the_key_permissions(async_client: AsyncClient, admin):
    _, reader = await _key(async_client, admin, can_manage_library=False)
    names = {t["name"] for t in (await _rpc(async_client, reader, "tools/list", {}))["tools"]}
    assert {"create_library_download_link", "create_archive_download_link"} <= names
    assert "create_library_upload_link" not in names
    resp = await async_client.post("/api/v1/file-links/upload", json={"filename": NAME}, headers=reader)
    assert resp.status_code == 403


async def test_bad_requests(async_client: AsyncClient, admin):
    _, key = await _key(async_client, admin)
    post = lambda path, **body: async_client.post(f"/api/v1/file-links{path}", json=body, headers=key)  # noqa: E731
    assert (await post("/library/999")).status_code == 404
    assert (await post("/archives/999")).status_code == 404
    assert (await post("/upload", filename="a/b.stl")).status_code == 400
    assert (await post("/upload", filename=NAME, folder_id=999)).status_code == 404
    assert (await async_client.post("/api/v1/file-links/upload", json={"filename": NAME})).status_code == 401
    assert (await async_client.put("/api/v1/file-links/dl/nope/a.stl", content=STL)).status_code == 403


@pytest.mark.parametrize(
    ("headers", "external", "expected"),
    [
        ({"Host": "bambu.example.com", "X-Forwarded-Proto": "https"}, "", "https://bambu.example.com"),
        ({"Host": "bambu.example.com", "X-Forwarded-Proto": "https"}, "http://192.168.1.5:8000", "https://bambu.example.com"),
        ({"Host": "bambu.example.com"}, "https://bambu.example.com/", "https://bambu.example.com"),
        ({"Host": "localhost:8000"}, "https://bambu.example.com", "https://bambu.example.com"),
        ({"Host": "192.168.1.5:8000"}, "", "http://192.168.1.5:8000"),
    ],
)  # fmt: skip
async def test_the_link_uses_an_address_the_caller_reaches(
    async_client: AsyncClient, admin, headers, external, expected
):
    _, key = await _key(async_client, admin)
    await async_client.patch("/api/v1/settings", json={"external_url": external}, headers=admin)
    body = {"body": {"filename": NAME}}
    link = await _call(async_client, key, "create_library_upload_link", body, **headers)
    assert link["url"].startswith(f"{expected}/api/v1/file-links/dl/")
    assert link["url"] in link["command"]
