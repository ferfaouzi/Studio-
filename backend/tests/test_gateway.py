from decimal import Decimal

import pytest

from app.ai_gateway import errors, health
from app.ai_gateway.adapters import AnthropicAdapter, OpenAICompatAdapter
from app.ai_gateway.cost import estimate_cost
from app.ai_gateway.discovery import discover
from app.ai_gateway.router import Gateway
from app.ai_gateway.types import ChatMessage, ChatRequest, StreamDone, TextDelta, Usage
from app.models import AIModel, AIProvider, User
from app.models.enums import Capability
from tests.fakes import FakeAnthropic, FakeOpenAI

HELLO = [ChatMessage("user", "Bonjour")]


def anthropic_adapter(fake, **cfg):
    import anthropic

    return AnthropicAdapter(
        api_key="sk-test",
        config=cfg,
        http_client=anthropic.DefaultHttpxClient(transport=fake.transport),
    )


def test_anthropic_adapter_streams_through_official_sdk():
    fake = FakeAnthropic(reply="Bonjour à vous")
    events = list(
        anthropic_adapter(fake).stream(
            ChatRequest("claude-opus-5-5", HELLO, system="sys", effort="high")
        )
    )
    assert "".join(e.text for e in events if isinstance(e, TextDelta)) == "Bonjour à vous"
    done = events[-1]
    assert isinstance(done, StreamDone) and done.result.usage == Usage(12, 3)
    sent = fake.requests[0]
    assert sent["body"]["system"] == "sys"
    assert sent["body"]["output_config"] == {"effort": "high"}
    # refusal fallbacks are on by default for Opus 5.5
    assert sent["body"]["fallbacks"] == "default"
    assert "server-side-fallback-2026-07-01" in sent["headers"]["anthropic-beta"]
    assert "thinking" not in sent["body"]  # Opus 5.5 runs adaptive thinking by default


def test_anthropic_refusal_and_auth_errors_are_mapped():
    with pytest.raises(errors.ProviderRefused):
        anthropic_adapter(FakeAnthropic(refuse=True)).chat(ChatRequest("claude-opus-5-5", HELLO))
    with pytest.raises(errors.ProviderAuthError):
        anthropic_adapter(FakeAnthropic(fail_with=401)).chat(ChatRequest("claude-opus-5-5", HELLO))
    with pytest.raises(errors.ProviderUnavailable):
        anthropic_adapter(FakeAnthropic(fail_with=529)).chat(ChatRequest("claude-opus-5-5", HELLO))
    with pytest.raises(errors.ProviderAuthError):
        AnthropicAdapter(api_key=None)


def test_anthropic_model_discovery_reads_declared_capabilities():
    (m,) = anthropic_adapter(FakeAnthropic()).list_models()
    assert m.key == "claude-opus-5-5" and m.context_window == 1_000_000
    assert {Capability.vision, Capability.documents, Capability.streaming} <= m.capabilities
    assert Capability.image_generation not in m.capabilities


def test_openai_compat_chat_stream_and_errors():
    fake = FakeOpenAI(reply="un deux trois")
    a = OpenAICompatAdapter(
        api_key=None, base_url="http://localhost:11434/v1", transport=fake.transport
    )
    r = a.chat(ChatRequest("qwen3:4b", HELLO, system="sys"))
    assert r.text == "un deux trois" and r.usage == Usage(9, 5)
    assert fake.requests[0]["messages"][0] == {"role": "system", "content": "sys"}
    events = list(a.stream(ChatRequest("qwen3:4b", HELLO)))
    assert [e.text for e in events[:-1]] == ["un ", "deux ", "trois"]
    assert events[-1].result.usage.output_tokens == 3
    for status, exc in [
        (401, errors.ProviderAuthError),
        (429, errors.ProviderRateLimited),
        (500, errors.ProviderUnavailable),
        (400, errors.ProviderBadRequest),
    ]:
        bad = OpenAICompatAdapter(
            api_key="k", base_url="http://x/v1", transport=FakeOpenAI(fail_with=status).transport
        )
        with pytest.raises(exc):
            bad.chat(ChatRequest("m", HELLO))
    slow = OpenAICompatAdapter(
        api_key="k", base_url="http://x/v1", transport=FakeOpenAI(timeout=True).transport
    )
    with pytest.raises(errors.ProviderTimeout):
        list(slow.stream(ChatRequest("m", HELLO)))


def test_cost_estimation():
    m = AIModel(input_cost_per_mtok=Decimal("4"), output_cost_per_mtok=Decimal("20"))
    assert estimate_cost(m, Usage(1_000_000, 500_000)) == Decimal("14")
    assert estimate_cost(AIModel(), Usage(10, 10)) == 0


