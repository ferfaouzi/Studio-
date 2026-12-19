"""Tests run against a real PostgreSQL database, migrated with Alembic."""

import os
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

from app.db.base import Base  # noqa: E402
from app.db.session import get_db  # noqa: E402
from app.main import create_app  # noqa: E402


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
def client(engine, db):
    app = create_app()
    Session = sessionmaker(bind=engine, expire_on_commit=False)

    def _get_db():
        s = Session()
        try:
            yield s
            s.commit()
        except Exception:
            s.rollback()
            raise
        finally:
            s.close()

    app.dependency_overrides[get_db] = _get_db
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
