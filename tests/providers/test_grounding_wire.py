"""Public HTTP contracts for a future lossless grounding transport.

These authored replies exercise transport and strict validation, not AI quality.
The draft's prose/legend namespace remains separate from typed transport IDs.
"""

import asyncio
import json
from copy import deepcopy
from typing import Any

import httpx
import pytest
from choice.ai import FailureCode, LLMProvider, ProviderConfig
from choice.ai.types import ModelCallCancelled, ModelResult
from choice.grounding import (
    GROUNDING_INSTRUCTIONS,
    GROUNDING_ROLE,
    FactGroundingReviewer,
    GroundingDraft,
    GroundingVerdict,
    grounding_input,
)
from choice.grounding_wire import encode_grounding
from choice.judge_wire import encode_goodwill


def frozen_input() -> dict[str, Any]:
    event = "frozen-event-" + "0123456789abcdef" * 5
    people = [f"{event}:person-{index:02d}" for index in range(20)]
    people[2] += "/~neighbor"
    fact = f"{event}:fact-returned-book"
    source_only = f"{event}:source-only-notice"
    members = [
        {
            "npc_id": npc_id,
            "name": "同名邻居" if index in {8, 9} else f"居民{index:02d}",
            "goals": ["根据自己的经历决定是否交流。"],
            "needs": {"rest": index / 100},
            "relations": {people[2]: {"goodwill": 0.2, "note": "只知道这次还书。"}},
            "memories": [
                {
                    "id": fact if index == 6 else f"{event}:memory-{index:02d}",
                    "kind": "experience",
                    "text": f"来源 {fact}；我看到还书，但不知道之后的事情。🙂\n",
                    "npc_ids": [npc_id],
                    "source_ids": [fact, source_only],
                    "time_ms": 1700 + index,
                    "public": False,
                },
                {
                    "id": f"{event}:unquoted-memory-{index:02d}",
                    "kind": "reflection",
                    "text": f"原话保留技术字符串 {people[0]}；这不是来源前缀。",
                    "npc_ids": [npc_id],
                    "source_ids": [source_only],
                    "time_ms": 1800 + index,
                    "public": False,
                },
            ],
            "private_context": {"mood": "focused", "unknown_extra": ["原值", index]},
        }
        for index, npc_id in enumerate(people)
    ]
    members.reverse()
    record = {
        "id": fact,
        "kind": "conversation",
        "text": "居民00归还书籍，居民01接收并道谢；没有双方互谢的记录。",
        "npc_ids": people[:2],
        "source_ids": [source_only],
        "time_ms": 1600,
        "public": True,
    }
    return {
        "batch_id": f"{event}:batch-17",
        "event_id": event,
        "epoch": 2,
        "fact_version": 17,
        "scoring_npc_ids": [member["npc_id"] for member in members],
        "evidence": [
            record,
            deepcopy(record),
            {**deepcopy(record), "id": f"{event}:unquoted-fact", "text": "书架仍在原处。"},
        ],
        "members": members,
        "opaque_context": {"sequence": ["完整", 2, {"keep": True}]},
    }


def draft_for(canonical: dict[str, Any], *, empty_legend: bool = False) -> GroundingDraft:
    members = canonical["members"]
    legend = (
        ()
        if empty_legend
        else (
            ("draft.n1", members[13]["npc_id"]),
            ("draft.n19", members[18]["npc_id"]),
            ("draft.n-other", members[13]["npc_id"]),
            ("draft.e1", canonical["evidence"][0]["id"]),
            ("draft.source", canonical["evidence"][0]["source_ids"][0]),
        )
    )
    return GroundingDraft(
        "居民00还书，居民01接收并道谢。\n这不等于双方互谢或长期信任。",
        (canonical["evidence"][0]["id"], members[3]["memories"][1]["id"]),
        tuple(canonical["scoring_npc_ids"]),
        legend,
    )


