"""Values crossing the model boundary, without world mutation or credentials."""

import asyncio
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any, Protocol

type State = Mapping[str, Any] | str


class FailureCode(StrEnum):
    UNCONFIGURED = "unconfigured"
    AUTHENTICATION = "authentication"
    INVALID_REQUEST = "invalid_request"
    INVALID_RESPONSE = "invalid_response"
    UNGROUNDED_RESPONSE = "ungrounded_response"
    CONTEXT_LIMIT = "context_limit"
    QUEUE_FULL = "queue_full"
    RATE_LIMIT = "rate_limit"
    OVERLOADED = "overloaded"
    TIMEOUT = "timeout"
    CANCELLED = "cancelled"
    CONNECTION = "connection"
    REFUSED = "refused"
    PROVIDER_ERROR = "provider_error"


@dataclass(frozen=True)
class ModelUsage:
    input_tokens: int | None = None
    output_tokens: int | None = None
    total_tokens: int | None = None
    requests: int = 0


@dataclass(frozen=True)
class ProviderLimitsSnapshot:
    """Safe current counters, containing neither credentials nor model content."""

    active_calls: int
    in_flight: int
    queued: int
    max_concurrency: int
    max_queue_size: int
    waiting_for_quota: int
    window_requests: int
    quota_window_seconds: float
    max_requests_per_window: int
    window_tokens: int
    estimated_tokens: int
    reported_tokens: int | None
    unknown_usage_requests: int
    max_tokens_per_window: int
    max_context_bytes: int
    max_output_tokens: int


@dataclass(frozen=True)
class ModelAccounting:
    """Admission estimates and known usage subtotal, never substituted for real usage."""

    estimated_tokens: int = 0
    reported_tokens: int | None = None
    unknown_usage_requests: int = 0
    # Sources a bounded fact-grounding review did not send; 0 for complete inputs.
    omitted_sources: int = 0


@dataclass(frozen=True)
class ModelFailure:
    code: FailureCode
    message: str
    retryable: bool = False
    status_code: int | None = None
    retry_after_seconds: float | None = None
    attempts: int = 0
    # Redacted, bounded provider diagnostics (request id, error body excerpt) for
    # technical records only. Player-facing text must keep using `message`.
    # An INVALID_RESPONSE detail is composed locally from enumerated values and
    # counts (e.g. finish_reason and token limits) and is kept in the usage ledger.
    detail: str | None = None


@dataclass(frozen=True)
class ModelResult[T]:
    payload: T | None
    provider: str
    model: str
    usage: ModelUsage = field(default_factory=ModelUsage)
    failure: ModelFailure | None = None
    accounting: ModelAccounting = field(default_factory=ModelAccounting)
    output_reference_legend: tuple[tuple[str, str], ...] = ()

    @property
    def ok(self) -> bool:
        return self.failure is None and self.payload is not None


class ModelCallCancelled(asyncio.CancelledError):
    """Cancellation still propagates, carrying safe accounting for sent attempts."""

    def __init__(self, result: ModelResult[Any], *, role: str | None = None) -> None:
        super().__init__("The model call was cancelled.")
        self.result = result
        self.role = role


class DecisionProvider(Protocol):
    async def choose(
        self, state: State, question: str, options: Sequence[str]
    ) -> ModelResult[str]: ...

    async def aclose(self) -> None: ...


class CompletionProvider(Protocol):
    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]: ...

    async def aclose(self) -> None: ...
