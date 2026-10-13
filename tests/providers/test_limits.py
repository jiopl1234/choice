"""Provider budgets through real HTTP/SDK requests; no model network access."""

import asyncio
import json
import time
from typing import Any

import httpx
import httpx2
import pytest
from choice.ai import (
    AIConfig,
    FailureCode,
    JevDecisionProvider,
    LLMProvider,
    ModelResult,
    ProviderConfig,
    create_providers,
)

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
    "additionalProperties": False,
}


def config(**limits: Any) -> ProviderConfig:
    return ProviderConfig("test-secret", "https://llm.invalid/v1", "test-model", **limits)


def response(*, usage: dict[str, int] | None = None) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "test-model",
            "choices": [{"finish_reason": "stop", "message": {"content": '{"text":"好"}'}}],
            "usage": usage,
        },
    )


@pytest.mark.asyncio
async def test_oversized_evidence_is_rejected_without_truncation_or_transport_request() -> None:
    requests: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        return response()

    provider = LLMProvider(config(max_context_bytes=800), transport=httpx.MockTransport(respond))
    try:
        result = await provider.complete(
            "judge:m", {"members": [{"id": "lin", "evidence": "证据" * 300}]}, "Judge.", SCHEMA
        )
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.CONTEXT_LIMIT
    assert result.payload is None and result.usage.requests == 0
    assert "context" in result.failure.message.lower()
    assert requests == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("role", "default_limit", "max_output_limit", "output_limit"),
    [
        ("npc_dialogue:lin", 1024, 8192, 1024),
        ("goodwill_judge", 1024, 8192, 2048),
        ("event_generator", 1024, 8192, 8192),
        ("goodwill_judge", 4096, 8192, 4096),
        ("goodwill_judge", 4096, 3000, 3000),
        ("goodwill_judge", 1024, 1536, 1536),
    ],
)
async def test_role_output_budget_is_sent_to_the_real_completion_boundary(
    role: str, default_limit: int, max_output_limit: int, output_limit: int
) -> None:
    bodies: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return response()

    provider = LLMProvider(
        config(default_output_tokens=default_limit, max_output_tokens=max_output_limit),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await provider.complete(role, {"npc_id": "lin"}, "Write JSON.", SCHEMA)
    finally:
        await provider.aclose()
    assert result.ok
    assert bodies[0]["max_tokens"] == output_limit


@pytest.mark.asyncio
async def test_bounded_queue_rejects_excess_and_reuses_cancelled_unsent_place() -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    calls = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        entered.set()
        await release.wait()
        return response(usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12})

    provider = LLMProvider(
        config(max_concurrency=1, max_queue_size=1), transport=httpx.MockTransport(respond)
    )
    first = asyncio.create_task(provider.complete("npc:lin", {}, "Speak.", SCHEMA))
    queued: asyncio.Task[Any] | None = None
    replacement: asyncio.Task[Any] | None = None
    try:
        await asyncio.wait_for(entered.wait(), 1)
        queued = asyncio.create_task(provider.complete("npc:mei", {}, "Speak.", SCHEMA))
        await asyncio.sleep(0)
        status = provider.limits_snapshot()
        assert status.in_flight == 1 and status.queued == 1
        full = await provider.complete("npc:kai", {}, "Speak.", SCHEMA)
        assert full.failure is not None and full.failure.code == FailureCode.QUEUE_FULL
        assert full.usage.requests == 0 and calls == 1
        queued.cancel()
        with pytest.raises(asyncio.CancelledError):
            await queued
        assert provider.limits_snapshot().queued == 0
        replacement = asyncio.create_task(provider.complete("npc:kai", {}, "Speak.", SCHEMA))
        await asyncio.sleep(0)
        release.set()
        results = await asyncio.gather(first, replacement)
        assert all(result.ok for result in results)
        assert calls == 2
        assert provider.limits_snapshot().queued == provider.limits_snapshot().in_flight == 0
        assert provider.limits_snapshot().window_requests == 2
        assert provider.limits_snapshot().window_tokens == 24
    finally:
        release.set()
        tasks = [task for task in (first, queued, replacement) if task is not None]
        await asyncio.gather(*tasks, return_exceptions=True)
        await provider.aclose()


