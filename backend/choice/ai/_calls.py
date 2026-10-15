"""A single finite retry owner and safe failure classification."""

import asyncio
import json
import logging
import math
import time
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import replace
from email.utils import parsedate_to_datetime
from typing import TypeVar

from ._quota import AdmissionRejected, Quota
from ._send_guard import check_send_guard, guarded_attempt_limit
from .config import ProviderConfig
from .types import (
    FailureCode,
    ModelAccounting,
    ModelCallCancelled,
    ModelFailure,
    ModelResult,
    ModelUsage,
)

T = TypeVar("T")
Sleep = Callable[[float], Awaitable[None]]
_ACCESS_REJECTION_STATUSES = frozenset({401, 403, 451})
_ACCESS_REJECTION_COOLDOWN_SECONDS = 60.0
_REQUEST_ID_HEADERS = ("x-typesafe-request-id", "x-request-id", "request-id")
_DETAIL_SOURCE_LIMIT = 4096
_DETAIL_LIMIT = 400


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


def provider_detail(
    headers: Mapping[str, str], body: object = None, *, secret: str = ""
) -> str | None:
    """Bounded, secret-free provider diagnostics; keyed for technical records only."""
    parts: list[str] = []
    for name in _REQUEST_ID_HEADERS:
        request_id = headers.get(name)
        if request_id:
            parts.append(f"request_id={request_id}")
            break
    # Include enough lookahead to redact a credential crossing the source boundary.
    source_limit = _DETAIL_SOURCE_LIMIT + len(secret)
    if isinstance(body, bytes | bytearray):
        text = bytes(body[:source_limit]).decode("utf-8", errors="replace")
    elif isinstance(body, str):
        text = body[:source_limit]
    elif body is None:
        text = ""
    else:
        try:
            text = json.dumps(body, ensure_ascii=False, default=str, separators=(",", ":"))[
                :source_limit
            ]
        except (TypeError, ValueError):
            text = ""
    if secret:
        text = text.replace(secret, "<redacted>")
    text = " ".join(text[:_DETAIL_SOURCE_LIMIT].split())
    if text:
        parts.append(f"body={text}")
    if not parts:
        return None
    detail = " ".join(parts)
    if secret:
        detail = detail.replace(secret, "<redacted>")
    if len(detail) > _DETAIL_LIMIT:
        detail = detail[:_DETAIL_LIMIT] + "…"
    return detail


def http_failure(
    status: int, headers: Mapping[str, str], body: object = None, *, secret: str = ""
) -> ModelFailure:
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
        code, retryable, message = FailureCode.TIMEOUT, False, "The provider request timed out."
    else:
        code, retryable, message = FailureCode.PROVIDER_ERROR, False, "The provider request failed."
    return ModelFailure(
        code,
        message,
        retryable,
        status,
        retry_after(headers),
        detail=provider_detail(headers, body, secret=secret),
    )


def failed(
    provider: str, model: str, failure: ModelFailure, usage: ModelUsage | None = None
) -> ModelResult[T]:
    return ModelResult(None, provider, model, usage or ModelUsage(), failure)


