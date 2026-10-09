"""Bounded asynchronous model work; completed results return to the authority."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import TypeVar

T = TypeVar("T")


class RuntimeTasks:
    def __init__(self, capacity: int = 32) -> None:
        self.capacity = capacity
        self.pending: dict[str, asyncio.Task[None]] = {}
        self.inflight: set[asyncio.Task[None]] = set()
        self.closed = False

    def submit(
        self, key: str, work: Callable[[], Awaitable[T]], completed: Callable[[T], Awaitable[None]]
    ) -> bool:
        if self.closed or key in self.pending or len(self.inflight) >= self.capacity:
            return False

        async def run() -> None:
            try:
                result = await work()
                await completed(result)
            except asyncio.CancelledError:
                raise
            except Exception:
                logging.getLogger(__name__).exception("运行任务失败：%s", key)
            finally:
                current = asyncio.current_task()
                if self.pending.get(key) is current:
                    self.pending.pop(key, None)
                if current is not None:
                    self.inflight.discard(current)

        self.pending[key] = asyncio.create_task(run(), name=key)
        self.inflight.add(self.pending[key])
        return True

    def invalidate(self, event_id: str) -> None:
        for key, task in list(self.pending.items()):
            if key.startswith(event_id + ":"):
                self.pending.pop(key, None)
                task.cancel()

    async def aclose(self) -> None:
        self.closed = True
        tasks = list(self.inflight)
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.wait(tasks, timeout=1.0)
        self.pending.clear()
