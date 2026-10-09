"""Values crossing the model boundary, without world mutation or credentials."""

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
    RATE_LIMIT = "rate_limit"
    OVERLOADED = "overloaded"
    TIMEOUT = "timeout"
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
class ModelFailure:
    code: FailureCode
    message: str
    retryable: bool = False
    status_code: int | None = None
    retry_after_seconds: float | None = None
    attempts: int = 0


@dataclass(frozen=True)
class ModelResult[T]:
    payload: T | None
    provider: str
    model: str
    usage: ModelUsage = field(default_factory=ModelUsage)
    failure: ModelFailure | None = None

    @property
    def ok(self) -> bool:
        return self.failure is None and self.payload is not None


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