def transport_reply(canonical: dict[str, Any], draft: GroundingDraft) -> dict[str, Any]:
    wire = json.loads(encode_goodwill(canonical).wire_json)
    return {
        "checks": [
            {
                "quote": draft.reason,
                "evidence_paths": ["/evidence/0"],
                "basis": "固定 HTTP 替身：仅验证引用恢复和契约，不代表真实模型判断。",
                "status": "supported",
            }
        ],
        "reason": "归还、接收及道谢的方向与来源一致，没有补充双方互谢。",
        "evidence_ids": [wire["evidence"][0]["id"]],
        "covered_npc_ids": wire["scoring_npc_ids"],
        "evidence_paths": ["/evidence/0"],
        "verdict": "grounded",
    }


def http_response(payload: dict[str, Any]) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
        },
    )


def provider(transport: httpx.MockTransport) -> LLMProvider:
    return LLMProvider(
        ProviderConfig(
            "grounding-wire-test-secret",
            "https://llm.invalid/v1",
            "grounding-wire-test-model",
            max_context_bytes=1_000_000,
            max_tokens_per_window=2_000_000,
            max_attempts=3,
        ),
        transport=transport,
    )


async def review_reply(
    canonical: dict[str, Any], draft: GroundingDraft, payload: dict[str, Any]
) -> tuple[ModelResult[GroundingVerdict], list[dict[str, Any]]]:
    bodies: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return http_response(payload)

    llm = provider(httpx.MockTransport(respond))
    try:
        result = await FactGroundingReviewer(llm).review(canonical, draft)
        assert llm.limits_snapshot().active_calls == llm.limits_snapshot().in_flight == 0
    finally:
        await llm.aclose()
    return result, bodies


def escaped(component: str) -> str:
    return component.replace("~", "~0").replace("/", "~1")


@pytest.mark.asyncio
@pytest.mark.parametrize("empty_legend", [False, True])
async def test_full_twenty_member_http_roundtrip_retains_all_material_and_navigation(
    empty_legend: bool,
) -> None:
    canonical = frozen_input()
    draft = draft_for(canonical, empty_legend=empty_legend)
    untouched = deepcopy(canonical)
    original_input = grounding_input(canonical, draft)
    result, bodies = await review_reply(canonical, draft, transport_reply(canonical, draft))
    assert len(bodies) == result.usage.requests == 1
    assert result.accounting.reported_tokens == 15
    assert canonical == untouched and grounding_input(canonical, draft) == original_input
    sent = json.loads(bodies[0]["messages"][1]["content"])
    encoded = encode_goodwill(canonical)
    assert sent["canonical_input"]["event_id"] != canonical["event_id"], (
        "Grounding still sends the complete canonical long-ID tree without transport encoding."
    )
    assert encoded.restore_state(sent["canonical_input"]) == canonical
    assert len(sent["canonical_input"]["members"]) == 20
    assert len(sent["canonical_input"]["evidence"]) == 3
    assert sum(len(member["memories"]) for member in sent["canonical_input"]["members"]) == 40
    aliases = {identity: alias for alias, identity in encoded.alias_to_id.items()}
    assert sent["draft"] == {
        "reason": draft.reason,
        "evidence_ids": [aliases[identity] for identity in draft.evidence_ids],
        "covered_npc_ids": [aliases[identity] for identity in draft.covered_npc_ids],
    }
    assert sent["draft_reference_legend"] == {
        key: aliases[identity] for key, identity in dict(draft.output_reference_legend).items()
    }
    assert sent["member_reference_index"] == original_input["member_reference_index"]
    assert "".join(sent["draft_coverage_index"]) == draft.reason
    assert sent["draft_coverage_index"][-1].endswith("长期信任。")
    assert sent["source_reference_index"] == {
        aliases[identity]: paths
        for identity, paths in original_input["source_reference_index"].items()
    }
    source_only = canonical["evidence"][0]["source_ids"][0]
    assert aliases[source_only] not in sent["source_reference_index"]
    duplicate = aliases[canonical["evidence"][0]["id"]]
    assert sent["source_reference_index"][duplicate] == [
        "/evidence/0",
        "/evidence/1",
        "/members/13/memories/0",
    ]
    assert len(json.dumps(sent, ensure_ascii=False).encode()) < len(
        json.dumps(original_input, ensure_ascii=False).encode()
    )
    assert result.ok and result.payload is not None
    assert result.payload.evidence_ids == [canonical["evidence"][0]["id"]]
    assert result.payload.covered_npc_ids == canonical["scoring_npc_ids"]
    assert result.payload.checks[0].quote == draft.reason


