"""Large complete requests retain their turn at the external provider boundary."""

import asyncio
import json
import time
from typing import Any

import httpx
import pytest
from choice.ai import FailureCode, LLMProvider, ModelCallCancelled
from test_limits import SCHEMA, config, response


class Clock:
    def __init__(self) -> None:
        self.now = time.monotonic()

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


async def settle() -> None:
    for _ in range(30):
        await asyncio.sleep(0)


@pytest.mark.asyncio
async def test_complete_large_request_gets_quota_before_later_small_requests(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock()
    monkeypatch.setattr(time, "monotonic", clock)
    monkeypatch.setattr(time, "perf_counter", clock)
    sent: list[str] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        content = json.loads(request.content)
        role = json.loads(content["messages"][0]["content"])["role"]
        sent.append(role)
        total = 3000 if role == "npc_reflection:warm" else 2000 if role == "goodwill_judge" else 500
        return response(
            usage={"prompt_tokens": total - 1, "completion_tokens": 1, "total_tokens": total}
        )

    provider = LLMProvider(
        config(
            max_concurrency=4,
            max_queue_size=8,
            max_output_tokens=1,
            default_output_tokens=1,
            max_tokens_per_window=5000,
            quota_window_seconds=1,
            timeout_seconds=2,
        ),
        transport=httpx.MockTransport(respond),
    )
    calls: list[asyncio.Task[Any]] = []
    try:
        assert (await provider.complete("npc_reflection:warm", {}, "Write JSON.", SCHEMA)).ok
        large = asyncio.create_task(
            provider.complete("goodwill_judge", {"evidence": "x" * 3200}, "Judge.", SCHEMA)
        )
        calls.append(large)
        await settle()
        assert provider.limits_snapshot().waiting_for_quota == 1
        for index in range(8):
            clock.advance(0.2)
            await settle()
            calls.append(
                asyncio.create_task(
                    provider.complete(f"npc_reflection:later-{index}", {}, "Write JSON.", SCHEMA)
                )
            )
            await settle()
            assert provider.limits_snapshot().window_tokens <= 5000
        clock.advance(0.5)
        await settle()
        result = await large
        assert result.ok, result.failure
        assert result.usage.requests == 1
        assert sent[:2] == ["npc_reflection:warm", "goodwill_judge"]
    finally:
        for call in calls:
            call.cancel()
        await asyncio.gather(*calls, return_exceptions=True)
        await provider.aclose()


@pytest.mark.asyncio
async def test_retry_rejoins_behind_an_older_complete_quota_waiter(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock()
    monkeypatch.setattr(time, "monotonic", clock)
    monkeypatch.setattr(time, "perf_counter", clock)
    fail_first_attempt = asyncio.Event()
    first_attempt_entered = asyncio.Event()
    sent: list[str] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        role = json.loads(json.loads(request.content)["messages"][0]["content"])["role"]
        sent.append(role)
        if role == "npc_reflection:retry" and sent.count(role) == 1:
            first_attempt_entered.set()
            await fail_first_attempt.wait()
            return httpx.Response(429, headers={"retry-after": "0"}, json={"error": "wait"})
        total = 3000 if role == "npc_reflection:warm" else 2000 if role == "goodwill_judge" else 500
        return response(
            usage={"prompt_tokens": total - 1, "completion_tokens": 1, "total_tokens": total}
        )

    provider = LLMProvider(
        config(
            max_concurrency=2,
            max_output_tokens=1,
            default_output_tokens=1,
            max_tokens_per_window=5000,
            quota_window_seconds=1,
            timeout_seconds=2,
        ),
        transport=httpx.MockTransport(respond),
    )
    calls: list[asyncio.Task[Any]] = []
    try:
        assert (await provider.complete("npc_reflection:warm", {}, "Write JSON.", SCHEMA)).ok
        retry = asyncio.create_task(
            provider.complete("npc_reflection:retry", {}, "Write JSON.", SCHEMA)
        )
        calls.append(retry)
        await first_attempt_entered.wait()
        judge = asyncio.create_task(
            provider.complete("goodwill_judge", {"evidence": "x" * 3200}, "Judge.", SCHEMA)
        )
        calls.append(judge)
        await settle()
        assert provider.limits_snapshot().waiting_for_quota == 1
        fail_first_attempt.set()
        await settle()
        status = provider.limits_snapshot()
        assert status.waiting_for_quota == status.active_calls == status.max_concurrency == 2
        assert status.in_flight == 0
        assert sent == ["npc_reflection:warm", "npc_reflection:retry"]
        clock.advance(1.01)
        await settle()
        judge_result, retry_result = await asyncio.gather(judge, retry)
        assert judge_result.ok and retry_result.ok
        assert judge_result.usage.requests == 1 and retry_result.usage.requests == 2
        assert retry_result.accounting.unknown_usage_requests == 1
        assert sent == [
            "npc_reflection:warm",
            "npc_reflection:retry",
            "goodwill_judge",
            "npc_reflection:retry",
        ]
        status = provider.limits_snapshot()
        assert status.waiting_for_quota == status.active_calls == 0
        assert status.window_tokens == 2500 and status.window_requests == 2
    finally:
        fail_first_attempt.set()
        for call in calls:
            call.cancel()
        await asyncio.gather(*calls, return_exceptions=True)
        await provider.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("release_head", ["cancel", "timeout"])
async def test_releasing_quota_head_admits_the_next_complete_request(
    monkeypatch: pytest.MonkeyPatch, release_head: str
) -> None:
    clock = Clock()
    monkeypatch.setattr(time, "monotonic", clock)
    monkeypatch.setattr(time, "perf_counter", clock)
    sent: list[str] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        role = json.loads(json.loads(request.content)["messages"][0]["content"])["role"]
        sent.append(role)
        total = 3000 if role == "npc_reflection:warm" else 500
        return response(
            usage={"prompt_tokens": total - 1, "completion_tokens": 1, "total_tokens": total}
        )

    provider = LLMProvider(
        config(
            max_concurrency=4,
            max_output_tokens=1,
            default_output_tokens=1,
            max_tokens_per_window=5000,
            quota_window_seconds=10,
            timeout_seconds=2,
        ),
        transport=httpx.MockTransport(respond),
    )
    calls: list[asyncio.Task[Any]] = []
    try:
        assert (await provider.complete("npc_reflection:warm", {}, "Write JSON.", SCHEMA)).ok
        head = asyncio.create_task(
            provider.complete("goodwill_judge", {"evidence": "x" * 3200}, "Judge.", SCHEMA)
        )
        calls.append(head)
        await settle()
        unfit = await provider.complete(
            "goodwill_judge", {"evidence": "x" * 8000}, "Judge.", SCHEMA
        )
        assert unfit.failure is not None and unfit.failure.code == FailureCode.RATE_LIMIT
        assert unfit.usage.requests == 0
        assert provider.limits_snapshot().waiting_for_quota == 1
        clock.advance(0.25)
        next_call = asyncio.create_task(
            provider.complete("npc_reflection:next", {}, "Write JSON.", SCHEMA)
        )
        calls.append(next_call)
        await settle()
        assert provider.limits_snapshot().waiting_for_quota == 2
        assert sent == ["npc_reflection:warm"]
        if release_head == "cancel":
            head.cancel()
            with pytest.raises(ModelCallCancelled) as cancelled:
                await head
            head_result = cancelled.value.result
        else:
            clock.advance(1.8)
            await settle()
            head_result = await head
            assert head_result.failure is not None
            assert head_result.failure.code == FailureCode.TIMEOUT
        assert head_result.usage.requests == head_result.accounting.estimated_tokens == 0
        await settle()
        assert (await next_call).ok
        status = provider.limits_snapshot()
        assert status.waiting_for_quota == status.active_calls == status.queued == 0
        assert status.window_tokens == 3500 and status.window_requests == 2
        assert sent == ["npc_reflection:warm", "npc_reflection:next"]
    finally:
        for call in calls:
            call.cancel()
        await asyncio.gather(*calls, return_exceptions=True)
        await provider.aclose()


@pytest.mark.asyncio
async def test_cancelled_quota_follower_does_not_delay_its_successor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    clock = Clock()
    monkeypatch.setattr(time, "monotonic", clock)
    monkeypatch.setattr(time, "perf_counter", clock)
    sent: list[str] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        role = json.loads(json.loads(request.content)["messages"][0]["content"])["role"]
        sent.append(role)
        total = 3000 if role == "npc_reflection:warm" else 500
        return response(
            usage={"prompt_tokens": total - 1, "completion_tokens": 1, "total_tokens": total}
        )

    provider = LLMProvider(
        config(
            max_concurrency=3,
            max_output_tokens=1,
            default_output_tokens=1,
            max_tokens_per_window=5000,
            quota_window_seconds=1,
            timeout_seconds=2,
        ),
        transport=httpx.MockTransport(respond),
    )
    calls: list[asyncio.Task[Any]] = []
    try:
        assert (await provider.complete("npc_reflection:warm", {}, "Write JSON.", SCHEMA)).ok
        for role, state in (
            ("goodwill_judge", {"evidence": "x" * 3200}),
            ("npc_reflection:cancelled", {}),
            ("npc_reflection:successor", {}),
        ):
            calls.append(asyncio.create_task(provider.complete(role, state, "Write JSON.", SCHEMA)))
            await settle()
        assert provider.limits_snapshot().waiting_for_quota == 3
        calls[1].cancel()
        with pytest.raises(ModelCallCancelled) as cancelled:
            await calls[1]
        assert cancelled.value.result.usage.requests == 0
        assert provider.limits_snapshot().waiting_for_quota == 2
        clock.advance(1.01)
        await settle()
        assert (await calls[0]).ok and (await calls[2]).ok
        assert sent == ["npc_reflection:warm", "goodwill_judge", "npc_reflection:successor"]
        assert provider.limits_snapshot().waiting_for_quota == 0
    finally:
        for call in calls:
            call.cancel()
        await asyncio.gather(*calls, return_exceptions=True)
        await provider.aclose()
