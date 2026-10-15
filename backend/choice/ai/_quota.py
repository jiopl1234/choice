"""Single-loop admission: bounded pending calls and bounded active workers."""

import asyncio
import time
from collections import deque
from dataclasses import dataclass

from .config import ProviderConfig
from .types import FailureCode, ModelFailure, ModelUsage, ProviderLimitsSnapshot


class AdmissionRejected(Exception):
    def __init__(self, failure: ModelFailure) -> None:
        self.failure = failure
        super().__init__(failure.message)


@dataclass(eq=False)
class Reservation:
    sent_at: float
    estimated_tokens: int
    sent: bool = False
    finished: bool = False
    usage: ModelUsage | None = None

    @property
    def tokens(self) -> int:
        if self.usage is None:
            return self.estimated_tokens
        if self.usage.total_tokens is not None:
            return self.usage.total_tokens
        # Partial usage cannot prove a smaller bill than the reservation.
        partial = (self.usage.input_tokens or 0) + (self.usage.output_tokens or 0)
        return max(self.estimated_tokens, partial)


class Quota:
    def __init__(self, config: ProviderConfig) -> None:
        self.config = config
        self.active_calls = 0
        self.in_flight = 0
        self.waiting_for_quota = 0
        self._queue: deque[object] = deque()
        self._reservation_queue: deque[object] = deque()
        self._entries: list[Reservation] = []
        self._changed = asyncio.Event()

    def _notify(self) -> None:
        self._changed.set()
        self._changed = asyncio.Event()

    async def acquire_call(self) -> None:
        if not self._queue and self.active_calls < self.config.max_concurrency:
            self.active_calls += 1
            return
        if len(self._queue) >= self.config.max_queue_size:
            raise AdmissionRejected(
                ModelFailure(FailureCode.QUEUE_FULL, "The provider waiting queue is full.")
            )
        entry = object()
        self._queue.append(entry)
        try:
            while True:
                if self._queue[0] is entry and self.active_calls < self.config.max_concurrency:
                    self._queue.popleft()
                    self.active_calls += 1
                    self._notify()
                    return
                await self._changed.wait()
        finally:
            if entry in self._queue:
                self._queue.remove(entry)
                self._notify()

    def release_call(self) -> None:
        self.active_calls -= 1
        self._notify()

    def _prune(self) -> None:
        # The Windows monotonic clock may tick in 15.625 ms steps. Use the
        # high-resolution monotonic counter so a rounded tick cannot expire quota early.
        cutoff = time.perf_counter() - self.config.quota_window_seconds
        # An unresolved request remains reserved even if its send window expired.
        self._entries = [e for e in self._entries if not e.finished or e.sent_at > cutoff]

    async def reserve(self, estimated_tokens: int) -> Reservation:
        if estimated_tokens > self.config.max_tokens_per_window:
            raise AdmissionRejected(
                ModelFailure(
                    FailureCode.RATE_LIMIT,
                    "The complete request cannot fit the configured token window.",
                )
            )
        waiter = object()
        self._reservation_queue.append(waiter)
        self.waiting_for_quota += 1
        try:
            while True:
                # Active-call capacity bounds this queue. Preserve an older
                # complete request's turn while its required quota accumulates.
                if self._reservation_queue[0] is not waiter:
                    await self._changed.wait()
                    continue
                self._prune()
                if (
                    len(self._entries) < self.config.max_requests_per_window
                    and sum(e.tokens for e in self._entries) + estimated_tokens
                    <= self.config.max_tokens_per_window
                ):
                    entry = Reservation(time.perf_counter(), estimated_tokens)
                    self._entries.append(entry)
                    return entry
                expiries = [
                    e.sent_at + self.config.quota_window_seconds
                    for e in self._entries
                    if e.finished
                ]
                if not expiries:
                    await self._changed.wait()
                else:
                    delay = max(0.0, min(expiries) - time.perf_counter())
                    try:
                        async with asyncio.timeout(delay):
                            await self._changed.wait()
                    except TimeoutError:
                        pass
        finally:
            self.waiting_for_quota -= 1
            self._reservation_queue.remove(waiter)
            self._notify()

    def mark_sent(self, entry: Reservation) -> None:
        entry.sent = True
        entry.sent_at = time.perf_counter()
        self.in_flight += 1

    def finish(self, entry: Reservation, usage: ModelUsage) -> None:
        if entry.sent:
            self.in_flight -= 1
            entry.finished = True
            entry.usage = usage
        else:
            self._entries.remove(entry)
        self._notify()

    def snapshot(self) -> ProviderLimitsSnapshot:
        self._prune()
        known = [e.tokens for e in self._entries if e.usage and e.usage.total_tokens is not None]
        estimated = sum(
            e.tokens for e in self._entries if e.usage is None or e.usage.total_tokens is None
        )
        return ProviderLimitsSnapshot(
            self.active_calls,
            self.in_flight,
            len(self._queue),
            self.config.max_concurrency,
            self.config.max_queue_size,
            self.waiting_for_quota,
            sum(e.sent for e in self._entries),
            self.config.quota_window_seconds,
            self.config.max_requests_per_window,
            sum(e.tokens for e in self._entries),
            estimated,
            sum(known) if known else None,
            sum(
                e.finished and e.usage is not None and e.usage.total_tokens is None
                for e in self._entries
            ),
            self.config.max_tokens_per_window,
            self.config.max_context_bytes,
            self.config.max_output_tokens,
        )