@pytest.mark.asyncio
async def test_old_draft_and_new_transport_alias_collision_does_not_reinterpret_prose() -> None:
    canonical = frozen_input()
    encoded = encode_goodwill(canonical)
    aliases = {identity: alias for alias, identity in encoded.alias_to_id.items()}
    first, other = canonical["members"][0], canonical["members"][7]
    collision = aliases[first["npc_id"]]
    draft = GroundingDraft(
        f"{collision}表示不知道后续事情。\n这里只复述其有限经历。",
        (canonical["evidence"][0]["id"],),
        tuple(canonical["scoring_npc_ids"]),
        ((collision, other["npc_id"]), ("old.e1", canonical["evidence"][0]["id"])),
    )
    payload = transport_reply(canonical, draft)
    payload["reason"] = f"原稿里的 {collision} 按初稿映射理解，未换成另一位居民。"
    result, bodies = await review_reply(canonical, draft, payload)
    sent = json.loads(bodies[0]["messages"][1]["content"])
    assert sent["draft_reference_legend"][collision] == aliases[other["npc_id"]], (
        "An old prose alias must keep its own binding while its typed legend value is transported."
    )
    assert sent["canonical_input"]["members"][0]["npc_id"] == collision
    assert sent["member_reference_index"][7]["draft_references"] == [collision]
    assert sent["member_reference_index"][0]["draft_references"] == []
    assert sent["draft"]["reason"] == draft.reason
    assert result.ok and result.payload is not None
    assert result.payload.reason == payload["reason"]
    assert result.payload.checks[0].quote == draft.reason
    assert result.payload.covered_npc_ids == canonical["scoring_npc_ids"]


