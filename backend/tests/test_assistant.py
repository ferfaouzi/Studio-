import json

import pytest
from sqlalchemy import text

from tests.conftest import make_admin, register
from tests.fakes import FakeAnthropic, FakeOpenAI


@pytest.fixture
def admin(client, engine):
    a = register(client)
    make_admin(engine, a["user_id"])
    return a


def add_provider(client, admin, providers, slug, fake, **extra):
    is_cloud = isinstance(fake, FakeAnthropic)
    providers[slug] = fake
    body = {
        "slug": slug,
        "display_name": slug,
        "adapter": "anthropic" if is_cloud else "openai_compat",
        "is_local": not is_cloud,
        **extra,
    }
    if is_cloud:
        body["api_key"] = "sk-ant-test-secret"
    else:
        body["base_url"] = "http://localhost:11434/v1"
    r = client.post("/api/v1/providers", json=body, headers=admin["headers"])
    assert r.status_code == 201, r.text
    pid = r.json()["id"]
    r = client.post(f"/api/v1/providers/{pid}/discover", headers=admin["headers"])
    assert r.status_code == 200, r.text
    return pid


def sse_events(raw: str):
    out = []
    for block in raw.strip().split("\n\n"):
        lines = dict(line.split(": ", 1) for line in block.splitlines())
        out.append((lines["event"], json.loads(lines["data"])))
    return out


def test_provider_admin_is_protected_and_hides_keys(client, admin, providers, engine):
    guest = register(client)
    assert client.get("/api/v1/providers", headers=guest["headers"]).status_code == 403
    add_provider(client, admin, providers, "anthropic", FakeAnthropic())
    lst = client.get("/api/v1/providers", headers=admin["headers"]).json()
    assert lst[0]["has_api_key"] is True and "api_key" not in lst[0]
    assert "sk-ant-test-secret" not in json.dumps(lst)
    with engine.connect() as c:  # encrypted at rest
        raw = c.execute(text("select api_key from ai_providers")).scalar()
    assert "sk-ant-test-secret" not in raw
    with engine.connect() as c:
        actions = {r[0] for r in c.execute(text("select action from audit_logs"))}
    assert "provider.create" in actions


def test_models_list_shows_only_verified_capabilities(client, admin, providers):
    add_provider(client, admin, providers, "anthropic", FakeAnthropic())
    add_provider(client, admin, providers, "ollama", FakeOpenAI())
    guest = register(client)
    models = client.get("/api/v1/models", headers=guest["headers"]).json()
    by_key = {m["key"]: m for m in models}
    assert "vision" in by_key["claude-opus-5-5"]["capabilities"]
    assert by_key["qwen3:4b"]["capabilities"] == ["streaming", "text"]
    assert by_key["qwen3:4b"]["is_local"] is True


def test_health_check_reports_invalid_credentials(client, admin, providers):
    pid = add_provider(client, admin, providers, "anthropic", FakeAnthropic())
    providers["anthropic"].fail_with = 401
    r = client.post(f"/api/v1/providers/{pid}/health", headers=admin["headers"]).json()
    assert r == {
        "status": "error",
        "error": "provider_auth",
        "message": "invalid or unauthorized API key",
    }


