"""Individual requests keep one frozen snapshot and account for the entire workflow."""

import asyncio
import json
from typing import Any

import httpx
import pytest
from choice.ai import LLMProvider, ProviderConfig
from choice.ai.types import FailureCode, ModelCallCancelled
from choice.judge_wire import encode_goodwill
from choice.polarity_review import POLARITY_ROLE, PolarityReviewer


def material(count: int = 2) -> tuple[dict[str, Any], list[dict[str, Any]]]:
    state = {
        "batch_id": "event:batch",
        "event_id": "event",
        "epoch": 1,
        "fact_version": 3,
        "scoring_npc_ids": ["event:a", "event:b", "event:c"],
        "members": [
            {
                "npc_id": "event:" + n,
                "name": name,
                "goals": [],
                "needs": {},
                "relations": {},
                "memories": [],
            }
            for n, name in zip("abc", ["安宁", "白帆", "陈立"], strict=True)
        ],
        "evidence": [
            {
                "id": "event:record",
                "kind": "experience",
                "text": "白帆按约帮我收好了书。",
                "npc_ids": ["event:a"],
                "source_ids": ["event:a"],
                "public": False,
                "simulation_time_ms": 1,
            }
        ],
    }
    claims = [
        {
            "id": f"q{i}",
            "dimension": "cooperation",
            "polarity": "positive",
            "npc_ids": ["event:a", "event:b"],
            "selected_sources": [{"kind": "evidence", "id": "event:record"}],
        }
        for i in range(count)
    ]
    return state, claims


def response(
    state: dict[str, Any], status: str = "supported", usage: bool = True
) -> httpx.Response:
    assert len(state["questions"]) == 1
    question = state["questions"][0]
    payload = {
        "checks": {
            question["id"]: {
                "status": status,
                "basis_kind": "direct_relationship_action",
                "basis_refs": question["claim"]["selected_source_refs"],
            }
        }
    }
    body: dict[str, Any] = {
        "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}]
    }
    if usage:
        body["usage"] = {"prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100}
    return httpx.Response(200, json=body)


@pytest.mark.parametrize("first_status", ["supported", "unsupported"])
async def test_individual_review_freezes_all_claims_and_keeps_unknown_usage(
    first_status: str,
) -> None:
    canonical, claims = material()
    original = json.loads(json.dumps(canonical))
    sent = []

    def fixture(request: httpx.Request) -> httpx.Response:
        state = json.loads(json.loads(request.content)["messages"][1]["content"])
        sent.append(state)
        assert encode_goodwill(original).restore_state(state["canonical_input"]) == original
        assert state["questions"][0]["id"] == f"q{len(sent) - 1}"
        canonical["members"][0]["name"] = "之后的名字"
        claims[-1]["selected_sources"][0]["id"] = "another-event:record"
        return response(
            state, first_status if len(sent) == 1 else "supported", usage=len(sent) == 1
        )

    provider = LLMProvider(
        ProviderConfig("fixture-key", "https://fixture.invalid/v1", "fixture"),
        transport=httpx.MockTransport(fixture),
    )
    try:
        result = await PolarityReviewer(provider).evaluate_individually(canonical, claims)
    finally:
        await provider.aclose()
    assert result.ok and result.payload is not None and len(sent) == 2
    assert result.usage.requests == 2 and result.usage.total_tokens is None
    assert (
        result.accounting.reported_tokens == 100 and result.accounting.unknown_usage_requests == 1
    )
    view = result.payload.view()
    assert list(view["checks"]) == ["q0", "q1"]
    assert view["request_mode"] == "individual"
    assert view["all_supported"] is (first_status == "supported")
    assert json.loads(result.payload.canonical_json) == original
    assert "value" not in view and "M" not in view


@pytest.mark.parametrize("invalid", ["late_source", "multiple_sources"])
async def test_individual_review_validates_every_question_before_sending(invalid: str) -> None:
    canonical, claims = material()
    if invalid == "late_source":
        claims[-1]["selected_sources"][0]["id"] = "unknown"
    else:
        claims[-1]["selected_sources"].append({"kind": "member_context", "id": "event:a"})

    def forbidden(request: httpx.Request) -> httpx.Response:
        pytest.fail("Every question must be validated before the first real request.")

    provider = LLMProvider(
        ProviderConfig("fixture-key", "https://fixture.invalid/v1", "fixture"),
        transport=httpx.MockTransport(forbidden),
    )
    try:
        result = await PolarityReviewer(provider).evaluate_individually(canonical, claims)
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_REQUEST
    assert result.usage.requests == 0


async def test_individual_review_stops_on_provider_failure_without_losing_prior_usage() -> None:
    canonical, claims = material(3)
    sent = []

    def fixture(request: httpx.Request) -> httpx.Response:
        state = json.loads(json.loads(request.content)["messages"][1]["content"])
        sent.append(state)
        return response(state) if len(sent) == 1 else httpx.Response(503, json={"error": "busy"})

    provider = LLMProvider(
        ProviderConfig("fixture-key", "https://fixture.invalid/v1", "fixture", max_attempts=1),
        transport=httpx.MockTransport(fixture),
    )
    try:
        result = await PolarityReviewer(provider).evaluate_individually(canonical, claims)
    finally:
        await provider.aclose()
    assert result.payload is None and result.failure is not None
    assert result.failure.status_code == 503 and len(sent) == result.usage.requests == 2
    assert (
        result.accounting.reported_tokens == 100 and result.accounting.unknown_usage_requests == 1
    )
    assert result.usage.total_tokens is None


async def test_individual_review_cancellation_keeps_sent_request_accounting() -> None:
    canonical, claims = material(3)
    second_started = asyncio.Event()
    never = asyncio.Event()
    sent = []

    async def fixture(request: httpx.Request) -> httpx.Response:
        state = json.loads(json.loads(request.content)["messages"][1]["content"])
        sent.append(state)
        if len(sent) == 2:
            second_started.set()
            await never.wait()
        return response(state)

    provider = LLMProvider(
        ProviderConfig("fixture-key", "https://fixture.invalid/v1", "fixture"),
        transport=httpx.MockTransport(fixture),
    )
    task = asyncio.create_task(PolarityReviewer(provider).evaluate_individually(canonical, claims))
    try:
        await asyncio.wait_for(second_started.wait(), timeout=5)
        task.cancel()
        with pytest.raises(ModelCallCancelled) as cancelled:
            await task
    finally:
        if not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        await provider.aclose()
    result = cancelled.value.result
    assert cancelled.value.role == POLARITY_ROLE
    assert result.payload is None and result.failure is not None
    assert result.failure.code == FailureCode.CANCELLED
    assert len(sent) == result.usage.requests == 2
    assert (
        result.accounting.reported_tokens == 100 and result.accounting.unknown_usage_requests == 1
    )


async def test_individual_review_accepts_more_than_one_batch_without_combining_questions() -> None:
    canonical, claims = material(25)
    sent = []

    def fixture(request: httpx.Request) -> httpx.Response:
        state = json.loads(json.loads(request.content)["messages"][1]["content"])
        sent.append(state)
        return response(state)

    provider = LLMProvider(
        ProviderConfig("fixture-key", "https://fixture.invalid/v1", "fixture"),
        transport=httpx.MockTransport(fixture),
    )
    try:
        result = await PolarityReviewer(provider).evaluate_individually(canonical, claims)
    finally:
        await provider.aclose()
    assert result.ok and result.payload is not None
    assert result.usage.requests == len(sent) == len(result.payload.view()["checks"]) == 25
    assert result.accounting.reported_tokens == 2500
