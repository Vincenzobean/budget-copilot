import json
from types import SimpleNamespace

import httpx
import pytest
from fastapi.testclient import TestClient

from app import routes
from app.main import create_app
from app.runners import make_inprocess_runner
from budget_agent import run_agent
from budget_agent.mock import ScriptedLLM, _Block
from budgetcommon.events import InMemoryBus
from budgetcommon.security import create_token

TOKEN = create_token(1, "u@t.io", "user")
USER = {"Authorization": f"Bearer {TOKEN}"}
OTHER = {"Authorization": f"Bearer {create_token(2, 'o@t.io', 'user')}"}

STATUS = {"month": "2026-11", "income": "4000.00", "expenses": "2500.00", "surplus": "1500.00",
          "unallocated": "0.00", "total_budgeted": "4000.00", "categories": []}
PLAN = {"month": "2026-11", "target_category": "transportation", "amount": "600.00", "covered": "600.00",
        "uncovered": "0.00", "changes": [{"category": "transportation", "old_limit": "200.00",
                                          "new_limit": "800.00", "delta": "600.00"}], "notes": []}


def fake_api():
    """Stands in for the gateway; records the Authorization header the agent sends."""
    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path, request.headers.get("authorization")))
        if request.url.path == "/budgets/status":
            return httpx.Response(200, json=STATUS)
        if request.url.path == "/budgets/rebalance/propose":
            return httpx.Response(200, json=PLAN)
        return httpx.Response(404, json={"detail": "nope"})

    client = httpx.Client(base_url="http://gateway", transport=httpx.MockTransport(handler),
                          headers={"Authorization": f"Bearer {TOKEN}"})
    return client, seen


@pytest.fixture(autouse=True)
def reset_limiter():
    routes.limiter._hits.clear()


@pytest.fixture
def api():
    return fake_api()


@pytest.fixture
def client(api):
    http, _ = api
    runner = make_inprocess_runner(llm=ScriptedLLM(), http=http, api_base_url="http://gateway")
    with TestClient(create_app("sqlite://", InMemoryBus(), runner, "mock")) as c:
        yield c


def test_requires_auth(client):
    assert client.post("/assistant/chat", json={"message": "hi"}).status_code == 401


def test_chat_uses_tools_with_users_token(client, api):
    r = client.post("/assistant/chat", json={"message": "How am I doing this month?"}, headers=USER)
    assert r.status_code == 200
    body = r.json()
    assert "surplus $1500.00" in body["reply"]
    assert body["tool_calls"] == ["get_budget_status"]
    assert api[1][0] == ("GET", "/budgets/status", f"Bearer {TOKEN}")


def test_surprise_expense_returns_proposal(client):
    body = client.post("/assistant/chat", json={"message": "My car repair cost $600, unexpected!"},
                       headers=USER).json()
    assert len(body["proposals"]) == 1
    p = body["proposals"][0]
    assert p["type"] == "rebalance" and p["changes"][0]["new_limit"] == "800.00"


def test_conversation_continues_and_is_private(client):
    first = client.post("/assistant/chat", json={"message": "status?"}, headers=USER).json()
    cid = first["conversation_id"]
    second = client.post("/assistant/chat", json={"message": "and now?", "conversation_id": cid},
                         headers=USER).json()
    assert second["conversation_id"] == cid
    turns = client.get(f"/assistant/conversations/{cid}", headers=USER).json()["turns"]
    assert [t["role"] for t in turns] == ["user", "assistant", "user", "assistant"]
    assert client.get(f"/assistant/conversations/{cid}", headers=OTHER).status_code == 404
    assert client.post("/assistant/chat", json={"message": "x", "conversation_id": cid},
                       headers=OTHER).status_code == 404


def test_rate_limit(client, monkeypatch):
    monkeypatch.setattr(routes, "limiter", routes.RateLimiter(2, 60))
    for _ in range(2):
        assert client.post("/assistant/chat", json={"message": "hi"}, headers=USER).status_code == 200
    assert client.post("/assistant/chat", json={"message": "hi"}, headers=USER).status_code == 429


def test_agent_failure_is_502():
    def broken(history, message, token):
        raise RuntimeError("bedrock down")
    with TestClient(create_app("sqlite://", InMemoryBus(), broken, "mock")) as c:
        assert c.post("/assistant/chat", json={"message": "hi"}, headers=USER).status_code == 502


# ---- agent loop behaviour ----------------------------------------------------------------

class SequenceLLM:
    """Returns pre-built responses in order and records which model was asked."""

    def __init__(self, responses):
        self.responses = list(responses)
        self.models = []
        self.seen_messages = []

    def create(self, *, model, system, messages, tools):
        self.models.append(model)
        self.seen_messages.append(json.loads(json.dumps(messages)))
        return self.responses.pop(0)


def resp(stop, *blocks):
    return SimpleNamespace(stop_reason=stop, content=[_Block(**b) for b in blocks])


def test_refusal_retries_on_fallback_model(api):
    http, _ = api
    llm = SequenceLLM([resp("refusal"), resp("end_turn", {"type": "text", "text": "ok"})])
    r = run_agent([], "hi", user_token=TOKEN, api_base_url="http://gateway", llm=llm, http=http)
    assert r.reply == "ok"
    assert llm.models[0] != llm.models[1]


def test_tool_error_is_reported_to_model(api):
    http, _ = api
    llm = SequenceLLM([
        resp("tool_use", {"type": "tool_use", "id": "t1", "name": "get_peer_comparison", "input": {}}),
        resp("end_turn", {"type": "text", "text": "Peer data unavailable."}),
    ])
    r = run_agent([], "compare me", user_token=TOKEN, api_base_url="http://gateway", llm=llm, http=http)
    tool_result = llm.seen_messages[1][-1]["content"][0]
    assert tool_result["is_error"] is True and "404" in tool_result["content"]
    assert r.reply == "Peer data unavailable."


def test_thinking_blocks_are_preserved_in_history(api):
    http, _ = api
    thinking = {"type": "thinking", "thinking": "", "signature": "sig-abc"}
    llm = SequenceLLM([
        resp("tool_use", thinking, {"type": "tool_use", "id": "t1", "name": "get_budget_status", "input": {}}),
        resp("end_turn", {"type": "text", "text": "done"}),
    ])
    r = run_agent([], "hi", user_token=TOKEN, api_base_url="http://gateway", llm=llm, http=http)
    assert r.messages[1]["content"][0] == thinking
    assert llm.seen_messages[1][1]["content"][0] == thinking  # sent back unchanged
