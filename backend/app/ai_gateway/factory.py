from app.ai_gateway import errors
from app.ai_gateway.adapters import ADAPTERS
from app.ai_gateway.types import ProviderAdapter
from app.models import AIProvider


def build_adapter(provider: AIProvider, transport=None) -> ProviderAdapter:
    """Instantiate the adapter for a provider row. `transport` lets tests inject a mock wire."""
    cls = ADAPTERS.get(provider.adapter)
    if cls is None:
        raise errors.ProviderBadRequest(f"unknown adapter '{provider.adapter}'")
    timeout = float(provider.config.get("timeout_seconds", 120))
    kw = dict(
        api_key=provider.api_key,
        base_url=provider.base_url,
        timeout=timeout,
        config=provider.config,
    )
    if transport is not None:
        if provider.adapter == "anthropic":
            import anthropic

            kw["http_client"] = anthropic.DefaultHttpxClient(transport=transport)
        else:
            kw["transport"] = transport
    return cls(**kw)