@pytest.mark.asyncio
async def test_request_window_waits_until_previous_sent_request_expires() -> None:
    intervals = []
    for trial in range(64):
        # Exercise different alignments with the Windows system clock tick.
        # Measure at the HTTP boundary using an independent high-resolution clock.
        await asyncio.to_thread(time.sleep, (trial % 16) / 1000)
        sent_at: list[float] = []

        async def respond(
            request: httpx.Request, timestamps: list[float] = sent_at
        ) -> httpx.Response:
            timestamps.append(time.perf_counter())
            return response()

        provider = LLMProvider(
            config(max_requests_per_window=1, quota_window_seconds=0.04, timeout_seconds=0.5),
            transport=httpx.MockTransport(respond),
        )
        try:
            first = await provider.complete("npc:lin", {}, "Speak.", SCHEMA)
            second = await provider.complete("npc:mei", {}, "Speak.", SCHEMA)
            assert first.ok and second.ok
            intervals.append(sent_at[1] - sent_at[0])
            assert provider.limits_snapshot().window_requests == 1
        finally:
            await provider.aclose()
    assert min(intervals) >= 0.039


@pytest.mark.asyncio
@pytest.mark.parametrize("reported", [True, False])
async def test_token_window_reconciles_real_usage_but_keeps_unknown_usage_reserved(
    reported: bool,
) -> None:
    sent = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        return response(
            usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12}
            if reported
            else None
        )

    provider = LLMProvider(
        config(max_tokens_per_window=1600, timeout_seconds=0.03),
        transport=httpx.MockTransport(respond),
    )
    try:
        first = await provider.complete("npc:lin", {}, "Speak.", SCHEMA)
        assert first.ok and 1024 < first.accounting.estimated_tokens <= 1600
        assert first.accounting.reported_tokens == (12 if reported else None)
        assert first.accounting.unknown_usage_requests == (0 if reported else 1)
        second = await provider.complete("npc:mei", {}, "Speak.", SCHEMA)
        status = provider.limits_snapshot()
        if reported:
            assert second.ok and sent == 2
            assert status.reported_tokens == status.window_tokens == 24
            assert status.estimated_tokens == 0
        else:
            assert second.failure is not None and second.failure.code == FailureCode.TIMEOUT
            assert second.usage.requests == 0 and sent == 1
            assert first.usage.total_tokens is None and status.reported_tokens is None
            assert status.window_tokens == status.estimated_tokens > 1024
            assert status.unknown_usage_requests == 1
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_jev_rejects_oversized_private_context_before_official_sdk_transport() -> None:
    sent = 0

    async def respond(request: httpx2.Request) -> httpx2.Response:
        nonlocal sent
        sent += 1
        raise AssertionError("The SDK must not send shortened evidence.")

    provider = JevDecisionProvider(
        config(max_context_bytes=500), transport=httpx2.MockTransport(respond)
    )
    try:
        result = await provider.choose(
            {"npc_id": "lin", "evidence": "私有证据" * 200}, "What should NPC lin do?", ["wait"]
        )
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.CONTEXT_LIMIT
    assert result.usage.requests == sent == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("usage", "actual_total"),
    [
        ({"prompt_tokens": 10, "completion_tokens": 1025, "total_tokens": 1035}, 1035),
        ({"prompt_tokens": 50, "completion_tokens": 5, "total_tokens": 0}, None),
    ],
)
async def test_output_overrun_or_inconsistent_usage_is_rejected_without_regeneration(
    usage: dict[str, int],
    actual_total: int | None,
) -> None:
    sent = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        return response(usage=usage)

    provider = LLMProvider(config(), transport=httpx.MockTransport(respond))
    try:
        result = await provider.complete("npc_dialogue:lin", {}, "Speak.", SCHEMA)
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_RESPONSE
    assert result.payload is None and sent == result.usage.requests == 1
    assert result.usage.total_tokens == actual_total