class Calls:
    def __init__(self, config: ProviderConfig, *, sleep: Sleep = asyncio.sleep) -> None:
        self.config = config
        self.sleep = sleep
        self.quota = Quota(config)
        self._access_failure: ModelFailure | None = None
        self._access_retry_at = 0.0
        self._access_probe_in_flight = False

    def _check_access(self) -> None:
        if self._access_failure is None:
            return
        remaining = self._access_retry_at - time.perf_counter()
        if remaining > 0 or self._access_probe_in_flight:
            raise AdmissionRejected(
                replace(
                    self._access_failure,
                    retry_after_seconds=max(remaining, 0.0),
                    attempts=0,
                )
            )

    def _start_access_attempt(self) -> bool:
        # Called after every await before sending, so queued callers cannot all
        # probe a refused endpoint when its cooldown expires.
        self._check_access()
        probe = self._access_failure is not None
        if probe:
            self._access_probe_in_flight = True
        return probe

    def _finish_access_attempt(
        self, failure: ModelFailure | None, *, probe: bool, provider: str = ""
    ) -> None:
        if failure is not None and failure.status_code in _ACCESS_REJECTION_STATUSES:
            self._access_failure = failure
            self._access_retry_at = time.perf_counter() + max(
                _ACCESS_REJECTION_COOLDOWN_SECONDS, failure.retry_after_seconds or 0.0
            )
            # The cooldown hides every later NPC call, so the one real response is
            # the only place an operator can learn why the service refused access.
            logging.getLogger(__name__).warning(
                "%s access rejected with HTTP %s; cooling down. %s",
                provider or "provider",
                failure.status_code,
                failure.detail or "no provider detail",
            )
        elif probe and (
            failure is None
            or failure.status_code is not None
            or failure.code in (FailureCode.INVALID_RESPONSE, FailureCode.REFUSED)
        ):
            # An actual non-access-rejection response releases the gate. Normal
            # response validation still decides the call's outcome.
            self._access_failure = None
        elif probe:
            self._access_retry_at = time.perf_counter() + _ACCESS_REJECTION_COOLDOWN_SECONDS

    async def run(
        self,
        call: Callable[[], Awaitable[ModelResult[T]]],
        *,
        provider: str,
        model: str,
        role: str | None = None,
        estimated_tokens: int = 0,
        attempt_limit: int | None = None,
    ) -> ModelResult[T]:
        if attempt_limit is not None and (type(attempt_limit) is not int or attempt_limit < 1):
            raise ValueError("The attempt limit must be a positive integer.")
        max_attempts = min(
            self.config.max_attempts,
            attempt_limit or self.config.max_attempts,
            guarded_attempt_limit() or self.config.max_attempts,
        )
        attempts = 0
        usages: list[ModelUsage] = []
        reserved_tokens = 0

        def accounted(result: ModelResult[T]) -> ModelResult[T]:
            def count(name: str) -> int | None:
                counts = [getattr(u, name) for u in usages]
                return sum(counts) if counts and all(c is not None for c in counts) else None

            known = [u.total_tokens for u in usages if u.total_tokens is not None]
            return replace(
                result,
                usage=ModelUsage(
                    count("input_tokens"), count("output_tokens"), count("total_tokens"), attempts
                ),
                failure=replace(result.failure, attempts=attempts) if result.failure else None,
                accounting=ModelAccounting(
                    reserved_tokens,
                    sum(known) if known else None,
                    sum(u.total_tokens is None for u in usages),
                ),
            )

        deadline = asyncio.get_running_loop().time() + self.config.timeout_seconds
        try:
            async with asyncio.timeout(self.config.timeout_seconds):
                self._check_access()
                await self.quota.acquire_call()
                try:
                    for attempt in range(1, max_attempts + 1):
                        self._check_access()
                        reservation = await self.quota.reserve(estimated_tokens)
                        try:
                            await check_send_guard()
                            if asyncio.get_running_loop().time() >= deadline:
                                raise TimeoutError
                            probe = self._start_access_attempt()
                        except BaseException:
                            # No attempt or token accounting exists before mark_sent.
                            self.quota.finish(reservation, ModelUsage())
                            raise
                        attempts = attempt
                        reserved_tokens += estimated_tokens
                        self.quota.mark_sent(reservation)
                        received: ModelUsage | None = None
                        try:
                            try:
                                result = await call()
                            except TimeoutError:
                                raise
                            except Exception:
                                # Once sent, an unexpected adapter/transport error
                                # must not escape into an outer zero-request fallback.
                                # Keep unknown usage and do not retry or expose details.
                                result = failed(
                                    provider,
                                    model,
                                    ModelFailure(
                                        FailureCode.PROVIDER_ERROR,
                                        "The model request could not be processed.",
                                    ),
                                )
                            received = result.usage
                            self._finish_access_attempt(
                                result.failure, probe=probe, provider=provider
                            )
                        finally:
                            if probe:
                                self._access_probe_in_flight = False
                                if received is None:
                                    # A cancelled or interrupted recovery probe
                                    # gives no evidence that access was restored.
                                    self._access_retry_at = (
                                        time.perf_counter() + _ACCESS_REJECTION_COOLDOWN_SECONDS
                                    )
                            usage = received or ModelUsage(requests=1)
                            usages.append(usage)
                            self.quota.finish(reservation, usage)
                        if asyncio.get_running_loop().time() >= deadline:
                            raise TimeoutError
                        result = accounted(result)
                        if (
                            probe
                            or result.failure is None
                            or not result.failure.retryable
                            or result.failure.code == FailureCode.TIMEOUT
                            or attempt == max_attempts
                        ):
                            return result
                        delay = result.failure.retry_after_seconds
                        delay = delay if delay is not None else min(0.5 * 2 ** (attempt - 1), 5.0)
                        # Do not retry early when the server's delay exceeds this call's budget.
                        if delay >= deadline - asyncio.get_running_loop().time():
                            return result
                        await self.sleep(delay)
                finally:
                    self.quota.release_call()
        except asyncio.CancelledError:
            raise ModelCallCancelled(
                accounted(
                    failed(
                        provider,
                        model,
                        ModelFailure(FailureCode.CANCELLED, "The model call was cancelled."),
                    )
                ),
                role=role,
            ) from None
        except AdmissionRejected as error:
            return accounted(failed(provider, model, error.failure))
        except TimeoutError:
            return accounted(
                failed(
                    provider,
                    model,
                    ModelFailure(
                        FailureCode.TIMEOUT,
                        "The model call deadline was reached.",
                        False,
                        attempts=attempts,
                    ),
                    ModelUsage(requests=attempts),
                )
            )
        raise AssertionError("ProviderConfig requires at least one attempt.")
