"""Task-local runtime stages: one send, checked after provider waits."""

from collections.abc import Awaitable, Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar

StageSendGuard = Callable[[], Awaitable[None]]
_send_guard: ContextVar[StageSendGuard | None] = ContextVar("model_stage_send_guard", default=None)


@contextmanager
def guarded_stage(guard: StageSendGuard) -> Iterator[None]:
    """Delegate recovery to the stage owner; allow at most one actual request."""
    token = _send_guard.set(guard)
    try:
        yield
    finally:
        _send_guard.reset(token)


async def check_send_guard() -> None:
    guard = _send_guard.get()
    if guard is not None:
        await guard()


def guarded_attempt_limit() -> int | None:
    # A guarded stage may be deferred only before its first actual request.
    # Its owner, rather than provider retries, retains and recovers that stage.
    return 1 if _send_guard.get() is not None else None