@pytest.mark.asyncio
async def test_each_retry_consumes_request_quota_and_unknown_usage_remains_explicit() -> None:
    sent_at: list[float] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        # Windows loop time can round an actual 40 ms interval down to 31 ms.
        sent_at.append(time.perf_counter())
        if len(sent_at) == 1:
            return httpx.Response(429, headers={"retry-after": "0.001"}, json={"error": "wait"})
        return response(usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12})

    provider = LLMProvider(
        config(max_requests_per_window=1, quota_window_seconds=0.04, timeout_seconds=0.5),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await provider.complete("npc:lin", {}, "Speak.", SCHEMA)
        assert result.ok and result.usage.requests == 2
        assert (
            result.usage.input_tokens
            is result.usage.output_tokens
            is result.usage.total_tokens
            is None
        )
        assert result.accounting.reported_tokens == 12
        assert result.accounting.unknown_usage_requests == 1
        assert result.accounting.estimated_tokens > 2048
        assert len(sent_at) == 2 and sent_at[1] - sent_at[0] >= 0.039
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_retry_token_reservation_cannot_bypass_total_deadline() -> None:
    sent = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        return httpx.Response(529, headers={"retry-after": "0.001"}, json={"error": "busy"})

    provider = LLMProvider(
        config(max_tokens_per_window=1600, timeout_seconds=0.03),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await asyncio.wait_for(provider.complete("npc:lin", {}, "Speak.", SCHEMA), 0.5)
        assert result.failure is not None and result.failure.code == FailureCode.TIMEOUT
        assert not result.failure.retryable
        assert result.usage.requests == result.failure.attempts == sent == 1
        assert result.accounting.unknown_usage_requests == 1
        assert provider.limits_snapshot().waiting_for_quota == 0
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_sent_cancellation_stays_reserved_until_window_expiry_and_never_retries() -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    sent = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        entered.set()
        await release.wait()
        return response(usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12})

    provider = LLMProvider(
        config(max_requests_per_window=1, quota_window_seconds=0.08, timeout_seconds=0.03),
        transport=httpx.MockTransport(respond),
    )
    first = asyncio.create_task(provider.complete("npc:lin", {}, "Speak.", SCHEMA))
    try:
        await asyncio.wait_for(entered.wait(), 1)
        first.cancel()
        with pytest.raises(asyncio.CancelledError):
            await first
        status = provider.limits_snapshot()
        assert status.in_flight == status.active_calls == 0
        assert status.window_requests == status.unknown_usage_requests == 1
        assert status.reported_tokens is None and status.estimated_tokens > 1024
        release.set()
        blocked = await provider.complete("npc:mei", {}, "Speak.", SCHEMA)
        assert blocked.failure is not None and blocked.failure.code == FailureCode.TIMEOUT
        assert blocked.usage.requests == 0 and sent == 1
        await asyncio.sleep(0.06)
        recovered = await provider.complete("npc:mei", {}, "Speak.", SCHEMA)
        assert recovered.ok and sent == 2
        assert provider.limits_snapshot().unknown_usage_requests == 0
    finally:
        release.set()
        await asyncio.gather(first, return_exceptions=True)
        await provider.aclose()


@pytest.mark.asyncio
async def test_cancelled_quota_waiter_has_no_request_or_token_charge() -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    sent = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        entered.set()
        await release.wait()
        return response(usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12})

    provider = LLMProvider(
        config(max_concurrency=2, max_tokens_per_window=1600),
        transport=httpx.MockTransport(respond),
    )
    first = asyncio.create_task(provider.complete("npc:lin", {}, "Speak.", SCHEMA))
    waiting: asyncio.Task[Any] | None = None
    try:
        await asyncio.wait_for(entered.wait(), 1)
        waiting = asyncio.create_task(provider.complete("npc:mei", {}, "Speak.", SCHEMA))
        await asyncio.sleep(0)
        assert provider.limits_snapshot().waiting_for_quota == 1
        waiting.cancel()
        with pytest.raises(asyncio.CancelledError):
            await waiting
        assert provider.limits_snapshot().waiting_for_quota == 0
        assert provider.limits_snapshot().window_requests == 1
        release.set()
        assert (await first).ok
        assert (await provider.complete("npc:kai", {}, "Speak.", SCHEMA)).ok
        assert sent == 2 and provider.limits_snapshot().window_tokens == 24
    finally:
        release.set()
        await asyncio.gather(first, *([waiting] if waiting else []), return_exceptions=True)
        await provider.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("reported", [True, False])
