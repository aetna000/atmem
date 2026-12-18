"""``AsyncMemory``: the asyncio counterpart of :class:`atmem.Memory`.

Mirrors Mem0's ``AsyncMemory``::

    from atmem import AsyncMemory

    async with AsyncMemory() as memory:
        await memory.add("I am allergic to peanuts.", user_id="alex")
        hits = await memory.search("what food should I avoid?", user_id="alex")

Thread safety: a ``Memory`` owns one SQLite connection, and Python's sqlite3
connections may only be used from the thread that created them. A plain
``asyncio.to_thread`` call would hop between thread-pool workers, so each
``AsyncMemory`` instead owns a dedicated single worker thread: the ``Memory``
is created on that thread and every call runs there, in submission order.
Calls on one instance are therefore serialized (SQLite serializes writers
anyway) while the event loop stays free. Use separate instances for parallel
readers; they share the database file safely through WAL and AtMem's
transaction locks.
"""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import functools
from pathlib import Path
from typing import Any

from atmem.memory import Memory

_MIRRORED = (
    "add",
    "search",
    "get",
    "get_all",
    "update",
    "delete",
    "delete_all",
    "history",
    "reset",
    "remember",
    "recall",
    "list",
    "forget",
    "forget_record",
    "forget_records",
    "correct_record",
    "build_persona",
    "build_recall_block",
    "verify",
    "audit",
)


class AsyncMemory:
    """Async facade over one :class:`Memory` pinned to a dedicated thread."""

    def __init__(self, path: str | Path | None = None, **options: Any) -> None:
        self._executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="atmem-async")
        try:
            self._memory: Memory = self._executor.submit(
                functools.partial(Memory, path, **options)
            ).result()
        except BaseException:
            self._executor.shutdown(wait=False)
            raise
        self._closed = False

    @property
    def sync(self) -> Memory:
        """The underlying engine (only call it from the worker thread)."""
        return self._memory

    async def _call(self, name: str, *args: Any, **kwargs: Any) -> Any:
        if self._closed:
            raise RuntimeError("AsyncMemory is closed")
        loop = asyncio.get_running_loop()
        method = getattr(self._memory, name)
        return await loop.run_in_executor(
            self._executor, functools.partial(method, *args, **kwargs)
        )

    async def add(self, messages: Any, **kwargs: Any) -> dict[str, Any]:
        return await self._call("add", messages, **kwargs)

    async def search(self, query: str, **kwargs: Any) -> dict[str, Any]:
        return await self._call("search", query, **kwargs)

    async def get(self, memory_id: str) -> dict[str, Any] | None:
        return await self._call("get", memory_id)

    async def get_all(self, **kwargs: Any) -> dict[str, Any]:
        return await self._call("get_all", **kwargs)

    async def update(self, memory_id: str, data: str, **kwargs: Any) -> dict[str, Any]:
        return await self._call("update", memory_id, data, **kwargs)

    async def delete(self, memory_id: str) -> dict[str, Any]:
        return await self._call("delete", memory_id)

    async def delete_all(self, **kwargs: Any) -> dict[str, Any]:
        return await self._call("delete_all", **kwargs)

    async def history(self, memory_id: str) -> list[dict[str, Any]]:
        return await self._call("history", memory_id)

    async def reset(self) -> dict[str, Any]:
        return await self._call("reset")

    def __getattr__(self, name: str) -> Any:
        if name in _MIRRORED:
            async def mirrored(*args: Any, **kwargs: Any) -> Any:
                return await self._call(name, *args, **kwargs)

            mirrored.__name__ = name
            return mirrored
        raise AttributeError(name)

    async def close(self) -> None:
        if self._closed:
            return
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(self._executor, self._memory.close)
        finally:
            self._closed = True
            self._executor.shutdown(wait=True)

    async def __aenter__(self) -> "AsyncMemory":
        return self

    async def __aexit__(self, *exc_info: Any) -> None:
        await self.close()
