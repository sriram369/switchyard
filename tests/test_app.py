from __future__ import annotations

from collections.abc import AsyncIterator

import httpx
import pytest
from conftest import Harness, chat, make_config

from switchyard.app import create_app
from switchyard.auth import AuthError

KEY = "sk-test-0123456789abcdef"


BOB = "sk-test-bbbbbbbbbbbbbbbb"
OPS = "sk-test-oooooooooooooooo"


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> Harness:
    monkeypatch.setenv("SWITCHYARD_API_KEYS", f"alice:{KEY},bob:{BOB},ops:{OPS}")
    return Harness(
        make_config(
            auth={
                "required": True,
                "admin_clients": ["ops"],
                "client_limits": {"bob": {"per_minute": 2, "daily_budget_usd": 0.003}},
            }
        )
    )


@pytest.fixture
async def client(harness: Harness) -> AsyncIterator[httpx.AsyncClient]:
    app = create_app(harness.config, harness.engine)
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://gw") as c:
        yield c


AUTH = {"Authorization": f"Bearer {KEY}"}


async def test_requests_without_a_key_are_rejected(client: httpx.AsyncClient) -> None:
    response = await client.post("/v1/chat/completions", json=chat())
    assert response.status_code == 401
    assert response.json()["error"]["code"] == "invalid_api_key"


async def test_wrong_key_is_rejected(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/v1/chat/completions", json=chat(), headers={"Authorization": "Bearer nope"}
    )
    assert response.status_code == 401


async def test_completion_returns_openai_body_and_gateway_headers(
    client: httpx.AsyncClient, harness: Harness
) -> None:
    harness.a.script("m1", 503)
    response = await client.post(
        "/v1/chat/completions",
        json=chat(),
        headers={**AUTH, "x-switchyard-feature": "search", "x-request-id": "req-1"},
    )
    assert response.status_code == 200
    assert response.json()["choices"][0]["message"]["content"] == "hi"
    h = response.headers
    assert h["x-switchyard-route"] == "fast"
    assert h["x-switchyard-target"] == "a/m1"
    assert h["x-switchyard-attempts"] == "a/m1=error:503, a/m1=ok"
    assert h["x-switchyard-cache"] == "skip"
    assert float(h["x-switchyard-cost-usd"]) == pytest.approx(0.002)
    assert h["x-request-id"] == "req-1"


async def test_spend_is_attributed_to_the_key_not_the_header(
    client: httpx.AsyncClient,
) -> None:
    await client.post(
        "/v1/chat/completions",
        json=chat(),
        headers={**AUTH, "x-switchyard-user": "mallory", "x-switchyard-feature": "search"},
    )
    by_user = (await client.get("/v1/usage?group_by=user", headers=AUTH)).json()["data"]
    assert list(by_user) == ["alice"]
    by_feature = (await client.get("/v1/usage", headers=AUTH)).json()["data"]
    assert by_feature["search"]["requests"] == 1


async def test_clients_see_only_their_own_usage_and_admins_see_all(
    client: httpx.AsyncClient,
) -> None:
    await client.post("/v1/chat/completions", json=chat(), headers=AUTH)
    await client.post(
        "/v1/chat/completions", json=chat(), headers={"Authorization": f"Bearer {BOB}"}
    )
    alice = (await client.get("/v1/usage?group_by=user", headers=AUTH)).json()
    assert (alice["scope"], list(alice["data"])) == ("alice", ["alice"])
    ops = (
        await client.get("/v1/usage?group_by=user", headers={"Authorization": f"Bearer {OPS}"})
    ).json()
    assert (ops["scope"], sorted(ops["data"])) == ("all", ["alice", "bob"])


async def test_client_rate_limit(client: httpx.AsyncClient) -> None:
    bob = {"Authorization": f"Bearer {BOB}"}
    body = chat(temperature=0)  # Cache hits still count against the rate.
    codes = [(await client.post("/v1/chat/completions", json=body, headers=bob)).status_code
             for _ in range(3)]  # fmt: skip
    assert codes == [200, 200, 429]
    limited = await client.post("/v1/chat/completions", json=body, headers=bob)
    assert limited.json()["error"]["code"] == "client_rate_limited"
    alice = await client.post("/v1/chat/completions", json=body, headers=AUTH)
    assert alice.status_code == 200  # Limits are per client.