async def test_official_jev_sdk_uses_independent_request_limits_and_preserves_unknown_usage(
    reported: bool,
) -> None:
    sent = 0

    async def respond(request: httpx2.Request) -> httpx2.Response:
        nonlocal sent
        sent += 1
        assert request.url.path == "/v1/systemone"
        body = json.loads(request.content)
        assert body["state"] == {"npc_id": "lin"}
        return httpx2.Response(
            200,
            json={
                "model": "test-model",
                "answers": {
                    "decision": {
                        "type": "choice",
                        "choice": "wait",
                        "confidence": 1,
                        "probabilities": {"wait": 1},
                    }
                },
                "usage": {"input_tokens": 20, "output_tokens": 2} if reported else {},
            },
        )

    provider = JevDecisionProvider(
        ProviderConfig(
            "test-secret",
            "https://jev.invalid",
            "test-model",
            max_requests_per_window=1,
            timeout_seconds=0.03,
        ),
        transport=httpx2.MockTransport(respond),
    )
    try:
        first = await provider.choose({"npc_id": "lin"}, "What should NPC lin do?", ["wait"])
        assert first.ok
        assert (
            first.usage.total_tokens
            == first.accounting.reported_tokens
            == (22 if reported else None)
        )
        assert first.accounting.unknown_usage_requests == (0 if reported else 1)
        second = await provider.choose({"npc_id": "lin"}, "What should NPC lin do?", ["wait"])
        assert second.failure is not None and second.failure.code == FailureCode.TIMEOUT
        assert second.usage.requests == 0 and sent == 1
        assert provider.limits_snapshot().window_requests == 1
    finally:
        await provider.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("provider_name", ["jev", "llm"])
async def test_transport_timeout_does_not_trigger_any_outer_or_sdk_retry(
    provider_name: str,
) -> None:
    sent = 0

    async def llm_respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        raise httpx.ReadTimeout("private diagnostic", request=request)

    async def jev_respond(request: httpx2.Request) -> httpx2.Response:
        nonlocal sent
        sent += 1
        raise httpx2.ReadTimeout("private diagnostic", request=request)

    result: ModelResult[dict[str, Any]] | ModelResult[str]
    if provider_name == "llm":
        llm = LLMProvider(config(max_attempts=3), transport=httpx.MockTransport(llm_respond))
        try:
            result = await llm.complete("npc:lin", {}, "Speak.", SCHEMA)
            status = llm.limits_snapshot()
        finally:
            await llm.aclose()
    else:
        jev = JevDecisionProvider(
            config(max_attempts=3), transport=httpx2.MockTransport(jev_respond)
        )
        try:
            result = await jev.choose({}, "What should NPC lin do?", ["wait"])
            status = jev.limits_snapshot()
        finally:
            await jev.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.TIMEOUT
    assert not result.failure.retryable
    assert sent == result.failure.attempts == result.usage.requests == 1
    assert status.in_flight == 0 and status.unknown_usage_requests == 1
    assert "private diagnostic" not in repr(result)


@pytest.mark.asyncio
async def test_provider_owner_exposes_safe_independent_summaries_without_fixture_usage() -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        return response(usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12})

    providers = create_providers(
        AIConfig("live", config(), config()), llm_transport=httpx.MockTransport(respond)
    )
    unconfigured = create_providers(AIConfig())
    fixture = create_providers(AIConfig("fixture"))
    try:
        assert (await providers.llm.complete("npc:lin", {}, "Speak.", SCHEMA)).ok
        summaries = providers.limits_snapshot()
        assert summaries["llm"].window_requests == 1 and summaries["llm"].reported_tokens == 12
        assert summaries["jev"].window_requests == 0 and summaries["jev"].reported_tokens is None
        assert "test-secret" not in repr(summaries)
        assert unconfigured.limits_snapshot() == fixture.limits_snapshot() == {}
    finally:
        await providers.aclose()
        await unconfigured.aclose()
        await fixture.aclose()


