"""Role owners share the session's single bounded model scheduler."""

from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from choice.scheduling import RuntimeScheduler, ScheduledJob

T = TypeVar("T")


class RuntimeTasks:
    def __init__(self, scheduler: RuntimeScheduler) -> None:
        self.scheduler = scheduler
        self.closed = False

    @property
    def pending(self) -> dict[str, ScheduledJob]:
        return {key: job for key, job in self.scheduler.jobs.items() if job.owner is self}

    def submit(
        self,
        key: str,
        work: Callable[[], Awaitable[T]],
        completed: Callable[[T], Awaitable[bool | None]],
        *,
        role: str,
        valid: Callable[[], bool] | None = None,
        on_expired: Callable[[], None] | None = None,
    ) -> bool:
        erased_work: Callable[[], Awaitable[Any]] = work
        erased_completed: Callable[[Any], Awaitable[bool | None]] = completed
        return self.scheduler.submit(
            self, key, role, erased_work, erased_completed, valid, on_expired
        )

    def invalidate(self, event_id: str) -> None:
        for key, job in self.pending.items():
            if key.startswith(event_id + ":"):
                self.scheduler.cancel(job)

    async def aclose(self) -> None:
        self.closed = True
        for job in self.pending.values():
            self.scheduler.cancel(job)
