"""A single finite retry owner and safe failure classification."""

import asyncio
import math
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from email.utils import parsedate_to_datetime
from typing import TypeVar

from .config import ProviderConfig
from .types import FailureCode, ModelFailure, ModelResult, ModelUsage

T = TypeVar("T")
Sleep = Callable[[float], Awaitable[None]]


def retry_after(headers: Mapping[str, str]) -> float | None:
    for name, multiplier in (("retry-after-ms", 0.001), ("retry-after", 1.0)):
        raw = headers.get(name)
        if raw is None:
            continue
        try:
            delay = float(raw) * multiplier
        except ValueError:
            if name != "retry-after":
                continue
            try:
                delay = parsedate_to_datetime(raw).timestamp() - time.time()
            except (ValueError, TypeError, OverflowError):
                continue
        if math.isfinite(delay) and delay >= 0:
            return delay
    return None


def http_failure(status: int, headers: Mapping[str, str]) -> ModelFailure:
    if status in (401, 403):
        code, retryable, message = (
            FailureCode.AUTHENTICATION,
            False,
            "Provider authentication failed.",
        )
    elif status in (400, 404, 422):
        code, retryable, message = (
            FailureCode.INVALID_REQUEST,
            False,
            "The provider rejected the request.",
        )
    elif status == 429:
        code, retryable, message = (
            FailureCode.RATE_LIMIT,
            True,
            "The provider rate limit was reached.",
        )
    elif status >= 500:
        code, retryable, message = (
            FailureCode.OVERLOADED,
            True,
            "The provider is temporarily unavailable.",
        )
    elif status == 408:
        code, retryable, message = FailureCode.TIMEOUT, True, "The provider request timed out."
    else:
        code, retryable, message = FailureCode.PROVIDER_ERROR, False, "The provider request failed."
    return ModelFailure(code, message, retryable, status, retry_after(headers))


def failed(
    provider: str, model: str, failure: ModelFailure, usage: ModelUsage | None = None
) -> ModelResult[T]:
    return ModelResult(None, provider, model, usage or ModelUsage(), failure)


class Calls:
    def __init__(self, config: ProviderConfig, *, sleep: Sleep = asyncio.sleep) -> None:
        self.config = config
        self.sleep = sleep
        self._slots = asyncio.Semaphore(config.max_concurrency)

    async def run(
        self, call: Callable[[], Awaitable[ModelResult[T]]], *, provider: str, model: str
    ) -> ModelResult[T]:
        attempts = 0
        deadline = asyncio.get_running_loop().time() + self.config.timeout_seconds
        try:
            async with asyncio.timeout(self.config.timeout_seconds):
                for attempt in range(1, self.config.max_attempts + 1):
                    async with self._slots:
                        attempts = attempt
                        result = await call()
                    result = replace(
                        result,
                        usage=replace(result.usage, requests=attempt),
                        failure=replace(result.failure, attempts=attempt)
                        if result.failure
                        else None,
                    )
                    if (
                        result.failure is None
                        or not result.failure.retryable
                        or attempt == self.config.max_attempts
                    ):
                        return result
                    delay = result.failure.retry_after_seconds
                    delay = delay if delay is not None else min(0.5 * 2 ** (attempt - 1), 5.0)
                    # Do not retry early when the server's delay exceeds this call's budget.
                    if delay >= deadline - asyncio.get_running_loop().time():
                        return result
                    await self.sleep(delay)
        except TimeoutError:
            return failed(
                provider,
                model,
                ModelFailure(
                    FailureCode.TIMEOUT,
                    "The model call deadline was reached.",
                    True,
                    attempts=attempts,
                ),
                ModelUsage(requests=attempts),
            )
        raise AssertionError("ProviderConfig requires at least one attempt.")
