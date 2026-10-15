"""Actual batch-bound response references remain available after provider accounting."""

import asyncio
import json
from dataclasses import asdict
from typing import Any

import httpx
import pytest
from choice.ai import FailureCode, LLMProvider, ModelCallCancelled, ProviderConfig

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "value": {"type": "integer"},
        "reason": {"type": "string"},
        "evidence_ids": {"type": "array", "items": {"type": "string"}},
        "covered_npc_ids": {"type": "array", "items": {"type": "string"}},
    },
    "required": ["value", "reason", "evidence_ids", "covered_npc_ids"],
    "additionalProperties": False,
}


def canonical_state() -> dict[str, Any]:
    return {
        "batch_id": "event-long:batch-one",
        "event_id": "event-long",
        "epoch": 1,
        "fact_version": 2,
        "scoring_npc_ids": ["event-long:npc-lin"],
        "evidence": [
            {
                "id": "event-long:fact-invitation",
                "kind": "conversation",
                "text": "林阿姨邀请邻居；没有记录对方同意。",
                "npc_ids": ["event-long:npc-lin"],
                "source_ids": ["template:source-only"],
            }
        ],
        "members": [
            {
                "npc_id": "event-long:npc-lin",
                "name": "林阿姨",
                "relations": {},
                "memories": [],
            }
        ],
    }


@pytest.mark.asyncio
async def test_wire_result_keeps_actual_complete_reference_legend_and_reason_verbatim() -> None:
    sent: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        wire = json.loads(json.loads(request.content)["messages"][1]["content"])
        sent.append(wire)
        payload = {
            "value": 51,
            "reason": f"{wire['scoring_npc_ids'][0]}发出邀请，依据e1；不能推断双方同意。",
            "evidence_ids": [wire["evidence"][0]["id"]],
            "covered_npc_ids": wire["scoring_npc_ids"],
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    provider = LLMProvider(
        ProviderConfig("test-secret", "https://llm.invalid/v1", "test-model"),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await provider.complete("goodwill_judge", canonical_state(), "Judge.", SCHEMA)
    finally:
        await provider.aclose()

    assert result.ok and result.payload is not None
    wire = sent[0]
    legend = dict(result.output_reference_legend)
    assert legend == {
        wire["batch_id"]: "event-long:batch-one",
        wire["event_id"]: "event-long",
        wire["scoring_npc_ids"][0]: "event-long:npc-lin",
        wire["evidence"][0]["id"]: "event-long:fact-invitation",
        wire["evidence"][0]["source_ids"][0]: "template:source-only",
    }
    assert result.payload["evidence_ids"] == ["event-long:fact-invitation"]
    assert result.payload["covered_npc_ids"] == ["event-long:npc-lin"]
    assert result.payload["reason"] == (
        f"{wire['scoring_npc_ids'][0]}发出邀请，依据e1；不能推断双方同意。"
    )
    assert result.usage.requests == 1 and result.accounting.reported_tokens == 15
    assert asdict(result)["output_reference_legend"] == result.output_reference_legend


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["invalid", "http_failure", "cancelled", "timeout"])
async def test_wire_failure_or_cancellation_retains_actual_reference_legend(outcome: str) -> None:
    sent: list[dict[str, Any]] = []
    started = asyncio.Event()

    async def respond(request: httpx.Request) -> httpx.Response:
        wire = json.loads(json.loads(request.content)["messages"][1]["content"])
        sent.append(wire)
        started.set()
        if outcome in {"cancelled", "timeout"}:
            await asyncio.Event().wait()
            raise AssertionError("The transport must have been cancelled.")
        if outcome == "http_failure":
            return httpx.Response(429, json={"error": "wait"})
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": "not JSON"}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    provider = LLMProvider(
        ProviderConfig(
            "test-secret",
            "https://llm.invalid/v1",
            "test-model",
            timeout_seconds=0.03 if outcome == "timeout" else 30,
        ),
        transport=httpx.MockTransport(respond),
    )
    task = asyncio.create_task(
        provider.complete("goodwill_judge", canonical_state(), "Judge.", SCHEMA)
    )
    try:
        if outcome == "cancelled":
            await asyncio.wait_for(started.wait(), 1)
            task.cancel()
            with pytest.raises(ModelCallCancelled) as cancelled:
                await task
            result = cancelled.value.result
            assert cancelled.value.role == "goodwill_judge"
        else:
            result = await asyncio.wait_for(task, 1)
        limits = provider.limits_snapshot()
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await provider.aclose()

    assert len(sent) == result.usage.requests == 1
    assert result.failure is not None and result.failure.attempts == 1
    assert (
        result.failure.code
        == {
            "invalid": FailureCode.INVALID_RESPONSE,
            "http_failure": FailureCode.RATE_LIMIT,
            "cancelled": FailureCode.CANCELLED,
            "timeout": FailureCode.TIMEOUT,
        }[outcome]
    )
    wire = sent[0]
    legend = dict(result.output_reference_legend)
    assert legend[wire["evidence"][0]["id"]] == "event-long:fact-invitation"
    assert legend[wire["scoring_npc_ids"][0]] == "event-long:npc-lin"
    assert len(legend) == 5
    assert result.accounting.reported_tokens == (15 if outcome == "invalid" else None)
    assert result.accounting.unknown_usage_requests == (0 if outcome == "invalid" else 1)
    assert limits.in_flight == limits.active_calls == 0
    assert asdict(result)["output_reference_legend"] == result.output_reference_legend


