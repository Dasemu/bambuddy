"""API keys in the business module: access given per key, over REST and MCP."""

import pytest
from fastapi.routing import APIRoute
from httpx import AsyncClient
from sqlalchemy import select, update

from backend.app.business.api import router
from backend.app.business.models import BizApiKeyAccess
from backend.app.mcp_server.tools import route_permissions
from backend.app.models.api_key import APIKey
from backend.app.models.user import User

pytestmark = pytest.mark.integration

API = "/api/v1/business"
ADMIN_PW = "AdminPass1!"
MCP_HEADERS = {"Accept": "application/json, text/event-stream", "MCP-Protocol-Version": "2025-11-25"}


@pytest.fixture
async def admin(async_client: AsyncClient) -> dict[str, str]:
    setup = {"auth_enabled": True, "admin_username": "forkadmin", "admin_password": ADMIN_PW}
    assert (await async_client.post("/api/v1/auth/setup", json=setup)).status_code == 200
    resp = await async_client.post("/api/v1/auth/login", json={"username": "forkadmin", "password": ADMIN_PW})
    headers = {"Authorization": f"Bearer {resp.json()['access_token']}"}
    resp = await async_client.patch("/api/v1/settings", json={"mcp_enabled": True}, headers=headers)
    assert resp.status_code == 200, resp.text
    return headers


async def _key(client: AsyncClient, admin: dict[str, str], **access) -> tuple[int, dict[str, str]]:
    created = (await client.post("/api/v1/api-keys/", json={"name": "assistant"}, headers=admin)).json()
    if access:
        await _grant(client, admin, created["id"], **access)
    return created["id"], {"X-API-Key": created["key"]}


async def _grant(client: AsyncClient, admin: dict[str, str], key_id: int, **access) -> dict:
    resp = await client.put(f"{API}/api-keys/{key_id}/access", json=access, headers=admin)
    assert resp.status_code == 200, resp.text
    return resp.json()


async def _rpc(client: AsyncClient, key: dict[str, str], method: str, params: dict | None = None) -> dict:
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}}
    resp = await client.post("/mcp", json=body, headers={**MCP_HEADERS, **key})
    assert resp.status_code == 200, resp.text
    return resp.json()["result"]


async def _business_tools(client: AsyncClient, key: dict[str, str]) -> dict[str, dict]:
    tools = (await _rpc(client, key, "tools/list"))["tools"]
    return {t["name"]: t for t in tools if "_business_" in t["name"]}


async def test_a_key_has_no_access_until_given(async_client: AsyncClient, admin):
    _, key = await _key(async_client, admin)
    assert (await async_client.get(f"{API}/products", headers=key)).status_code == 403
    assert await _business_tools(async_client, key) == {}
    result = await _rpc(async_client, key, "tools/call", {"name": "list_business_products", "arguments": {}})
    assert result["isError"] is True


async def test_read_access_reads_only(async_client: AsyncClient, admin):
    _, key = await _key(async_client, admin, can_read=True)
    bearer = {"Authorization": f"Bearer {key['X-API-Key']}"}
    for headers in (key, bearer):
        assert (await async_client.get(f"{API}/products", headers=headers)).status_code == 200
        resp = await async_client.post(f"{API}/products", json={"name": "Dragón"}, headers=headers)
        assert resp.status_code == 403
    tools = await _business_tools(async_client, key)
    assert {"get_business_dashboard", "list_business_sales", "calculate_business_quote"} <= tools.keys()
    changing = {n for n, t in tools.items() if not t["annotations"]["readOnlyHint"]}
    assert changing == {"calculate_business_quote"}


