from decimal import Decimal

from app.ai_gateway.types import Usage
from app.models import AIModel

_M = Decimal(1_000_000)


def estimate_cost(model: AIModel, usage: Usage) -> Decimal:
    """USD cost from per-million-token prices. Unknown prices (local models) cost 0."""
    cin = model.input_cost_per_mtok or Decimal(0)
    cout = model.output_cost_per_mtok or Decimal(0)
    return (cin * usage.input_tokens + cout * usage.output_tokens) / _M
