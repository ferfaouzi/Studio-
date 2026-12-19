from app.ai_gateway.adapters.anthropic import AnthropicAdapter
from app.ai_gateway.adapters.openai_compat import OpenAICompatAdapter

ADAPTERS = {
    "anthropic": AnthropicAdapter,
    "openai_compat": OpenAICompatAdapter,
}

__all__ = ["ADAPTERS", "AnthropicAdapter", "OpenAICompatAdapter"]