@pytest.mark.asyncio
async def test_relation_pointer_decodes_only_the_typed_key_then_passes_canonical_validation() -> (
    None
):
    canonical = frozen_input()
    draft = draft_for(canonical)
    encoded = json.loads(encode_goodwill(canonical).wire_json)
    wire_key = next(iter(encoded["members"][0]["relations"]))
    actual_key = next(iter(canonical["members"][0]["relations"]))
    assert "/" in actual_key and "~" in actual_key
    wire_pointer = f"/members/0/relations/{escaped(wire_key)}/note"
    canonical_pointer = f"/members/0/relations/{escaped(actual_key)}/note"
    payload = transport_reply(canonical, draft)
    payload["evidence_paths"] = [wire_pointer]
    payload["checks"][0]["evidence_paths"] = [wire_pointer]
    result, bodies = await review_reply(canonical, draft, payload)
    assert len(bodies) == result.usage.requests == 1
    assert result.accounting.reported_tokens == 15
    assert result.ok and result.payload is not None, result.failure
    assert result.payload.evidence_paths == [canonical_pointer]
    assert result.payload.checks[0].evidence_paths == [canonical_pointer]
    assert result.payload.checks[0].quote == draft.reason


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid",
    [
        "unknown_alias",
        "other_batch_alias",
        "source_only_evidence",
        "canonical_id",
        "missing_member",
        "missing_quote",
        "canonical_prefix",
        "navigation_prefix",
        "coverage_navigation",
        "missing_relation",
        "malformed_escape",
    ],
)
async def test_wire_response_cannot_bypass_source_roster_quote_or_pointer_boundaries(
    invalid: str,
) -> None:
    canonical = frozen_input()
    draft = draft_for(canonical)
    payload = transport_reply(canonical, draft)
    encoded = encode_goodwill(canonical)
    if invalid == "unknown_alias":
        payload["evidence_ids"] = ["not-in-this-request.e1"]
    elif invalid == "other_batch_alias":
        other = deepcopy(canonical)
        other["batch_id"] += "-other"
        payload["evidence_ids"] = [
            json.loads(encode_goodwill(other).wire_json)["evidence"][0]["id"]
        ]
    elif invalid == "source_only_evidence":
        source = canonical["evidence"][0]["source_ids"][0]
        payload["evidence_ids"] = [
            alias for alias, identity in encoded.alias_to_id.items() if identity == source
        ]
    elif invalid == "canonical_id":
        payload["evidence_ids"] = [canonical["evidence"][0]["id"]]
    elif invalid == "missing_member":
        payload["covered_npc_ids"].pop()
    elif invalid == "missing_quote":
        payload["checks"][0]["quote"] = draft.reason.split("\n", 1)[0]
    else:
        pointer = {
            "canonical_prefix": "/canonical_input/evidence/0",
            "navigation_prefix": "/source_reference_index/anything",
            "coverage_navigation": "/draft_coverage_index/0",
            "missing_relation": "/members/0/relations/absent/note",
            "malformed_escape": "/members/0/relations/bad~2key/note",
        }[invalid]
        payload["evidence_paths"] = [pointer]
        payload["checks"][0]["evidence_paths"] = [pointer]
    untouched = deepcopy(payload)
    result, bodies = await review_reply(canonical, draft, payload)
    assert result.payload is None and result.failure is not None
    assert result.failure.code == FailureCode.INVALID_RESPONSE
    assert len(bodies) == result.usage.requests == 1
    assert result.accounting.reported_tokens == result.usage.total_tokens == 15
    assert result.accounting.unknown_usage_requests == 0
    assert payload == untouched


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["success", "http_failure", "cancelled"])
async def test_sent_grounding_transport_keeps_actual_accounting_and_original_input(
    outcome: str,
) -> None:
    canonical = frozen_input()
    draft = draft_for(canonical)
    original = grounding_input(canonical, draft)
    untouched = deepcopy(original)
    bodies: list[dict[str, Any]] = []
    sent = asyncio.Event()
    hold = asyncio.Event()

    async def respond(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        sent.set()
        if outcome == "cancelled":
            await hold.wait()
        if outcome == "http_failure":
            return httpx.Response(429, headers={"Retry-After": "10"})
        return http_response(transport_reply(canonical, draft))

    llm = provider(httpx.MockTransport(respond))
    try:
        task = asyncio.create_task(
            llm.complete(
                GROUNDING_ROLE,
                original,
                GROUNDING_INSTRUCTIONS,
                GroundingVerdict.model_json_schema(),
            )
        )
        await asyncio.wait_for(sent.wait(), timeout=1)
        if outcome == "cancelled":
            task.cancel()
            with pytest.raises(ModelCallCancelled) as cancelled:
                await task
            result = cancelled.value.result
            assert result.failure is not None and result.failure.code == FailureCode.CANCELLED
        else:
            result = await task
        assert len(bodies) == result.usage.requests == 1
        assert original == untouched and canonical == untouched["canonical_input"]
        assert llm.limits_snapshot().active_calls == llm.limits_snapshot().in_flight == 0
        if outcome == "success":
            assert result.accounting.reported_tokens == result.usage.total_tokens == 15
            assert result.accounting.unknown_usage_requests == 0
        else:
            assert result.accounting.reported_tokens is None
            assert result.accounting.unknown_usage_requests == 1
            if outcome == "http_failure":
                assert result.failure is not None and result.failure.code == FailureCode.RATE_LIMIT
                assert result.failure.retry_after_seconds == 10
        captured = json.loads(bodies[0]["messages"][1]["content"])
        assert captured["canonical_input"]["event_id"] != canonical["event_id"], (
            "The accounting survives, but the sent grounding body is still unencoded."
        )
        assert encode_goodwill(canonical).restore_state(captured["canonical_input"]) == canonical
        assert captured["draft"]["reason"] == draft.reason
        if outcome == "success":
            assert result.ok and result.payload is not None
            assert result.payload["evidence_ids"] == [canonical["evidence"][0]["id"]]
            assert result.payload["covered_npc_ids"] == canonical["scoring_npc_ids"]
    finally:
        await llm.aclose()


@pytest.mark.asyncio
async def test_unchanged_narrative_ids_have_an_explicit_transport_bridge() -> None:
    canonical = frozen_input()
    raw_id = canonical["members"][0]["npc_id"]
    draft = draft_for(canonical)
    draft = GroundingDraft(
        draft.reason + f"\n原稿逐字提及 {raw_id}。",
        draft.evidence_ids,
        draft.covered_npc_ids,
        draft.output_reference_legend,
    )
    original = grounding_input(canonical, draft)
    result, bodies = await review_reply(canonical, draft, transport_reply(canonical, draft))
    sent = json.loads(bodies[0]["messages"][1]["content"])
    assert result.ok and result.payload is not None
    assert sent["draft"]["reason"] == result.payload.checks[0].quote == draft.reason
    assert (
        sent["narrative_reference_bridge"][raw_id]
        == sent["canonical_input"]["members"][0]["npc_id"]
    )
    narrative_id = canonical["scoring_npc_ids"][-1]
    assert (
        sent["narrative_reference_bridge"][narrative_id]
        == sent["canonical_input"]["scoring_npc_ids"][-1]
    )
    assert (
        sent["canonical_input"]["members"][0]["memories"][1]["text"]
        == canonical["members"][0]["memories"][1]["text"]
    )
    assert encode_grounding(original).restore_state(sent) == original


@pytest.mark.asyncio
@pytest.mark.parametrize("misuse", [None, "evidence", "member", "path"])
async def test_unresolved_alias_looking_old_binding_roundtrips_but_is_not_eligible(
    misuse: str | None,
) -> None:
    canonical = frozen_input()
    # This literal is absent from canonical IDs, although it looks exactly like a
    # valid transport alias. It must not inherit that alias's actual member.
    unknown = json.loads(encode_goodwill(canonical).wire_json)["members"][0]["npc_id"]
    draft = draft_for(canonical)
    draft = GroundingDraft(
        draft.reason,
        draft.evidence_ids,
        draft.covered_npc_ids,
        (*draft.output_reference_legend, ("old.unresolved", unknown)),
    )
    original = grounding_input(canonical, draft)
    codec = encode_grounding(original)
    payload = transport_reply(canonical, draft)
    sent_state = json.loads(codec.wire_json)
    auxiliary = sent_state["draft_reference_legend"]["old.unresolved"]
    assert auxiliary != unknown and codec.unresolved_alias_to_id[auxiliary] == unknown
    assert auxiliary in sent_state["unresolved_reference_aliases"]
    if misuse == "evidence":
        payload["evidence_ids"] = [auxiliary]
    elif misuse == "member":
        payload["covered_npc_ids"][0] = auxiliary
    elif misuse == "path":
        payload["evidence_paths"] = ["/unresolved_reference_aliases/0"]
    result, bodies = await review_reply(canonical, draft, payload)
    captured = json.loads(bodies[0]["messages"][1]["content"])
    assert codec.restore_state(captured) == original
    assert all(
        "old.unresolved" not in row["draft_references"]
        for row in captured["member_reference_index"]
    )
    assert auxiliary not in captured["source_reference_index"]
    assert auxiliary not in codec.canonical_codec.alias_to_id
    assert result.output_reference_legend == ()
    assert result.usage.requests == 1 and result.accounting.reported_tokens == 15
    if misuse is None:
        assert result.ok
    else:
        assert result.failure is not None and result.failure.code == FailureCode.INVALID_RESPONSE


@pytest.mark.asyncio
async def test_empty_record_batch_does_not_create_an_evidence_alias() -> None:
    canonical = frozen_input()
    canonical["evidence"] = []
    for member in canonical["members"]:
        member["memories"] = []
    draft = GroundingDraft(
        "人物列表仍完整，具体互动没有材料。", (), tuple(canonical["scoring_npc_ids"])
    )
    wire = json.loads(encode_goodwill(canonical).wire_json)
    payload = {
        "verdict": "uncertain",
        "reason": "没有具体互动材料。",
        "evidence_ids": [],
        "covered_npc_ids": wire["scoring_npc_ids"],
        "evidence_paths": ["/members/0/name"],
        "checks": [
            {
                "quote": draft.reason,
                "evidence_paths": ["/members/0/name"],
                "basis": "固定 HTTP 替身：仅验证无材料时的契约，不代表真实模型判断。",
                "status": "uncertain",
            }
        ],
    }
    result, bodies = await review_reply(canonical, draft, payload)
    assert result.ok and result.payload is not None and result.payload.verdict == "uncertain"
    assert len(bodies) == result.usage.requests == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("fault", "failure"),
    [
        ("secret", FailureCode.INVALID_REQUEST),
        ("missing_owner", FailureCode.INVALID_REQUEST),
        ("canonical_ceiling", FailureCode.CONTEXT_LIMIT),
    ],
)
async def test_grounding_checks_complete_canonical_input_before_rewriting_or_reserving(
    fault: str,
    failure: FailureCode,
) -> None:
    canonical = frozen_input()
    if fault == "secret":
        canonical["members"][0]["memories"][0]["source_ids"].append("grounding-wire-test-secret")
    elif fault == "missing_owner":
        del canonical["members"][0]["memories"][0]["npc_ids"]
    else:
        canonical["evidence"][0]["text"] = "完整材料" * 200_000
    draft = draft_for(canonical)
    original = deepcopy(canonical)
    result, bodies = await review_reply(canonical, draft, transport_reply(frozen_input(), draft))
    assert result.payload is None and result.failure is not None
    assert result.failure.code == failure
    assert bodies == [] and result.usage.requests == 0
    assert result.accounting.unknown_usage_requests == 0
    assert result.accounting.estimated_tokens == 0
    assert canonical == original


