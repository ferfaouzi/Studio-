"""Tests run against a real PostgreSQL database, migrated with Alembic."""

import os
import tempfile
import uuid

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

TEST_URL = os.environ.get(
    "STUDIO_TEST_DATABASE_URL", "postgresql+psycopg://studio:studio@localhost:5432/studio_test"
)
os.environ["STUDIO_DATABASE_URL"] = TEST_URL
os.environ["STUDIO_ENVIRONMENT"] = "test"
os.environ.setdefault("STUDIO_STORAGE_ROOT", tempfile.mkdtemp(prefix="studio-test-"))

from app.api.v1.assistant import get_limiter  # noqa: E402
from app.api.v1.gateway_dep import get_transport_factory  # noqa: E402
from app.db.base import Base  # noqa: E402
from app.db.session import get_session_factory  # noqa: E402
from app.main import create_app  # noqa: E402
from app.services.ratelimit import RateLimiter  # noqa: E402


def alembic_cfg(url: str) -> Config:
    cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    cfg.attributes["url"] = url
    return cfg


@pytest.fixture(scope="session")
def engine():
    eng = create_engine(TEST_URL)
    with eng.begin() as c:
        c.execute(text("DROP SCHEMA public CASCADE; CREATE SCHEMA public"))
    command.upgrade(alembic_cfg(TEST_URL), "head")
    yield eng
    eng.dispose()


@pytest.fixture
def db(engine):
    yield from _clean_session(engine)


def _clean_session(engine):
    with engine.begin() as c:
        names = ", ".join(t.name for t in Base.metadata.sorted_tables)
        c.execute(text(f"TRUNCATE {names} RESTART IDENTITY CASCADE"))
    s = sessionmaker(bind=engine, expire_on_commit=False)()
    try:
        yield s
    finally:
        s.close()


@pytest.fixture
def redis_client():
    import redis

    r = redis.Redis.from_url(os.environ.get("STUDIO_TEST_REDIS_URL", "redis://localhost:6379/15"))
    r.flushdb()
    yield r
    r.flushdb()
    r.close()


@pytest.fixture
def providers():
    """Maps provider slug -> fake server. Tests register fakes here."""
    return {}


@pytest.fixture
def client(engine, db, redis_client, providers):
    app = create_app(bootstrap=False)
    factory = sessionmaker(bind=engine, expire_on_commit=False)
    app.dependency_overrides[get_session_factory] = lambda: factory
    app.dependency_overrides[get_limiter] = lambda: RateLimiter(redis_client)
    app.dependency_overrides[get_transport_factory] = lambda: (
        lambda p: providers[p.slug].transport if p.slug in providers else None
    )
    with TestClient(app) as c:
        yield c


def register(client, platform="android", locale="fr"):
    r = client.post(
        "/api/v1/devices/register",
        json={
            "installation_id": uuid.uuid4().hex,
            "platform": platform,
            "locale": locale,
        },
    )
    assert r.status_code == 201, r.text
    data = r.json()
    data["headers"] = {"Authorization": f"Bearer {data['access_token']}"}
    return data


def make_admin(engine, user_id):
    with engine.begin() as c:
        c.execute(text("update users set is_admin = true where id = :i"), {"i": user_id})


@pytest.fixture
def admin(client, engine):
    a = register(client)
    make_admin(engine, a["user_id"])
    return a
