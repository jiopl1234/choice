"""Cancellation is observed at the actual external transport boundary."""

import asyncio
import json
from typing import Any

import httpx
import httpx2
import pytest
from choice.ai import (
    FailureCode,
    JevDecisionProvider,
    LLMProvider,
    ModelCallCancelled,
    ProviderConfig,
)

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
    "additionalProperties": False,
}


def completed_response() -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "test-model",
            "usage": {"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12},
            "choices": [{"finish_reason": "stop", "message": {"content": '{"text":"hello"}'}}],
        },
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["jev", "llm"])
async def test_caller_cancellation_propagates_and_releases_provider_capacity(kind: str) -> None:
    started = asyncio.Event()
    requests = 0

    async def reply(request: Any) -> Any:
        nonlocal requests
        requests += 1
        if requests == 1:
            started.set()
            await asyncio.Event().wait()
        if kind == "jev":
            return httpx2.Response(
                200,
                json={
                    "model": "test-model",
                    "usage": {},
                    "answers": {
                        "decision": {
                            "type": "choice",
                            "choice": "wait",
                            "confidence": 1.0,
                            "probabilities": {"wait": 1.0},
                        }
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "model": "test-model",
                "usage": {},
                "choices": [{"finish_reason": "stop", "message": {"content": '{"text":"hello"}'}}],
            },
        )

    config = ProviderConfig(
        api_key="test-provider-secret",
        base_url="https://provider.invalid/v1",
        model="test-model",
        max_concurrency=1,
    )
    provider: Any
    if kind == "jev":
        provider = JevDecisionProvider(config, transport=httpx2.MockTransport(reply))

        async def call() -> Any:
            return await provider.choose({"npc_id": "lin"}, "What should NPC lin do?", ["wait"])
    else:
        provider = LLMProvider(config, transport=httpx.MockTransport(reply))

        async def call() -> Any:
            return await provider.complete(
                "npc:lin",
                {},
                "Speak.",
                {
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                    "additionalProperties": False,
                },
            )

    task = asyncio.create_task(call())
    try:
        await asyncio.wait_for(started.wait(), 1)
        task.cancel("Authorization: Bearer test-provider-secret")
        with pytest.raises(ModelCallCancelled) as cancelled:
            await task
        assert isinstance(cancelled.value, asyncio.CancelledError)
        cancellation_result = cancelled.value.result
        assert cancellation_result.payload is None
        assert cancellation_result.provider == kind
        assert cancellation_result.model == "test-model"
        assert cancellation_result.usage.requests == 1
        assert cancellation_result.usage.total_tokens is None
        assert cancellation_result.accounting.estimated_tokens > 0
        assert cancellation_result.accounting.reported_tokens is None
        assert cancellation_result.accounting.unknown_usage_requests == 1
        assert cancelled.value.role == ("npc:lin" if kind == "llm" else None)
        assert cancellation_result.failure is not None
        assert cancellation_result.failure.code == FailureCode.CANCELLED
        assert cancellation_result.failure.attempts == 1
        assert cancellation_result.failure.retryable is False
        assert "test-provider-secret" not in str(cancelled.value)
        result = await asyncio.wait_for(call(), 1)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await provider.aclose()
    assert result.ok and requests == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["event_generator", "goodwill_judge"])
async def test_preparation_cancellation_keeps_actual_completion_role(role: str) -> None:
    started = asyncio.Event()
    bodies: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        started.set()
        await asyncio.Event().wait()
        raise AssertionError("This request must be cancelled.")

    provider = LLMProvider(
        ProviderConfig("test-secret", "https://provider.invalid/v1", "test-model"),
        transport=httpx.MockTransport(respond),
    )
    task = asyncio.create_task(provider.complete(role, {}, "Prepare JSON.", SCHEMA))
    try:
        await asyncio.wait_for(started.wait(), 1)
        task.cancel()
        with pytest.raises(ModelCallCancelled) as cancelled:
            await task
        assert json.loads(bodies[0]["messages"][0]["content"])["role"] == role
        assert cancelled.value.role == role
        assert cancelled.value.result.usage.requests == 1
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await provider.aclose()


