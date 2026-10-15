"""A refused provider must not receive every NPC's repeated request."""

import asyncio
import time
from contextlib import asynccontextmanager
from types import SimpleNamespace

import httpx
import httpx2
import pytest
from choice.ai import JevDecisionProvider, LLMProvider, ProviderConfig
from choice.ai.types import ModelCallCancelled


def response(kind, status, **kwargs):
    return (httpx2.Response if kind == "jev" else httpx.Response)(status, **kwargs)


def success(kind):
    if kind == "jev":
        body = {
            "model": "test-model",
            "answers": {
                "decision": {
                    "type": "choice",
                    "choice": "wait",
                    "confidence": 1,
                    "probabilities": {"wait": 1},
                }
            },
            "usage": {"input_tokens": 2, "output_tokens": 1},
        }
    else:
        body = {
            "model": "test-model",
            "choices": [{"finish_reason": "stop", "message": {"content": '{"text":"hello"}'}}],
            "usage": {"prompt_tokens": 2, "completion_tokens": 1, "total_tokens": 3},
        }
    return response(kind, 200, json=body)


@asynccontextmanager
async def client(kind, respond, **settings):
    config = ProviderConfig(
        api_key="test-secret", base_url="https://provider.invalid", model="test-model", **settings
    )
    provider = (
        JevDecisionProvider(config, transport=httpx2.MockTransport(respond))
        if kind == "jev"
        else LLMProvider(config, transport=httpx.MockTransport(respond))
    )

    async def call(index=0):
        state = {"npc_id": str(index)}
        if kind == "jev":
            return await provider.choose(state, "Choose a legal action.", ["wait"])
        return await provider.complete(
            "npc_dialogue",
            state,
            "Reply using the known observations.",
            {
                "type": "object",
                "properties": {"text": {"type": "string"}},
                "required": ["text"],
                "additionalProperties": False,
            },
        )

    try:
        yield call
    finally:
        await provider.aclose()


@pytest.fixture
def clock(monkeypatch):
    value = SimpleNamespace(now=time.perf_counter())
    monkeypatch.setattr(
        "choice.ai._calls.time", SimpleNamespace(perf_counter=lambda: value.now, time=time.time)
    )
    return value


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["jev", "llm"])
@pytest.mark.parametrize("error_type", [RuntimeError, PermissionError])
async def test_unexpected_attempt_exception_is_accounted_and_releases_capacity(kind, error_type):
    requests = 0

    async def respond(request):
        nonlocal requests
        requests += 1
        if requests == 1:
            raise error_type("private observer or provider detail")
        return success(kind)

    async with client(kind, respond, max_concurrency=1, max_attempts=3) as call:
        first = await call()
        assert not first.ok and first.payload is None
        assert first.failure.code.value == "provider_error" and not first.failure.retryable
        assert first.failure.attempts == first.usage.requests == requests == 1
        assert first.accounting.unknown_usage_requests == 1
        assert first.accounting.reported_tokens is None
        assert first.accounting.estimated_tokens > 0
        assert "private observer" not in repr(first)
        recovered = await call()
    assert recovered.ok and recovered.usage.requests == 1 and requests == 2
    assert recovered.accounting.reported_tokens == 3
    assert recovered.accounting.unknown_usage_requests == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["jev", "llm"])
@pytest.mark.parametrize("status", [401, 403, 451])
async def test_access_rejection_suppresses_subsequent_npc_network_requests(kind, status) -> None:
    requests = 0

    async def reject(request):
        nonlocal requests
        requests += 1
        return response(kind, status, json={"error": "private upstream detail"})

    async with client(kind, reject) as call:
        results = [await call(index) for index in range(3)]

    assert requests == 1
    assert [result.usage.requests for result in results] == [1, 0, 0]
    assert [result.accounting.unknown_usage_requests for result in results] == [1, 0, 0]
    assert all(result.payload is None for result in results)
    assert all(
        result.failure is not None and result.failure.status_code == status for result in results
    )
    # The upstream body stays out of player-facing text but is kept, bounded, for
    # technical records, including the calls suppressed by the cooldown.
    assert all("private upstream detail" not in result.failure.message for result in results)
    assert all(
        result.failure.detail == 'body={"error":"private upstream detail"}' for result in results
    )
    assert "test-secret" not in repr(results)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["jev", "llm"])
