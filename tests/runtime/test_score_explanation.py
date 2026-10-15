"""Model HTTP response to a visible explanation, with no live provider calls."""

import json

import httpx
import pytest
from choice.ai import LLMProvider, ProviderConfig
from choice.ai.types import FailureCode
from choice.score_explanation import SourceBoundScorer


def scene():
    return {
        "batch_id": "event:batch-3",
        "event_id": "event",
        "epoch": 2,
        "fact_version": 7,
        "scoring_npc_ids": ["event:lin", "event:chen", "event:zhou"],
        "members": [
            {
                "npc_id": "event:lin",
                "name": "林阿姨",
                "goals": [],
                "relations": {},
                "needs": {},
                "memories": [],
            },
            {
                "npc_id": "event:chen",
                "name": "陈立",
                "goals": [],
                "relations": {},
                "needs": {},
                "memories": [],
            },
            {
                "npc_id": "event:zhou",
                "name": "周悦",
                "goals": ["暂时独处"],
                "relations": {},
                "needs": {},
                "memories": [],
            },
        ],
        "evidence": [
            {
                "id": "event:return",
                "kind": "experience",
                "text": "陈立把书归还给我，我接收后向陈立道谢。没有记载陈立回谢。",
                "npc_ids": ["event:lin"],
                "simulation_time_ms": 12,
                "public": False,
                "source_ids": ["event:lin"],
            },
            {
                "id": "event:walk",
                "kind": "activity",
                "text": "周悦走到门廊。",
                "npc_ids": ["event:zhou"],
                "simulation_time_ms": 15,
                "public": True,
                "source_ids": [],
            },
        ],
    }


