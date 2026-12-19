import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from app.models import (
    AIModel,
    AIProvider,
    Conversation,
    Message,
    Project,
    ProviderCapability,
    Task,
    TaskLog,
    User,
)
from app.models.enums import Capability, MessageRole, TaskStatus


def test_uuid_ids_and_cascade(db):
    u = User()
    db.add(u)
    db.flush()
    p = Project(owner_id=u.id, name="Demo")
    db.add(p)
    db.flush()
    t = Task(owner_id=u.id, project_id=p.id, kind="build")
    db.add(t)
    db.flush()
    db.add(TaskLog(task_id=t.id, seq=1, message="started"))
    db.commit()
    assert len(str(u.id)) == 36
    db.delete(u)
    db.commit()
    assert db.execute(text("select count(*) from task_logs")).scalar() == 0


def test_status_check_constraint_rejects_unknown_values(db):
    u = User()
    db.add(u)
    db.flush()
    db.execute(text("savepoint s"))
    with pytest.raises(IntegrityError):
        db.execute(
            text(
                "insert into tasks (id, owner_id, kind, status, input, attempt, max_attempts,"
                " requires_approval)"
                " values (gen_random_uuid(), :o, 'x', 'bogus', '{}', 0, 3, false)"
            ),
            {"o": u.id},
        )
    db.rollback()


def test_provider_api_key_encrypted_at_rest(db):
    prov = AIProvider(
        slug="anthropic", display_name="Anthropic", adapter="anthropic", api_key="sk-test-secret"
    )
    db.add(prov)
    db.commit()
    raw = db.execute(text("select api_key from ai_providers")).scalar()
    assert "sk-test-secret" not in raw
    db.expire_all()
    assert db.get(AIProvider, prov.id).api_key == "sk-test-secret"


def test_capabilities_and_messages(db):
    u = User()
    prov = AIProvider(slug="local", display_name="Local", adapter="llamacpp", is_local=True)
    db.add_all([u, prov])
    db.flush()
    m = AIModel(provider_id=prov.id, model_key="qwen-small", display_name="Qwen small")
    db.add(m)
    db.flush()
    db.add(ProviderCapability(model_id=m.id, capability=Capability.text, verified=True))
    c = Conversation(owner_id=u.id)
    db.add(c)
    db.flush()
    db.add(Message(conversation_id=c.id, seq=1, role=MessageRole.user, content="مرحبا"))
    db.commit()
    db.expire_all()
    assert db.get(Conversation, c.id).messages[0].content == "مرحبا"
    assert db.get(AIModel, m.id).capabilities[0].capability is Capability.text
    assert Task(owner_id=u.id, kind="x").status in (None, TaskStatus.queued)
