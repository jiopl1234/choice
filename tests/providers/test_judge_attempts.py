"""Judge calls are bounded at the public completion and HTTP accounting seam."""

import json
from typing import Any

import httpx
import pytest
from choice.ai import FailureCode, LLMProvider, ProviderConfig

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
    "additionalProperties": False,
}


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "role",
    ["goodwill_judge", "goodwill_judge:batch", "goodwill_grounding", "goodwill_grounding:batch"],
)
@pytest.mark.parametrize("failure", ["rate_limit", "overload", "connection"])
async def test_judge_retryable_failure_sends_once_with_default_attempt_budget(
    role: str, failure: str
) -> None:
    bodies: list[dict[str, Any]] = []
    waits: list[float] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        if failure == "connection":
            raise httpx.ConnectError("private transport details", request=request)
        status = 429 if failure == "rate_limit" else 529
        return httpx.Response(status, headers={"retry-after": "0"}, json={"error": "wait"})

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    provider = LLMProvider(
        ProviderConfig("test-secret", "https://llm.invalid/v1", "test-model"),
        transport=httpx.MockTransport(respond),
        sleep=sleep,
    )
    try:
        result = await provider.complete(role, {}, "Write JSON.", SCHEMA)
        limits = provider.limits_snapshot()
    finally:
        await provider.aclose()

    expected_code = {
        "rate_limit": FailureCode.RATE_LIMIT,
        "overload": FailureCode.OVERLOADED,
        "connection": FailureCode.CONNECTION,
    }[failure]
    assert result.failure is not None and result.failure.code == expected_code
    assert result.failure.retryable
    assert "private transport details" not in repr(result)
    assert len(bodies) == result.usage.requests == result.failure.attempts == 1
    assert result.usage.total_tokens is None and result.accounting.reported_tokens is None
    assert result.accounting.unknown_usage_requests == limits.unknown_usage_requests == 1
    assert limits.window_requests == 1 and limits.in_flight == limits.active_calls == 0
    assert result.accounting.estimated_tokens == limits.estimated_tokens > 0
    assert waits == []


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["npc_dialogue:lin", "goodwill_judge_extra", "detection_verifier"])
@pytest.mark.parametrize("max_attempts", [1, 3])
async def test_other_roles_keep_configured_retry_budget_and_exact_usage(
    role: str, max_attempts: int
) -> None:
    sent = 0
    waits: list[float] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        if sent < 3:
            return httpx.Response(429, headers={"retry-after": "0"}, json={"error": "wait"})
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": '{"text":"好"}'}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            },
        )

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    provider = LLMProvider(
        ProviderConfig(
            "test-secret", "https://llm.invalid/v1", "test-model", max_attempts=max_attempts
        ),
        transport=httpx.MockTransport(respond),
        sleep=sleep,
    )
    try:
        result = await provider.complete(role, {}, "Write JSON.", SCHEMA)
        limits = provider.limits_snapshot()
    finally:
        await provider.aclose()

    assert result.ok == (max_attempts == 3)
    assert sent == result.usage.requests == limits.window_requests == max_attempts
    assert result.usage.total_tokens is None
    assert result.accounting.reported_tokens == (12 if max_attempts == 3 else None)
    assert result.accounting.unknown_usage_requests == (2 if max_attempts == 3 else 1)
    assert limits.unknown_usage_requests == result.accounting.unknown_usage_requests
    assert limits.in_flight == limits.active_calls == 0
    assert waits == [0.0] * (max_attempts - 1)
