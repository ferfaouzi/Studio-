"""Cloud single-machine mode: SQLite + no Redis, startup bootstrap, budget protections."""

import pytest
from alembic import command
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select, text

from app.api.v1.gateway_dep import get_transport_factory
from app.core.config import get_settings
from app.db import session as dbsession
from app.main import create_app
from app.models import AIModel, AIProvider
from app.services.bootstrap import bootstrap_providers
from app.services.memlimit import MemoryRateLimiter
from tests.conftest import alembic_cfg, register
from tests.fakes import FakeAnthropic, FakeOpenAI
from tests.test_assistant import add_provider


@pytest.fixture
def sqlite_app(tmp_path, monkeypatch):
    """The exact cloud configuration: SQLite file, no Redis, inline execution, bootstrap."""
    url = f"sqlite:///{tmp_path / 'studio.db'}"
    s = get_settings()
    monkeypatch.setattr(s, "database_url", url)
    monkeypatch.setattr(s, "redis_url", "")
    monkeypatch.setattr(s, "storage_root", str(tmp_path / "storage"))
    monkeypatch.setattr(s, "bootstrap_anthropic_api_key", SecretStr("sk-ant-cloud-secret"))
    command.upgrade(alembic_cfg(url), "head")
    dbsession.get_engine.cache_clear()
    dbsession.get_sessionmaker.cache_clear()
    MemoryRateLimiter._counts.clear()
    fake = FakeAnthropic(reply="Bonjour depuis le cloud")
    import app.services.bootstrap as bs

    real = bs.bootstrap_providers
    monkeypatch.setattr(bs, "bootstrap_providers", lambda db: real(db, transport=fake.transport))
    app = create_app()  # real lifespan: bootstrap runs at startup
    app.dependency_overrides[get_transport_factory] = lambda: lambda p: fake.transport
    with TestClient(app) as c:
        yield c, fake
    dbsession.get_engine().dispose()
    dbsession.get_engine.cache_clear()
    dbsession.get_sessionmaker.cache_clear()


def test_cloud_mode_works_end_to_end_without_redis_or_admin(sqlite_app):
    c, fake = sqlite_app
    h = c.get("/api/v1/admin/health").json()
    assert h["status"] == "ok" and h["checks"]["database"]["dialect"] == "sqlite"
    assert h["checks"]["redis"]["status"] == "ok" and "disabled" in h["checks"]["redis"]["mode"]
    assert h["ai"]["models_available"] == 1  # configured by the bootstrap, no admin step

    g = register(c)
    r = c.post("/api/v1/assistant/chat", json={"message": "Salut"}, headers=g["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["reply"]["content"] == "Bonjour depuis le cloud"
    sent = {k.lower(): v for k, v in fake.requests[-1]["headers"].items()}
    assert "sk-ant-cloud-secret" in (sent.get("x-api-key") or sent["authorization"])
    cid = r.json()["conversation_id"]
    # history and deletion with SQLite foreign keys (cascade) switched on
    assert (
        len(
            c.get(f"/api/v1/assistant/conversations/{cid}", headers=g["headers"]).json()["messages"]
        )
        == 2
    )
    assert (
        c.delete(f"/api/v1/assistant/conversations/{cid}", headers=g["headers"]).status_code == 204
    )
    with dbsession.get_engine().connect() as conn:
        assert conn.execute(text("select count(*) from messages")).scalar() == 0


def test_bootstrap_is_idempotent_and_keeps_the_key_encrypted(db, engine, monkeypatch):
    fake = FakeAnthropic()
    monkeypatch.setattr(get_settings(), "bootstrap_anthropic_api_key", SecretStr("sk-ant-first"))
    assert bootstrap_providers(db, transport=fake.transport)["enabled"] == ["claude-opus-5-5"]
    monkeypatch.setattr(get_settings(), "bootstrap_anthropic_api_key", SecretStr("sk-ant-rotated"))
    bootstrap_providers(db, transport=fake.transport)
    providers = db.scalars(select(AIProvider)).all()
    assert len(providers) == 1 and providers[0].api_key == "sk-ant-rotated"
    assert len(db.scalars(select(AIModel)).all()) == 1
    with engine.connect() as conn:
        raw = conn.execute(text("select api_key from ai_providers")).scalar()
    assert "sk-ant" not in raw


def test_bootstrap_failure_does_not_crash(db, monkeypatch):
    monkeypatch.setattr(get_settings(), "bootstrap_anthropic_api_key", SecretStr("sk-ant-bad"))
    out = bootstrap_providers(db, transport=FakeAnthropic(fail_with=401).transport)
    assert out == {"status": "error", "error": "provider_auth"}
    monkeypatch.setattr(get_settings(), "bootstrap_anthropic_api_key", None)
    assert bootstrap_providers(db)["status"] == "skipped"


def test_server_wide_daily_budget_falls_back_to_local(client, admin, providers, monkeypatch):
    monkeypatch.setattr(get_settings(), "global_daily_cloud_requests", 1)
    add_provider(client, admin, providers, "anthropic", FakeAnthropic(), priority=1)
    add_provider(client, admin, providers, "ollama", FakeOpenAI(), priority=2)
    a, b = register(client), register(client)
    r1 = client.post("/api/v1/assistant/chat", json={"message": "x"}, headers=a["headers"])
    r2 = client.post("/api/v1/assistant/chat", json={"message": "y"}, headers=b["headers"])
    assert r1.json()["reply"]["meta"]["provider"] == "anthropic"
    assert r2.json()["reply"]["meta"]["provider"] == "ollama"  # other guest, budget spent


def test_new_devices_are_rate_limited_per_network(client, monkeypatch):
    monkeypatch.setattr(get_settings(), "registrations_per_ip_hour", 2)
    monkeypatch.setattr(get_settings(), "client_ip_header", "Fly-Client-IP")
    register(client)
    register(client)
    r = client.post(
        "/api/v1/devices/register",
        json={"installation_id": "f" * 32, "platform": "android", "locale": "fr"},
    )
    assert r.status_code == 429
    ok = client.post(  # another network (as reported by the platform proxy) is not affected
        "/api/v1/devices/register",
        json={"installation_id": "e" * 32, "platform": "android", "locale": "fr"},
        headers={"Fly-Client-IP": "203.0.113.9"},
    )
    assert ok.status_code == 201


def test_memory_limiter_windows():
    MemoryRateLimiter._counts.clear()
    m = MemoryRateLimiter()
    assert [m.hit("k", 2, 60)[0] for _ in range(3)] == [True, True, False]
    m.add_cloud_use("u")
    assert m.cloud_used_today("u") == 1 and m.cloud_used_today_all() == 1
