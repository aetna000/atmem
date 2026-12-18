from __future__ import annotations

from typing import TYPE_CHECKING

from atmem.graph import GraphIndex
from atmem.media import MediaObservationEnvelope
from atmem.memory import Memory

if TYPE_CHECKING:
    from atmem.async_memory import AsyncMemory

__all__ = [
    "AsyncMemory",
    "GraphIndex",
    "Memory",
    "MediaObservationEnvelope",
]


def __getattr__(name: str):
    # Loaded on first use so `import atmem` stays light and never pulls in
    # asyncio (and with it ssl) for synchronous users.
    if name == "AsyncMemory":
        from atmem.async_memory import AsyncMemory

        return AsyncMemory
    raise AttributeError(f"module 'atmem' has no attribute {name!r}")