def test_first_real_conversation_round_trip(client, admin, providers):
    add_provider(client, admin, providers, "anthropic", FakeAnthropic(reply="Bonjour Faouzi"))
    g = register(client)
    r = client.post(
        "/api/v1/assistant/chat", json={"message": "Bonjour, qui es-tu ?"}, headers=g["headers"]
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["reply"]["content"] == "Bonjour Faouzi"
    assert body["reply"]["meta"]["provider"] == "anthropic"
    cid = body["conversation_id"]

    r2 = client.post(
        "/api/v1/assistant/chat",
        json={"message": "Et en arabe ?", "conversation_id": cid},
        headers=g["headers"],
    )
    assert r2.status_code == 200
    sent = providers["anthropic"].requests[-1]["body"]["messages"]
    assert [m["role"] for m in sent] == ["user", "assistant", "user"]  # history is sent

    conv = client.get(f"/api/v1/assistant/conversations/{cid}", headers=g["headers"]).json()
    assert conv["title"] == "Bonjour, qui es-tu ?" and len(conv["messages"]) == 4
    other = register(client)
    assert (
        client.get(f"/api/v1/assistant/conversations/{cid}", headers=other["headers"]).status_code
        == 404
    )
    found = client.get("/api/v1/assistant/conversations?q=arabe", headers=g["headers"]).json()
    assert found["total"] == 1


def test_stream_sse_events_and_persistence(client, admin, providers, engine):
    add_provider(client, admin, providers, "ollama", FakeOpenAI(reply="un deux trois"))
    g = register(client)
    with client.stream(
        "POST", "/api/v1/assistant/stream", json={"message": "Compte"}, headers=g["headers"]
    ) as r:
        assert r.status_code == 200
        assert r.headers["content-type"].startswith("text/event-stream")
        raw = "".join(r.iter_text())
    ev = sse_events(raw)
    assert ev[0][0] == "meta"
    assert "".join(d["text"] for name, d in ev if name == "delta") == "un deux trois"
    assert ev[-1][0] == "done" and ev[-1][1]["output_tokens"] == 3
    with engine.connect() as c:
        rows = c.execute(text("select role, content from messages order by seq")).all()
    assert rows == [("user", "Compte"), ("assistant", "un deux trois")]


def test_provider_failure_keeps_user_input(client, admin, providers, engine):
    add_provider(client, admin, providers, "anthropic", FakeAnthropic())
    providers["anthropic"].fail_with = 401
    g = register(client)
    r = client.post(
        "/api/v1/assistant/chat", json={"message": "Ne perds pas ceci"}, headers=g["headers"]
    )
    assert r.status_code == 502 and r.json()["detail"]["code"] == "provider_auth"
    with engine.connect() as c:
        assert c.execute(text("select content from messages")).scalar() == "Ne perds pas ceci"


def test_stream_error_event(client, admin, providers):
    add_provider(client, admin, providers, "anthropic", FakeAnthropic())
    providers["anthropic"].fail_with = 503
    g = register(client)
    with client.stream(
        "POST", "/api/v1/assistant/stream", json={"message": "x"}, headers=g["headers"]
    ) as r:
        ev = sse_events("".join(r.iter_text()))
    assert ev[-1] == (
        "error",
        {"code": "provider_unavailable", "message": "server error 503", "partial": False},
    )


def test_no_provider_returns_503(client):
    g = register(client)
    r = client.post("/api/v1/assistant/chat", json={"message": "x"}, headers=g["headers"])
    assert r.status_code == 503 and r.json()["detail"]["code"] == "no_model_available"


def test_rate_limit(client, admin, providers, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "rate_limit_per_minute", 2)
    add_provider(client, admin, providers, "ollama", FakeOpenAI())
    g = register(client)
    codes = [
        client.post(
            "/api/v1/assistant/chat", json={"message": "x"}, headers=g["headers"]
        ).status_code
        for _ in range(3)
    ]
    assert codes == [200, 200, 429]


def test_guest_cloud_quota_falls_back_to_local(client, admin, providers, monkeypatch):
    from app.core.config import get_settings

    monkeypatch.setattr(get_settings(), "guest_daily_cloud_requests", 1)
    add_provider(client, admin, providers, "anthropic", FakeAnthropic(), priority=1)
    add_provider(client, admin, providers, "ollama", FakeOpenAI(), priority=2)
    g = register(client)
    first = client.post("/api/v1/assistant/chat", json={"message": "x"}, headers=g["headers"])
    second = client.post("/api/v1/assistant/chat", json={"message": "y"}, headers=g["headers"])
    assert first.json()["reply"]["meta"]["provider"] == "anthropic"
    assert second.json()["reply"]["meta"]["provider"] == "ollama"


def test_admin_metrics(client, admin, providers):
    add_provider(client, admin, providers, "ollama", FakeOpenAI())
    client.post("/api/v1/assistant/chat", json={"message": "x"}, headers=admin["headers"])
    m = client.get("/api/v1/admin/metrics", headers=admin["headers"]).json()
    assert m["ai_last_24h"]["requests"] == 1 and m["messages"] == 2