@pytest.mark.asyncio
async def test_cancelling_provider_queue_does_not_invent_a_sent_request() -> None:
    started = asyncio.Event()
    release = asyncio.Event()
    sent = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        started.set()
        await release.wait()
        return completed_response()

    provider = LLMProvider(
        ProviderConfig(
            "test-secret", "https://provider.invalid/v1", "test-model", max_concurrency=1
        ),
        transport=httpx.MockTransport(respond),
    )
    first = asyncio.create_task(provider.complete("npc_dialogue", {}, "Speak.", SCHEMA))
    queued: asyncio.Task[Any] | None = None
    try:
        await asyncio.wait_for(started.wait(), 1)
        queued = asyncio.create_task(provider.complete("administrator", {}, "Plan.", SCHEMA))
        await asyncio.sleep(0)
        assert provider.limits_snapshot().queued == 1
        queued.cancel()
        with pytest.raises(ModelCallCancelled) as cancelled:
            await queued
        result = cancelled.value.result
        assert cancelled.value.role == "administrator"
        assert result.usage.requests == result.accounting.estimated_tokens == 0
        assert result.accounting.unknown_usage_requests == 0
        assert result.accounting.reported_tokens is None
        assert provider.limits_snapshot().queued == 0 and sent == 1
        release.set()
        completed = await first
        assert completed.ok and completed.usage.total_tokens == 12
    finally:
        release.set()
        tasks = [task for task in (first, queued) if task is not None]
        await asyncio.gather(*tasks, return_exceptions=True)
        await provider.aclose()


@pytest.mark.asyncio
async def test_cancelling_quota_wait_preserves_prior_reported_usage_without_new_charge() -> None:
    sent = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        return completed_response()

    provider = LLMProvider(
        ProviderConfig(
            "test-secret",
            "https://provider.invalid/v1",
            "test-model",
            max_requests_per_window=1,
        ),
        transport=httpx.MockTransport(respond),
    )
    waiting: asyncio.Task[Any] | None = None
    try:
        completed = await provider.complete("npc_dialogue", {}, "Speak.", SCHEMA)
        assert completed.usage.total_tokens == completed.accounting.reported_tokens == 12
        waiting = asyncio.create_task(provider.complete("administrator", {}, "Plan.", SCHEMA))
        await asyncio.sleep(0)
        assert provider.limits_snapshot().waiting_for_quota == 1
        waiting.cancel()
        with pytest.raises(ModelCallCancelled) as cancelled:
            await waiting
        result = cancelled.value.result
        assert result.usage.requests == result.accounting.estimated_tokens == 0
        assert result.accounting.unknown_usage_requests == 0
        assert result.accounting.reported_tokens is None
        limits = provider.limits_snapshot()
        assert limits.window_requests == sent == 1
        assert limits.reported_tokens == limits.window_tokens == 12
        assert limits.unknown_usage_requests == limits.waiting_for_quota == limits.active_calls == 0
    finally:
        if waiting is not None:
            waiting.cancel()
            await asyncio.gather(waiting, return_exceptions=True)
        await provider.aclose()


@pytest.mark.asyncio
async def test_cancelling_a_sent_retry_keeps_both_unknown_attempts_without_another_retry() -> None:
    started_retry = asyncio.Event()
    sent = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        if sent == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        started_retry.set()
        await asyncio.Event().wait()
        raise AssertionError("The retry must be cancelled.")

    provider = LLMProvider(
        ProviderConfig("test-secret", "https://provider.invalid/v1", "test-model"),
        transport=httpx.MockTransport(respond),
    )
    task = asyncio.create_task(provider.complete("administrator", {}, "Plan.", SCHEMA))
    try:
        await asyncio.wait_for(started_retry.wait(), 1)
        task.cancel()
        with pytest.raises(ModelCallCancelled) as cancelled:
            await task
        result = cancelled.value.result
        assert result.usage.requests == sent == 2
        assert result.failure is not None and result.failure.attempts == 2
        assert result.usage.total_tokens is result.accounting.reported_tokens is None
        assert result.accounting.unknown_usage_requests == 2
        assert result.accounting.estimated_tokens > 2048
        limits = provider.limits_snapshot()
        assert limits.estimated_tokens == result.accounting.estimated_tokens
        assert limits.window_requests == limits.unknown_usage_requests == 2
        assert limits.active_calls == limits.in_flight == 0
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await provider.aclose()


@pytest.mark.asyncio
async def test_cancelling_retry_backoff_keeps_only_the_already_sent_attempt() -> None:
    backoff = asyncio.Event()
    sent = 0

    async def sleep(delay: float) -> None:
        backoff.set()
        await asyncio.Event().wait()

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        return httpx.Response(503, headers={"Retry-After": "0.1"})

    provider = LLMProvider(
        ProviderConfig("test-secret", "https://provider.invalid/v1", "test-model"),
        transport=httpx.MockTransport(respond),
        sleep=sleep,
    )
    task = asyncio.create_task(provider.complete("administrator", {}, "Plan.", SCHEMA))
    try:
        await asyncio.wait_for(backoff.wait(), 1)
        task.cancel()
        with pytest.raises(ModelCallCancelled) as cancelled:
            await task
        result = cancelled.value.result
        assert result.usage.requests == result.accounting.unknown_usage_requests == sent == 1
        assert result.accounting.estimated_tokens > 0
        assert result.accounting.reported_tokens is None
        assert provider.limits_snapshot().active_calls == 0
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await provider.aclose()