@pytest.mark.parametrize(
    "reason",
    [
        " 甲说：“我愿意，明天来。”\r\n\n乙尚未回应；🙂尾句。 \t\n",
        "很多，短句；" * 100 + "不能丢掉的最后一句。",
        "没有标点的完整尾段🙂",
        "一；二；三。\r\n\t ",
    ],
)
def test_coverage_navigation_preserves_every_character_without_changing_the_frozen_input(
    reason: str,
) -> None:
    canonical = frozen_input()
    draft = GroundingDraft(reason, (), tuple(canonical["scoring_npc_ids"]))
    original = grounding_input(canonical, draft)
    untouched = deepcopy(original)
    codec = encode_grounding(original)
    wire = json.loads(codec.wire_json)
    parts = wire["draft_coverage_index"]
    assert 1 <= len(parts) <= 32
    assert all(part.strip() for part in parts)
    assert all(part.strip() not in {"”", "’", "」", "』"} for part in parts)
    assert "".join(parts) == wire["draft"]["reason"] == reason
    assert codec.restore_state(wire) == original == untouched


def test_coverage_navigation_keeps_comma_scope_and_its_statement_in_one_piece() -> None:
    canonical = frozen_input()
    reason = "旧记录有帮助完成；仅就今天这些现场活动，材料没有新增帮助完成的记载。"
    draft = GroundingDraft(reason, (), tuple(canonical["scoring_npc_ids"]))
    codec = encode_grounding(grounding_input(canonical, draft))
    parts = json.loads(codec.wire_json)["draft_coverage_index"]
    assert "仅就今天这些现场活动，材料没有新增帮助完成的记载。" in parts
    assert "".join(parts) == reason
