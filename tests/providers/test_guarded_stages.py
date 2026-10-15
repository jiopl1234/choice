"""Runtime stage bounds do not alter unguarded direct detection calls."""

import httpx
import pytest
from choice.ai import FailureCode, LLMProvider, ProviderConfig
from choice.ai._send_guard import guarded_stage


@pytest.mark.asyncio
async def test_detection_stage_sends_once_then_direct_call_keeps_configured_retries() -> None:
    sent, checks = 0, 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        return httpx.Response(429, headers={"Retry-After": "0"}, json={})

    async def permission() -> None:
        nonlocal checks
        checks += 1

    provider = LLMProvider(
        ProviderConfig("fixture", "https://test.invalid/v1", "guard-test", max_attempts=3),
        transport=httpx.MockTransport(respond),
    )
    schema = {
        "type": "object",
        "properties": {"verified": {"type": "boolean"}},
        "required": ["verified"],
        "additionalProperties": False,
    }
    try:
        with guarded_stage(permission):
            guarded = await provider.complete("detection_verifier", {}, "Return JSON.", schema)
        assert sent == checks == guarded.usage.requests == 1
        assert guarded.failure is not None and guarded.failure.code == FailureCode.RATE_LIMIT
        assert guarded.failure.status_code == 429 and guarded.failure.attempts == 1
        assert guarded.accounting.unknown_usage_requests == 1
        direct = await provider.complete("detection_verifier", {}, "Return JSON.", schema)
        assert sent == 4 and checks == 1 and direct.usage.requests == 3
        assert direct.failure is not None and direct.failure.status_code == 429
        assert direct.failure.attempts == direct.accounting.unknown_usage_requests == 3
        limits = provider.limits_snapshot()
        assert limits.window_requests == limits.unknown_usage_requests == 4
        assert (
            limits.active_calls
            == limits.in_flight
            == limits.queued
            == limits.waiting_for_quota
            == 0
        )
    finally:
        await provider.aclose()