@pytest.mark.asyncio
async def test_player_can_inspect_original_sources_beside_the_unchanged_ai_score():
    requests = []

    async def respond(request):
        requests.append(json.loads(request.content))
        data = json.loads(requests[0]["messages"][1]["content"])["canonical_input"]
        payload = {
            "value": 63.25,
            "assessments": [
                {
                    "dimension": "friendliness",
                    "evaluation": "positive",
                    "npc_ids": data["scoring_npc_ids"],
                    "evidence_ids": [data["evidence"][0]["id"]],
                },
                {
                    "dimension": "trust",
                    "evaluation": "unknown",
                    "npc_ids": data["scoring_npc_ids"],
                    "evidence_ids": [],
                },
                {
                    "dimension": "cooperation",
                    "evaluation": "mixed",
                    "npc_ids": data["scoring_npc_ids"],
                    "evidence_ids": [data["evidence"][1]["id"]],
                },
            ],
            "covered_npc_ids": data["scoring_npc_ids"],
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130},
            },
        )

    provider = LLMProvider(
        ProviderConfig("test-key", "https://fixture.invalid/v1", "fixture-model"),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await SourceBoundScorer(provider).evaluate(scene())
    finally:
        await provider.aclose()
    assert result.failure is None
    assert len(requests) == result.usage.requests == 1
    assert result.accounting.reported_tokens == 130
    full = result.payload.view("full")
    assert full["value"] == 63.25
    assert full["reason"] == (
        "AI关系评价：全部成员：友善程度偏正向；全部成员：信任程度依据不明确；"
        "全部成员：合作意愿正负并存。"
    )
    assert full["version"] == "source-bound-score-v2"
    assert full["assessments"][0]["npc_names"] == ["林阿姨", "陈立", "周悦"]
    assert full["sources"][0]["record"] == {
        "id": "event:return",
        "kind": "experience",
        "text": "陈立把书归还给我，我接收后向陈立道谢。没有记载陈立回谢。",
        "npc_ids": ["event:lin"],
        "simulation_time_ms": 12,
        "public": False,
        "source_ids": ["event:lin"],
    }
    assert full["sources"][0]["path"] == "/evidence/0"
    assert full["batch_id"] == "event:batch-3"
    assert full["fact_version"] == 7
    assert "双方互相道谢" not in json.dumps(full, ensure_ascii=False)


@pytest.mark.asyncio
async def test_limited_view_reveals_only_the_score_even_when_sources_are_private():
    async def respond(request):
        data = json.loads(json.loads(request.content)["messages"][1]["content"])["canonical_input"]
        payload = {
            "value": 48,
            "assessments": [
                {
                    "dimension": dimension,
                    "evaluation": "negative",
                    "npc_ids": data["scoring_npc_ids"],
                    "evidence_ids": [data["evidence"][0]["id"]],
                }
                for dimension in ("friendliness", "trust", "cooperation")
            ],
            "covered_npc_ids": data["scoring_npc_ids"],
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}]
            },
        )

    provider = LLMProvider(
        ProviderConfig("test-key", "https://fixture.invalid/v1", "fixture-model"),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await SourceBoundScorer(provider).evaluate(scene())
    finally:
        await provider.aclose()
    assert result.failure is None
    assert result.payload.view("limited") == {"value": 48}
    assert result.payload.view("full")["sources"][0]["record"]["public"] is False


@pytest.mark.asyncio
async def test_later_event_changes_cannot_rewrite_an_existing_score_explanation():
    original = scene()

    async def respond(request):
        data = json.loads(json.loads(request.content)["messages"][1]["content"])["canonical_input"]
        original["fact_version"] = 8
        original["members"][0]["name"] = "后来改名"
        original["evidence"][0]["text"] = "后来两人再次交谈。"
        payload = {
            "value": 48,
            "assessments": [
                {
                    "dimension": dimension,
                    "evaluation": "mixed",
                    "npc_ids": data["scoring_npc_ids"],
                    "evidence_ids": [data["evidence"][0]["id"]],
                }
                for dimension in ("friendliness", "trust", "cooperation")
            ],
            "covered_npc_ids": data["scoring_npc_ids"],
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}]
            },
        )

    provider = LLMProvider(
        ProviderConfig("test-key", "https://fixture.invalid/v1", "fixture-model"),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await SourceBoundScorer(provider).evaluate(original)
    finally:
        await provider.aclose()
    assert result.failure is None
    full = result.payload.view("full")
    assert full["fact_version"] == 7
    assert full["assessments"][0]["npc_names"][0] == "林阿姨"
    assert (
        full["sources"][0]["record"]["text"]
        == "陈立把书归还给我，我接收后向陈立道谢。没有记载陈立回谢。"
    )
    full["sources"][0]["record"]["text"] = "修改返回的说明"
    full["member_contexts"][0]["name"] = "修改返回的人物"
    again = result.payload.view("full")
    assert (
        again["sources"][0]["record"]["text"]
        == "陈立把书归还给我，我接收后向陈立道谢。没有记载陈立回谢。"
    )
    assert again["member_contexts"][0]["name"] == "林阿姨"


@pytest.mark.asyncio
async def test_missing_fixed_member_context_stops_scoring_before_a_request():
    incomplete = scene()
    incomplete["members"].pop()
    requests = []

    async def respond(request):
        requests.append(request)
        return httpx.Response(500)

    provider = LLMProvider(
        ProviderConfig("test-key", "https://fixture.invalid/v1", "fixture-model"),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await SourceBoundScorer(provider).evaluate(incomplete)
    finally:
        await provider.aclose()
    assert result.payload is None
    assert result.failure.code == FailureCode.INVALID_REQUEST
    assert requests == []
    assert result.usage.requests == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("name", ["陈立", "陈" * 4000], ids=["ordinary-name", "max-name"])
async def test_a_private_inference_remains_an_inference_owned_by_its_observer(name):
    state = scene()
    state["members"][1]["name"] = name
    memory = {
        "id": "event:chen-guess",
        "kind": "inference",
        "text": "来源 event:return；我猜林阿姨仍有顾虑，尚未问过她。",
        "npc_ids": ["event:chen"],
        "simulation_time_ms": 18,
        "public": False,
        "source_ids": ["event:return"],
    }
    state["members"][1]["memories"].append(memory)

    async def respond(request):
        data = json.loads(json.loads(request.content)["messages"][1]["content"])["canonical_input"]
        payload = {
            "value": 49,
            "assessments": [
                {
                    "dimension": "friendliness",
                    "evaluation": "mixed",
                    "npc_ids": data["scoring_npc_ids"],
                    "evidence_ids": [],
                },
                {
                    "dimension": "trust",
                    "evaluation": "unknown",
                    "npc_ids": [data["members"][1]["npc_id"]],
                    "evidence_ids": [data["members"][1]["memories"][0]["id"]],
                },
                {
                    "dimension": "cooperation",
                    "evaluation": "unknown",
                    "npc_ids": [data["members"][2]["npc_id"]],
                    "evidence_ids": [],
                },
            ],
            "covered_npc_ids": data["scoring_npc_ids"],
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}]
            },
        )

    provider = LLMProvider(
        ProviderConfig("test-key", "https://fixture.invalid/v1", "fixture-model"),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await SourceBoundScorer(provider).evaluate(state)
    finally:
        await provider.aclose()
    assert result.failure is None
    full = result.payload.view("full")
    assert full["sources"] == [
        {
            "path": "/members/1/memories/0",
            "memory_owner_npc_id": "event:chen",
            "memory_owner_name": name,
            "record": memory,
        }
    ]
    assert full["assessments"][1]["npc_ids"] == ["event:chen"]
    assert full["assessments"][1]["npc_names"] == [name]
    assert len(full["reason"]) <= 4000
    if name == "陈立":
        assert "涉及陈立：信任程度依据不明确" in full["reason"]
    assert "涉及周悦：合作意愿依据不明确" in full["reason"]


@pytest.mark.asyncio
async def test_a_previous_batchs_model_response_cannot_score_a_new_batch():
    requests = []
    previous_payload = None

    async def respond(request):
        nonlocal previous_payload
        requests.append(json.loads(request.content))
        data = json.loads(requests[-1]["messages"][1]["content"])["canonical_input"]
        if previous_payload is None:
            previous_payload = {
                "value": 48,
                "assessments": [
                    {
                        "dimension": dimension,
                        "evaluation": "mixed",
                        "npc_ids": data["scoring_npc_ids"],
                        "evidence_ids": [data["evidence"][0]["id"]],
                    }
                    for dimension in ("friendliness", "trust", "cooperation")
                ],
                "covered_npc_ids": data["scoring_npc_ids"],
            }
        return httpx.Response(
            200,
            json={
                "choices": [
                    {"finish_reason": "stop", "message": {"content": json.dumps(previous_payload)}}
                ],
                "usage": {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130},
            },
        )

    provider = LLMProvider(
        ProviderConfig("test-key", "https://fixture.invalid/v1", "fixture-model"),
        transport=httpx.MockTransport(respond),
    )
    try:
        scorer = SourceBoundScorer(provider)
        old = await scorer.evaluate(scene())
        next_batch = scene()
        next_batch["batch_id"] = "event:batch-4"
        next_batch["fact_version"] = 8
        new = await scorer.evaluate(next_batch)
    finally:
        await provider.aclose()
    assert old.failure is None
    assert new.payload is None
    assert new.failure.code == FailureCode.INVALID_RESPONSE
    assert new.usage.requests == 1
    assert new.accounting.reported_tokens == 130
    assert len(requests) == 2


@pytest.mark.parametrize("problem", ["new-factual-prose", "unassessed-member"])
@pytest.mark.asyncio
async def test_invalid_explanations_do_not_publish_a_score_or_retry(problem):
    requests = []

    async def respond(request):
        requests.append(json.loads(request.content))
        data = json.loads(requests[-1]["messages"][1]["content"])["canonical_input"]
        payload = {
            "value": 90,
            "assessments": [
                {
                    "dimension": dimension,
                    "evaluation": "positive",
                    "npc_ids": data["scoring_npc_ids"][:2]
                    if problem == "unassessed-member"
                    else data["scoring_npc_ids"],
                    "evidence_ids": [data["evidence"][0]["id"]],
                }
                for dimension in ("friendliness", "trust", "cooperation")
            ],
            "covered_npc_ids": data["scoring_npc_ids"],
        }
        if problem == "new-factual-prose":
            payload["assessments"][0]["reason"] = "所有人互相道谢，没有人受到排斥。"
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130},
            },
        )

    provider = LLMProvider(
        ProviderConfig("test-key", "https://fixture.invalid/v1", "fixture-model", max_attempts=5),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await SourceBoundScorer(provider).evaluate(scene())
    finally:
        await provider.aclose()
    assert result.payload is None
    assert result.failure.code == FailureCode.INVALID_RESPONSE
    assert len(requests) == result.usage.requests == 1
    assert result.accounting.reported_tokens == 130