# -- router -----------------------------------------------------------------------
def _setup(db, fakes: dict, *, priority=None):
    """Create providers for each fake, discover their models, return {slug: AIModel}."""
    out = {}
    for i, (slug, fake) in enumerate(fakes.items()):
        is_anthropic = isinstance(fake, FakeAnthropic)
        p = AIProvider(
            slug=slug,
            display_name=slug,
            adapter="anthropic" if is_anthropic else "openai_compat",
            base_url=None if is_anthropic else "http://local/v1",
            api_key="sk" if is_anthropic else None,
            is_local=not is_anthropic,
            priority=(priority or {}).get(slug, i),
        )
        db.add(p)
        db.flush()
        real = fake.fail_with
        fake.fail_with = None  # discovery must succeed
        (m,) = discover(db, p, _adapter_for(p, fake))
        fake.fail_with = real
        if hasattr(fake, "calls"):
            fake.calls = 0
        out[slug] = m
    db.commit()
    return out


def _adapter_for(p, fake):
    from app.ai_gateway.factory import build_adapter

    return build_adapter(p, transport=fake.transport)


def _gw(db, fakes):
    return Gateway(db, transport_factory=lambda p: fakes[p.slug].transport, sleep=lambda s: None)


@pytest.fixture
def user(db):
    u = User()
    db.add(u)
    db.commit()
    return u


def test_router_falls_back_to_next_provider_after_retries(db, user):
    fakes = {"cloud": FakeAnthropic(fail_with=500), "local": FakeOpenAI()}
    models = _setup(db, fakes)
    served = _gw(db, fakes).chat(HELLO, user_id=user.id)
    assert served.provider.slug == "local" and served.attempts == 3  # 2 tries + fallback
    assert models["cloud"].provider.health["consecutive_failures"] == 2


def test_router_retries_transient_error_on_same_provider(db, user):
    fakes = {"local": FakeOpenAI(fail_with=503, fail_times=1)}
    _setup(db, fakes)
    served = _gw(db, fakes).chat(HELLO, user_id=user.id)
    assert served.provider.slug == "local" and served.attempts == 2


def test_explicit_model_uses_its_fallback_chain_only(db, user):
    fakes = {"cloud": FakeAnthropic(fail_with=401), "local": FakeOpenAI()}
    models = _setup(db, fakes)
    gw = _gw(db, fakes)
    with pytest.raises(errors.ProviderAuthError):  # no fallback configured: honest failure
        gw.chat(HELLO, user_id=user.id, model_id=models["cloud"].id)
    models["cloud"].fallback_model_id = models["local"].id
    db.commit()
    served = gw.chat(HELLO, user_id=user.id, model_id=models["cloud"].id)
    assert served.provider.slug == "local"


def test_bad_request_is_not_retried_elsewhere(db, user):
    fakes = {"a": FakeOpenAI(fail_with=400), "b": FakeOpenAI()}
    _setup(db, fakes)
    with pytest.raises(errors.ProviderBadRequest):
        _gw(db, fakes).chat(HELLO, user_id=user.id)
    assert fakes["b"].requests == []


def test_circuit_breaker_skips_failing_provider(db, user):
    fakes = {"a": FakeOpenAI(), "b": FakeOpenAI(reply="from b")}
    models = _setup(db, fakes)
    for _ in range(health.FAILURE_THRESHOLD):
        health.record_failure(models["a"].provider, "provider_unavailable")
    db.commit()
    served = _gw(db, fakes).chat(HELLO, user_id=user.id)
    assert served.provider.slug == "b" and fakes["a"].requests == []


def test_no_provider_configured_fails_clearly(db, user):
    with pytest.raises(errors.NoModelAvailable):
        Gateway(db).chat(HELLO, user_id=user.id)


def test_local_only_mode_excludes_cloud(db, user):
    fakes = {"cloud": FakeAnthropic(), "local": FakeOpenAI()}
    _setup(db, fakes)
    served = _gw(db, fakes).chat(HELLO, user_id=user.id, local_only=True)
    assert served.provider.slug == "local" and fakes["cloud"].requests == []


def test_stream_falls_back_only_before_first_token(db, user):
    fakes = {"cloud": FakeAnthropic(fail_with=503), "local": FakeOpenAI(reply="a b")}
    _setup(db, fakes)
    out = list(_gw(db, fakes).stream(HELLO, user_id=user.id))
    assert [e.text for e in out[:-1]] == ["a ", "b"]
    assert out[-1].provider.slug == "local"


def test_usage_is_logged_with_cost(db, user):
    fakes = {"cloud": FakeAnthropic()}
    models = _setup(db, fakes)
    models["cloud"].input_cost_per_mtok = Decimal("4")
    models["cloud"].output_cost_per_mtok = Decimal("20")
    db.commit()
    _gw(db, fakes).chat(HELLO, user_id=user.id)
    db.commit()
    from sqlalchemy import select

    from app.models import UsageLog

    log = db.scalar(select(UsageLog))
    assert log.input_tokens == 12 and log.cost_usd > 0
