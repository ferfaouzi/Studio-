from collections.abc import Callable
from typing import Annotated

from fastapi import Depends


def get_transport_factory() -> Callable | None:
    """Overridden in tests to route provider HTTP traffic to a mock transport."""
    return None


TransportFactory = Annotated[Callable | None, Depends(get_transport_factory)]