async def test_client_daily_budget(client: httpx.AsyncClient) -> None:
    bob = {"Authorization": f"Bearer {BOB}"}
    # Each uncached call costs $0.002 at the test prices; bob's budget is $0.003.
    first = await client.post("/v1/chat/completions", json=chat(text="a"), headers=bob)
    second = await client.post("/v1/chat/completions", json=chat(text="b"), headers=bob)
    assert (first.status_code, second.status_code) == (200, 200)
    # The budget is checked before the rate, so this is the budget, not the 2/min limit.
    over = await client.post("/v1/chat/completions", json=chat(text="c"), headers=bob)
    assert over.status_code == 429
    assert over.json()["error"]["code"] == "client_budget_exhausted"


async def test_a_failed_budget_write_still_returns_the_completion(
    client: httpx.AsyncClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    from switchyard.limits import MemoryCounters

    real_add = MemoryCounters.add

    async def spend_write_fails(self: MemoryCounters, key: str, amount: float, ttl: int) -> float:
        if ":spend:" in key:  # Only the post-completion budget write fails.
            raise ConnectionError("redis down")
        return await real_add(self, key, amount, ttl)

    monkeypatch.setattr(MemoryCounters, "add", spend_write_fails)
    bob = {"Authorization": f"Bearer {BOB}"}
    response = await client.post("/v1/chat/completions", json=chat(), headers=bob)
    assert response.status_code == 200


async def test_unknown_fields_pass_through(client: httpx.AsyncClient, harness: Harness) -> None:
    body = chat(tool_choice="required", response_format={"type": "json_object"}, top_p=0.5)
    response = await client.post("/v1/chat/completions", json=body, headers=AUTH)
    assert response.status_code == 200
    sent = harness.a.calls[0][1]
    assert sent["tool_choice"] == "required"
    assert sent["response_format"] == {"type": "json_object"}
    assert sent["top_p"] == 0.5


@pytest.mark.parametrize(
    ("body", "code"),
    [
        ({"model": "fast"}, "invalid_request"),
        ({"model": "fast", "messages": []}, "invalid_request"),
        (chat(stream=True, stream_options="usage"), "invalid_request"),
    ],
)
async def test_invalid_requests_are_400(
    client: httpx.AsyncClient, body: dict[str, object], code: str
) -> None:
    response = await client.post("/v1/chat/completions", json=body, headers=AUTH)
    assert response.status_code == 400
    assert response.json()["error"]["code"] == code


async def test_non_json_body_is_400(client: httpx.AsyncClient) -> None:
    response = await client.post("/v1/chat/completions", content=b"{nope", headers=AUTH)
    assert response.status_code == 400


async def test_bad_cache_header_is_400(client: httpx.AsyncClient) -> None:
    response = await client.post(
        "/v1/chat/completions", json=chat(), headers={**AUTH, "x-switchyard-cache": "always"}
    )
    assert response.status_code == 400


async def test_upstream_failure_reports_attempts(
    client: httpx.AsyncClient, harness: Harness
) -> None:
    harness.a.script("m1", 500, 500)
    harness.b.script("m2", 500, 500)
    response = await client.post("/v1/chat/completions", json=chat(), headers=AUTH)
    assert response.status_code == 502
    assert response.headers["x-switchyard-attempts"].count("error:500") == 4


async def test_models_lists_routes(client: httpx.AsyncClient) -> None:
    data = (await client.get("/v1/models", headers=AUTH)).json()["data"]
    assert [m["id"] for m in data] == ["auto", "fast", "smart"]


async def test_health_needs_no_key(client: httpx.AsyncClient) -> None:
    assert (await client.get("/healthz")).status_code == 200


def test_required_auth_without_keys_refuses_to_start(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("SWITCHYARD_API_KEYS", raising=False)
    with pytest.raises(AuthError, match="auth is required"):
        create_app(make_config(auth={"required": True}))
