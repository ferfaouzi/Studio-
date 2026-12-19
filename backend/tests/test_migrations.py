from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, inspect

import app.models  # noqa: F401
from app.db.base import Base
from tests.conftest import alembic_cfg

EXPECTED = {
    "users",
    "devices",
    "projects",
    "project_versions",
    "conversations",
    "messages",
    "files",
    "agents",
    "agent_permissions",
    "tasks",
    "task_logs",
    "ai_providers",
    "ai_models",
    "provider_capabilities",
    "memories",
    "usage_logs",
    "subscriptions",
    "audit_logs",
    "build_artifacts",
    "execution_environments",
    "synchronization_jobs",
}


def test_all_21_entities_exist(engine):
    tables = set(inspect(engine).get_table_names())
    assert EXPECTED <= tables
    assert len(EXPECTED) == 21


def test_migrations_match_models(engine):
    with engine.connect() as c:
        diff = compare_metadata(MigrationContext.configure(c), Base.metadata)
    assert diff == []


def test_every_foreign_key_column_is_indexed(engine):
    """Unindexed FKs make cascading deletes and ownership lookups scan whole tables."""
    insp = inspect(engine)
    missing = []
    for t in EXPECTED:
        leading = {ix["column_names"][0] for ix in insp.get_indexes(t)}
        leading |= {u["column_names"][0] for u in insp.get_unique_constraints(t)}
        missing += [
            f"{t}.{fk['constrained_columns'][0]}"
            for fk in insp.get_foreign_keys(t)
            if fk["constrained_columns"][0] not in leading
        ]
    assert missing == [], missing


def _tables(url: str) -> set[str]:
    eng = create_engine(url)
    try:
        return set(inspect(eng).get_table_names())
    finally:
        eng.dispose()


def test_sqlite_local_store_migrates(tmp_path):
    """The same migrations build the offline SQLite store used by the clients' local mode."""
    url = f"sqlite:///{tmp_path / 'local.db'}"
    command.upgrade(alembic_cfg(url), "head")
    assert EXPECTED <= _tables(url)
    command.downgrade(alembic_cfg(url), "base")
    assert _tables(url) <= {"alembic_version"}