@pytest.mark.asyncio
async def test_unfit_token_reservation_is_rejected_before_any_request() -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        raise AssertionError("An unfit whole request cannot be admitted.")

    provider = LLMProvider(
        config(max_tokens_per_window=100), transport=httpx.MockTransport(respond)
    )
    try:
        result = await provider.complete("npc:lin", {}, "Speak.", SCHEMA)
        assert result.failure is not None and result.failure.code == FailureCode.RATE_LIMIT
        assert not result.failure.retryable and result.usage.requests == 0
        assert result.accounting.estimated_tokens == provider.limits_snapshot().window_tokens == 0
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_usage_above_reservation_is_preserved_as_debt_and_blocks_further_dispatch() -> None:
    sent = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        return response(usage={"prompt_tokens": 5000, "completion_tokens": 2, "total_tokens": 5002})

    provider = LLMProvider(
        config(max_tokens_per_window=1600, timeout_seconds=0.03),
        transport=httpx.MockTransport(respond),
    )
    try:
        first = await provider.complete("npc:lin", {}, "Speak.", SCHEMA)
        assert first.ok and first.usage.total_tokens == 5002
        assert first.accounting.reported_tokens is not None
        assert first.accounting.estimated_tokens < first.accounting.reported_tokens
        status = provider.limits_snapshot()
        assert status.window_tokens == status.reported_tokens == 5002
        assert status.window_tokens > status.max_tokens_per_window
        second = await provider.complete("npc:mei", {}, "Speak.", SCHEMA)
        assert second.failure is not None and second.failure.code == FailureCode.TIMEOUT
        assert second.usage.requests == 0 and sent == 1
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_unresolved_request_remains_reserved_after_its_send_window_expires() -> None:
    entered = asyncio.Event()
    release = asyncio.Event()
    sent = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        entered.set()
        await release.wait()
        return response(usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12})

    provider = LLMProvider(
        config(max_concurrency=2, max_requests_per_window=1, quota_window_seconds=0.02),
        transport=httpx.MockTransport(respond),
    )
    first = asyncio.create_task(provider.complete("npc:lin", {}, "Speak.", SCHEMA))
    second: asyncio.Task[Any] | None = None
    try:
        await asyncio.wait_for(entered.wait(), 1)
        await asyncio.sleep(0.03)
        second = asyncio.create_task(provider.complete("npc:mei", {}, "Speak.", SCHEMA))
        await asyncio.sleep(0)
        assert sent == 1 and provider.limits_snapshot().waiting_for_quota == 1
        release.set()
        assert all(result.ok for result in await asyncio.gather(first, second))
        assert sent == 2
    finally:
        release.set()
        await asyncio.gather(first, *([second] if second else []), return_exceptions=True)
        await provider.aclose()


@pytest.mark.asyncio
async def test_configured_modern_output_parameter_is_sent_once_with_no_legacy_parameter() -> None:
    bodies: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return response()

    provider = LLMProvider(
        config(output_token_parameter="max_completion_tokens"),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await provider.complete("event_generator", {}, "Write the complete group.", SCHEMA)
    finally:
        await provider.aclose()
    assert result.ok and len(bodies) == 1
    assert bodies[0]["max_completion_tokens"] == 8192
    assert "max_tokens" not in bodies[0]


@pytest.mark.asyncio
async def test_response_after_deadline_is_rejected_even_without_an_event_loop_yield() -> None:
    sent = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        # A synchronous external handler represents parsing/transport work that cannot
        # receive asyncio cancellation until it gives control back to the event loop.
        time.sleep(0.02)
        return response(usage={"prompt_tokens": 10, "completion_tokens": 2, "total_tokens": 12})

    provider = LLMProvider(config(timeout_seconds=0.005), transport=httpx.MockTransport(respond))
    try:
        result = await provider.complete("npc:lin", {}, "Speak.", SCHEMA)
        assert result.failure is not None and result.failure.code == FailureCode.TIMEOUT
        assert result.payload is None and not result.failure.retryable
        assert result.usage.requests == sent == 1
        assert result.usage.total_tokens == result.accounting.reported_tokens == 12
        assert provider.limits_snapshot().window_tokens == 12
    finally:
        await provider.aclose()