async def test_manage_access_works_through_mcp(async_client: AsyncClient, admin):
    key_id, key = await _key(async_client, admin)
    assert await _grant(async_client, admin, key_id, can_manage=True) == {
        "api_key_id": key_id,
        "can_read": True,
        "can_manage": True,
    }
    product = {"body": {"name": "Dragón", "manual_price": "12.50"}}
    made = await _rpc(async_client, key, "tools/call", {"name": "create_business_product", "arguments": product})
    assert not made.get("isError"), made
    listed = await _rpc(async_client, key, "tools/call", {"name": "list_business_products", "arguments": {}})
    assert "Dragón" in listed["content"][0]["text"]


async def test_deploys_and_the_access_itself_stay_with_admins(async_client: AsyncClient, admin):
    key_id, key = await _key(async_client, admin, can_manage=True)
    names = (await _business_tools(async_client, key)).keys()
    assert not [n for n in names if "deploy" in n or "api_key" in n]
    assert (await async_client.get(f"{API}/system/deploy", headers=key)).status_code == 403
    assert (await async_client.post(f"{API}/system/deploy", json={}, headers=key)).status_code == 403
    assert (await async_client.get(f"{API}/api-keys/access", headers=key)).status_code == 403
    resp = await async_client.put(f"{API}/api-keys/{key_id}/access", json={"can_manage": True}, headers=key)
    assert resp.status_code == 403


def test_only_deploys_and_key_access_are_left_to_admins():
    """A new route takes Reader or Manager, or an assistant could not use it."""
    admin_only = {r.path for r in router.routes if isinstance(r, APIRoute) and route_permissions(r)[1]}
    assert admin_only == {f"/business{p}" for p in ("/system/deploy", "/api-keys/access", "/api-keys/{key_id}/access")}


async def test_taking_access_away_applies_at_once(async_client: AsyncClient, admin):
    key_id, key = await _key(async_client, admin, can_manage=True)
    listed = (await async_client.get(f"{API}/api-keys/access", headers=admin)).json()
    assert listed == [{"api_key_id": key_id, "can_read": True, "can_manage": True}]
    await _grant(async_client, admin, key_id, can_read=False)
    assert (await async_client.get(f"{API}/products", headers=key)).status_code == 403
    assert await _business_tools(async_client, key) == {}


async def test_access_ends_when_the_owner_is_no_longer_admin(async_client: AsyncClient, admin, db_session):
    key_id, key = await _key(async_client, admin, can_manage=True)
    clerk = User(username="clerk", password_hash="x", role="user", is_active=True)
    db_session.add(clerk)
    await db_session.flush()
    await db_session.execute(update(APIKey).where(APIKey.id == key_id).values(user_id=clerk.id))
    await db_session.commit()
    assert (await async_client.get(f"{API}/products", headers=key)).status_code == 403
    assert await _business_tools(async_client, key) == {}
    resp = await async_client.put(f"{API}/api-keys/{key_id}/access", json={"can_read": True}, headers=admin)
    assert resp.status_code == 422


async def test_a_later_key_with_the_same_id_inherits_nothing(async_client: AsyncClient, admin, db_session):
    key_id, key = await _key(async_client, admin)
    db_session.add(BizApiKeyAccess(api_key_ref=key_id, key_prefix="bb_older...", can_read=True, can_manage=True))
    await db_session.commit()
    assert (await async_client.get(f"{API}/products", headers=key)).status_code == 403
    assert (await async_client.get(f"{API}/api-keys/access", headers=admin)).json() == []
    await _grant(async_client, admin, key_id, can_read=True)
    assert (await async_client.get(f"{API}/products", headers=key)).status_code == 200
    assert len((await db_session.execute(select(BizApiKeyAccess))).scalars().all()) == 1


async def test_unknown_and_invalid_keys(async_client: AsyncClient, admin):
    resp = await async_client.put(f"{API}/api-keys/999/access", json={"can_read": True}, headers=admin)
    assert resp.status_code == 404
    assert (await async_client.get(f"{API}/products", headers={"X-API-Key": "bb_nope"})).status_code == 401
    assert (await async_client.get(f"{API}/products")).status_code == 401