@pytest.mark.asyncio
@pytest.mark.parametrize("role", ["goodwill_judge", "goodwill_grounding", "npc_dialogue"])
async def test_nonwire_result_does_not_invent_a_reference_legend(role: str) -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "value": 51,
                                    "reason": "旧格式",
                                    "evidence_ids": [],
                                    "covered_npc_ids": [],
                                }
                            )
                        },
                    }
                ]
            },
        )

    provider = LLMProvider(
        ProviderConfig("test-secret", "https://llm.invalid/v1", "test-model"),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await provider.complete(role, {}, "Write JSON.", SCHEMA)
    finally:
        await provider.aclose()
    assert result.ok and result.usage.requests == 1 and result.output_reference_legend == ()


@pytest.mark.asyncio
async def test_concurrent_batches_keep_their_own_actual_reference_legend() -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        wire = json.loads(json.loads(request.content)["messages"][1]["content"])
        await asyncio.sleep(0)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "value": 51,
                                    "reason": wire["evidence"][0]["id"],
                                    "evidence_ids": [wire["evidence"][0]["id"]],
                                    "covered_npc_ids": wire["scoring_npc_ids"],
                                }
                            )
                        },
                    }
                ]
            },
        )

    second = canonical_state()
    second["batch_id"] = "event-long:batch-two"
    second["evidence"][0]["id"] = "event-long:fact-rejection"
    provider = LLMProvider(
        ProviderConfig("test-secret", "https://llm.invalid/v1", "test-model"),
        transport=httpx.MockTransport(respond),
    )
    try:
        results = await asyncio.gather(
            provider.complete("goodwill_judge", canonical_state(), "Judge.", SCHEMA),
            provider.complete("goodwill_judge", second, "Judge.", SCHEMA),
        )
    finally:
        await provider.aclose()

    legends = [dict(result.output_reference_legend) for result in results]
    assert set(legends[0]).isdisjoint(legends[1])
    for result, legend, fact_id in zip(
        results,
        legends,
        ("event-long:fact-invitation", "event-long:fact-rejection"),
        strict=True,
    ):
        assert result.ok and result.payload is not None
        assert legend[result.payload["reason"]] == fact_id
        assert result.payload["evidence_ids"] == [fact_id]