async def test_already_queued_calls_recheck_access_before_sending(kind):
    entered, release = asyncio.Event(), asyncio.Event()
    requests = 0

    async def reject(request):
        nonlocal requests
        requests += 1
        entered.set()
        await release.wait()
        return response(kind, 451)

    async with client(kind, reject, max_concurrency=1) as call:
        first = asyncio.create_task(call())
        await asyncio.wait_for(entered.wait(), 1)
        queued = [asyncio.create_task(call(index)) for index in range(10)]
        await asyncio.sleep(0)
        release.set()
        results = await asyncio.wait_for(asyncio.gather(first, *queued), 1)
    assert requests == 1
    assert sum(result.usage.requests for result in results) == 1
    assert all(result.failure.status_code == 451 for result in results)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["jev", "llm"])
async def test_expired_cooldown_allows_one_probe_then_resumes_after_success(kind, clock):
    entered, release = asyncio.Event(), asyncio.Event()
    requests = 0

    async def respond(request):
        nonlocal requests
        requests += 1
        if requests == 1:
            return response(kind, 451, headers={"retry-after": "90"})
        if requests == 2:
            entered.set()
            await release.wait()
        return success(kind)

    async with client(kind, respond) as call:
        assert (await call()).failure.status_code == 451
        clock.now += 60
        assert (await call()).usage.requests == 0  # Honor the longer upstream delay.
        clock.now += 30
        probe = asyncio.create_task(call())
        await asyncio.wait_for(entered.wait(), 1)
        blocked = await asyncio.gather(*(call(index) for index in range(8)))
        assert all(result.usage.requests == 0 for result in blocked)
        assert requests == 2
        release.set()
        assert (await asyncio.wait_for(probe, 1)).ok
        assert (await call()).ok
    assert requests == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["jev", "llm"])
@pytest.mark.parametrize("failure", ["timeout", "connection"])
async def test_unanswered_probe_does_not_resume_normal_traffic(kind, failure, clock):
    requests = 0

    async def respond(request):
        nonlocal requests
        requests += 1
        if requests == 1:
            return response(kind, 451)
        if requests == 2:
            library = httpx2 if kind == "jev" else httpx
            error = library.ReadTimeout if failure == "timeout" else library.ConnectError
            raise error("fixture network failure", request=request)
        return success(kind)

    async with client(kind, respond) as call:
        await call()
        clock.now += 60
        failed_probe = await call()
        assert failed_probe.failure.code.value == failure
        assert failed_probe.usage.requests == failed_probe.accounting.unknown_usage_requests == 1
        clock.now += 1
        assert (await call()).usage.requests == 0
        clock.now += 59
        assert (await call()).ok
    assert requests == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["jev", "llm"])
async def test_a_failed_recovery_probe_starts_another_cooldown(kind, clock):
    requests = 0

    async def respond(request):
        nonlocal requests
        requests += 1
        return response(kind, 451) if requests <= 2 else success(kind)

    async with client(kind, respond) as call:
        await call()
        clock.now += 60
        assert (await call()).failure.status_code == 451
        clock.now += 59
        assert (await call()).usage.requests == 0
        clock.now += 1
        assert (await call()).ok
    assert requests == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["jev", "llm"])
async def test_cancelled_probe_keeps_access_pending_and_reports_sent_request(kind, clock):
    entered = asyncio.Event()
    requests = 0

    async def respond(request):
        nonlocal requests
        requests += 1
        if requests == 1:
            return response(kind, 451)
        if requests == 2:
            entered.set()
            await asyncio.Event().wait()
        return success(kind)

    async with client(kind, respond) as call:
        await call()
        clock.now += 60
        probe = asyncio.create_task(call())
        await asyncio.wait_for(entered.wait(), 1)
        probe.cancel()
        with pytest.raises(ModelCallCancelled) as cancelled:
            await probe
        assert cancelled.value.result.usage.requests == 1
        assert cancelled.value.result.accounting.unknown_usage_requests == 1
        clock.now += 1
        assert (await call()).usage.requests == 0
        clock.now += 59
        assert (await call()).ok
    assert requests == 3


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["jev", "llm"])
@pytest.mark.parametrize("status", [400, 422, 429, 503])
async def test_request_and_transient_failures_do_not_trip_access_gate(kind, status):
    requests = 0

    async def respond(request):
        nonlocal requests
        requests += 1
        return response(kind, status) if requests == 1 else success(kind)

    async with client(kind, respond, max_attempts=1) as call:
        assert not (await call()).ok
        assert (await call()).ok
    assert requests == 2


@pytest.mark.asyncio
async def test_a_refused_decision_service_does_not_disable_language_service():
    async def reject(request):
        return response("jev", 451)

    async def respond(request):
        return success("llm")

    async with client("jev", reject) as decide, client("llm", respond) as speak:
        await decide()
        assert (await decide()).usage.requests == 0
        assert (await speak()).ok
