"""A real HTTP reviewer must account for the unchanged draft before accepting it."""

import json
from copy import deepcopy
from typing import Any

import httpx
import pytest
from choice.ai import FailureCode, LLMProvider, ProviderConfig
from choice.ai.types import ModelResult
from choice.grounding import (
    FactGroundingReviewer,
    GroundingDraft,
    GroundingVerdict,
    grounding_input,
)
from choice.grounding_wire import encode_grounding
from choice.judge_wire import encode_goodwill

FIRST = "陈立还书，林阿姨道谢。\n"
SECOND = "这次互动礼貌，但不足以判断长期信任。"
REASON = FIRST + SECOND


def canonical_input() -> dict[str, Any]:
    members = [
        {
            "npc_id": f"event:npc-{index}",
            "name": ("陈立", "林阿姨", "周悦")[index] if index < 3 else f"邻居{index}",
            "relations": {},
            "memories": [
                {
                    "id": f"event:memory-{index}",
                    "text": f"来源 event:npc-{index}；我的私人经历{index}，不知道其他约定。",
                    "source_ids": [f"event:npc-{index}"],
                    "npc_ids": [f"event:npc-{index}"],
                }
            ],
        }
        for index in range(20)
    ]
    return {
        "batch_id": "event:batch-7",
        "event_id": "event",
        "epoch": 1,
        "fact_version": 7,
        "scoring_npc_ids": [member["npc_id"] for member in members],
        "evidence": [
            {
                "id": "event:fact-7",
                "text": "陈立还书，林阿姨接书并向陈立道谢；没有陈立回谢的记录。",
                "npc_ids": ["event:npc-0", "event:npc-1"],
                "source_ids": ["authored:interaction"],
            }
        ],
        "members": members,
    }


def reply() -> dict[str, Any]:
    return {
        "verdict": "grounded",
        "reason": "事实方向一致，礼貌与信任范围是基于材料的谨慎关系评价。",
        "evidence_ids": ["event:fact-7"],
        "covered_npc_ids": canonical_input()["scoring_npc_ids"],
        "evidence_paths": ["/evidence/0"],
        "checks": [
            {
                "quote": FIRST,
                "evidence_paths": ["/evidence/0"],
                "basis": "陈立还书；林阿姨接书并向陈立道谢。",
                "status": "supported",
            },
            {
                "quote": SECOND,
                "evidence_paths": ["/evidence/0"],
                "basis": "礼貌评价依据还书和接书道谢，没有确定长期信任。",
                "status": "supported",
            },
        ],
    }


async def review_over_http(
    response: dict[str, Any],
    *,
    reason: str = REASON,
    known_usage: bool = True,
    canonical: dict[str, Any] | None = None,
    legend: tuple[tuple[str, str], ...] | None = None,
) -> tuple[ModelResult[GroundingVerdict], list[dict[str, Any]]]:
    sent: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        # Authored canonical replies use the actual request's typed transport IDs.
        # Unknown/wrong IDs are retained so strict rejection tests remain meaningful.
        assert canonical is not None
        aliases = {
            identity: alias for alias, identity in encode_goodwill(canonical).alias_to_id.items()
        }
        payload = deepcopy(response)
        for field in ("evidence_ids", "covered_npc_ids"):
            payload[field] = [aliases.get(identity, identity) for identity in payload[field]]
        body: dict[str, Any] = {
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}]
        }
        if known_usage:
            body["usage"] = {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}
        return httpx.Response(200, json=body)

    provider = LLMProvider(
        ProviderConfig(
            "test-secret", "https://llm.invalid/v1", "test-model", max_context_bytes=100_000
        ),
        transport=httpx.MockTransport(respond),
    )
    canonical = canonical_input() if canonical is None else canonical
    draft = GroundingDraft(
        reason,
        ("event:fact-7",),
        tuple(canonical["scoring_npc_ids"]),
        (("n-batch7-1", "event:npc-0"), ("e-batch7-1", "event:fact-7"))
        if legend is None
        else legend,
    )
    try:
        result = await FactGroundingReviewer(provider).review(canonical, draft)
        assert provider.limits_snapshot().active_calls == 0
    finally:
        await provider.aclose()
    return result, sent


def restored_input(
    sent: list[dict[str, Any]],
    canonical: dict[str, Any] | None = None,
    legend: tuple[tuple[str, str], ...] | None = None,
) -> dict[str, Any]:
    canonical = canonical_input() if canonical is None else canonical
    draft = GroundingDraft(
        REASON,
        ("event:fact-7",),
        tuple(canonical["scoring_npc_ids"]),
        (("n-batch7-1", "event:npc-0"), ("e-batch7-1", "event:fact-7"))
        if legend is None
        else legend,
    )
    return encode_grounding(grounding_input(canonical, draft)).restore_state(
        json.loads(sent[0]["messages"][1]["content"])
    )


@pytest.mark.asyncio
async def test_complete_fact_and_supported_relationship_evaluation_keep_full_http_input() -> None:
    result, sent = await review_over_http(reply())
    assert result.ok and result.payload is not None
    assert result.payload.verdict == "grounded"
    assert len(sent) == result.usage.requests == 1
    assert result.accounting.reported_tokens == 15
    state = restored_input(sent)
    assert state["canonical_input"] == canonical_input()
    assert len(state["canonical_input"]["members"]) == 20
    assert state["draft"]["reason"] == REASON
    assert set(state["draft"]) == {"reason", "evidence_ids", "covered_npc_ids"}
    assert "value" not in state["draft"] and "m" not in state["canonical_input"]
    assert state["draft_reference_legend"] == {
        "n-batch7-1": "event:npc-0",
        "e-batch7-1": "event:fact-7",
    }
    instructions = json.loads(sent[0]["messages"][0]["content"])["instructions"]
    actual_schema = json.loads(instructions.rsplit("\nJSON_SCHEMA:\n", 1)[1])
    response_schema = sent[0]["response_format"]["json_schema"]["schema"]
    assert actual_schema == response_schema
    assert list(response_schema["properties"])[0] == "checks"
    assert list(response_schema["properties"])[-1] == "verdict"
    check_schema = response_schema["$defs"]["GroundingCheck"]
    assert list(check_schema["properties"]) == ["quote", "evidence_paths", "basis", "status"]
    assert "basis" in check_schema["required"]
    assert result.payload.checks[0].basis == reply()["checks"][0]["basis"]


@pytest.mark.asyncio
@pytest.mark.parametrize("empty_legend", [False, True])
async def test_member_navigation_uses_actual_aliases_and_preserves_reversed_twenty_members(
    empty_legend: bool,
) -> None:
    canonical = canonical_input()
    for index, member in enumerate(canonical["members"]):
        member["npc_id"] = f"event:person-{index + 1:02d}"
        member["memories"][0]["source_ids"] = [member["npc_id"]]
        member["memories"][0]["npc_ids"] = [member["npc_id"]]
        member["memories"][0]["text"] = f"来源 {member['npc_id']}；我不知道其他约定。"
    canonical["members"][10]["name"] = canonical["members"][11]["name"] = "同名邻居"
    canonical["evidence"][0]["npc_ids"] = ["event:person-01", "event:person-02"]
    canonical["members"].reverse()
    canonical["scoring_npc_ids"] = [member["npc_id"] for member in canonical["members"]]
    original = deepcopy(canonical)
    legend = (
        ()
        if empty_legend
        else (
            ("n-batch7-1", "event:person-07"),
            ("n-batch7-19", "event:person-02"),
            ("another-reference", "event:person-07"),
            ("n-batch7-3", "other-event:person-01"),
            ("e-batch7-1", "event:fact-7"),
            ("n-shadow", "event:person-07"),
            ("n-shadow", "event:person-20"),
        )
    )
    payload = reply()
    payload["covered_npc_ids"] = canonical["scoring_npc_ids"]
    result, sent = await review_over_http(payload, canonical=canonical, legend=legend)
    assert result.ok
    assert len(sent) == result.usage.requests == 1
    state = restored_input(sent, canonical, legend)
    rows = state.pop("member_reference_index")
    assert state == {
        "canonical_input": original,
        "draft": {
            "reason": REASON,
            "evidence_ids": ["event:fact-7"],
            "covered_npc_ids": original["scoring_npc_ids"],
        },
        "draft_reference_legend": dict(legend),
        "source_reference_index": {
            "event:fact-7": ["/evidence/0"],
            **{
                f"event:memory-{19 - index}": [f"/members/{index}/memories/0"]
                for index in range(20)
            },
        },
    }
    assert canonical == original
    assert len(rows) == 20
    assert [row["name"] for row in rows] == [member["name"] for member in original["members"]]
    assert [row["member_path"] for row in rows] == [f"/members/{index}" for index in range(20)]
    assert rows[8]["name"] == rows[9]["name"] == "同名邻居"
    references = [row["draft_references"] for row in rows]
    if empty_legend:
        assert references == [[] for _ in range(20)]
    else:
        assert references[0] == ["n-shadow"]
        assert references[13] == ["n-batch7-1", "another-reference"]
        assert references[18] == ["n-batch7-19"]
        assert all(not value for index, value in enumerate(references) if index not in {0, 13, 18})


@pytest.mark.asyncio
@pytest.mark.parametrize("reverse", [False, True])
async def test_source_navigation_covers_all_records_and_all_duplicate_id_locations(
    reverse: bool,
) -> None:
    canonical = canonical_input()
    unquoted = deepcopy(canonical["evidence"][0])
    unquoted.update(id="event:uncited-fact", text="周悦昨天整理了书架。")
    canonical["evidence"].extend([unquoted, deepcopy(canonical["evidence"][0])])
    canonical["evidence"][0]["source_ids"].append("source-only-record")
    canonical["members"][4]["memories"][0]["id"] = "event:fact-7"
    canonical["members"][8]["memories"][0]["id"] = "event:fact-7"
    unquoted_memory = deepcopy(canonical["members"][5]["memories"][0])
    unquoted_memory.update(id="event:uncited-memory", source_ids=["source-only-person"])
    canonical["members"][5]["memories"].append(unquoted_memory)
    if reverse:
        canonical["members"].reverse()
    canonical["scoring_npc_ids"] = [member["npc_id"] for member in canonical["members"]]
    original = deepcopy(canonical)
    payload = reply()
    payload["covered_npc_ids"] = canonical["scoring_npc_ids"]
    result, sent = await review_over_http(payload, canonical=canonical)
    assert result.ok and len(sent) == result.usage.requests == 1
    state = restored_input(sent, canonical)
    index = state["source_reference_index"]
    assert state["canonical_input"] == canonical == original
    assert state["draft"]["reason"] == REASON
    assert state["draft"]["evidence_ids"] == ["event:fact-7"]
    assert list(index)[:2] == ["event:fact-7", "event:uncited-fact"]
    duplicate_members = (11, 15) if reverse else (4, 8)
    assert index["event:fact-7"] == [
        "/evidence/0",
        "/evidence/2",
        *(f"/members/{member}/memories/0" for member in duplicate_members),
    ]
    memory_member = 14 if reverse else 5
    assert index["event:uncited-memory"] == [f"/members/{memory_member}/memories/1"]
    assert not {"authored:interaction", "source-only-record", "source-only-person"} & index.keys()
    records = [
        *original["evidence"],
        *(m for member in original["members"] for m in member["memories"]),
    ]
    assert set(index) == {record["id"] for record in records}
    assert sum(len(paths) for paths in index.values()) == len(records) == 24
    for record_id, paths in index.items():
        for path in paths:
            target: Any = original
            for part in path.split("/")[1:]:
                target = target[int(part)] if isinstance(target, list) else target[part]
            assert target["id"] == record_id


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "fault",
    [
        "missing_checks",
        "missing_basis",
        "blank_basis",
        "oversized_basis",
        "nontext_basis",
        "omitted_end",
        "rewritten_span",
        "reversed_spans",
        "duplicated_span",
        "nonexistent_path",
        "nonexistent_relation",
        "canonical_prefixed_path",
        "navigation_path",
        "source_navigation_path",
        "source_id_as_record",
        "wrong_evidence_id",
        "wrong_member_id",
        "foreign_path_root",
        "duplicated_check_paths",
        "grounded_with_unsupported",
        "grounded_with_uncertain",
        "unsupported_with_supported",
        "uncertain_with_unsupported",
        "unsupported_with_uncertain",
    ],
)
async def test_invalid_or_inconsistent_completed_review_is_not_adoptable(fault: str) -> None:
    payload = deepcopy(reply())
    checks = payload["checks"]
    if fault == "missing_checks":
        del payload["checks"]
    elif fault == "missing_basis":
        del checks[0]["basis"]
    elif fault == "blank_basis":
        checks[0]["basis"] = " \n\t"
    elif fault == "oversized_basis":
        checks[0]["basis"] = "依据" * 201
    elif fault == "nontext_basis":
        checks[0]["basis"] = ["材料未写明"]
    elif fault == "omitted_end":
        checks.pop()
    elif fault == "rewritten_span":
        checks[0]["quote"] = "陈立还书，双方彼此致谢。\n"
    elif fault == "reversed_spans":
        checks.reverse()
    elif fault == "duplicated_span":
        checks.append(deepcopy(checks[0]))
    elif fault == "nonexistent_path":
        checks[0]["evidence_paths"] = ["/members/0/memories/99/text"]
    elif fault == "nonexistent_relation":
        checks[0]["evidence_paths"] = ["/members/0/relations/event:npc-1"]
    elif fault == "canonical_prefixed_path":
        checks[0]["evidence_paths"] = ["/canonical_input/evidence/0"]
    elif fault == "navigation_path":
        checks[0]["evidence_paths"] = ["/member_reference_index/0"]
    elif fault == "source_navigation_path":
        checks[0]["evidence_paths"] = ["/source_reference_index/event:fact-7"]
    elif fault == "source_id_as_record":
        payload["evidence_ids"] = ["authored:interaction"]
    elif fault == "wrong_evidence_id":
        payload["evidence_ids"] = ["e-batch7-1"]
    elif fault == "wrong_member_id":
        payload["covered_npc_ids"][0] = "n-batch7-1"
    elif fault == "foreign_path_root":
        checks[0]["evidence_paths"] = ["/batch_id"]
    elif fault == "duplicated_check_paths":
        checks[0]["evidence_paths"] *= 2
    elif fault == "grounded_with_unsupported":
        checks[0]["status"] = "unsupported"
    elif fault == "grounded_with_uncertain":
        checks[1]["status"] = "uncertain"
    elif fault == "unsupported_with_supported":
        payload["verdict"] = "unsupported"
    elif fault == "uncertain_with_unsupported":
        payload["verdict"] = "uncertain"
        checks[0]["status"] = "unsupported"
    elif fault == "unsupported_with_uncertain":
        payload["verdict"] = "unsupported"
        checks[0]["status"] = "uncertain"
    result, sent = await review_over_http(payload)
    assert not result.ok and result.payload is None
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_RESPONSE
    assert len(sent) == result.usage.requests == 1
    assert not result.failure.retryable
    assert result.accounting.reported_tokens == 15


@pytest.mark.asyncio
@pytest.mark.parametrize("verdict", ["unsupported", "uncertain"])
async def test_valid_non_grounded_review_keeps_status_and_unknown_usage(verdict: str) -> None:
    payload = reply()
    reason = "陈立和林阿姨互相道谢。" if verdict == "unsupported" else "不清楚周悦是否参与。"
    payload["verdict"] = verdict
    payload["checks"] = [
        {
            "quote": reason,
            "evidence_paths": ["/evidence/0"],
            "basis": "来源仅记林向陈道谢；没有周参与的明确资料。",
            "status": verdict,
        }
    ]
    result, sent = await review_over_http(payload, reason=reason, known_usage=False)
    assert result.ok and result.payload is not None and result.payload.verdict == verdict
    assert result.payload.checks[0].quote == reason
    assert len(sent) == result.usage.requests == 1
    assert result.usage.total_tokens is None
    assert result.accounting.reported_tokens is None
    assert result.accounting.unknown_usage_requests == 1


@pytest.mark.asyncio
async def test_unsupported_span_is_not_hidden_by_other_supported_or_uncertain_spans() -> None:
    payload = reply()
    first = "陈立还书。"
    second = "双方彼此致谢。"
    third = "不清楚周悦是否参与。"
    payload["verdict"] = "unsupported"
    payload["checks"] = [
        {
            "quote": first,
            "evidence_paths": ["/evidence/0"],
            "basis": "来源明确陈立还书。",
            "status": "supported",
        },
        {
            "quote": second,
            "evidence_paths": ["/evidence/0"],
            "basis": "来源只有林向陈道谢，没有陈回谢。",
            "status": "unsupported",
        },
        {
            "quote": third,
            "basis": "固定不确定性回复；用于验证非grounded管线。",
            "status": "uncertain",
            "evidence_paths": ["/members/2/memories/0"],
        },
    ]
    result, sent = await review_over_http(payload, reason=first + second + third)
    assert result.ok and result.payload is not None
    assert result.payload.verdict == "unsupported"
    assert len(sent) == result.usage.requests == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("count", [128, 129])
async def test_check_count_boundary_keeps_all_text_or_fails_without_truncation(count: int) -> None:
    payload = reply()
    payload["checks"] = [
        {
            "quote": "陈",
            "evidence_paths": ["/evidence/0"],
            "basis": "固定回复，仅测试段数边界。",
            "status": "supported",
        }
        for _ in range(count)
    ]
    result, sent = await review_over_http(payload, reason="陈" * count)
    assert len(sent) == result.usage.requests == 1
    if count == 128:
        assert result.ok and result.payload is not None
        assert "".join(check.quote for check in result.payload.checks) == "陈" * count
    else:
        assert result.payload is None and result.failure is not None
        assert result.failure.code == FailureCode.INVALID_RESPONSE


@pytest.mark.asyncio
async def test_inconsistent_review_preserves_unknown_sent_usage_and_safe_failure() -> None:
    payload = reply()
    payload["checks"][0]["status"] = "unsupported"
    result, sent = await review_over_http(payload, known_usage=False)
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_RESPONSE
    assert len(sent) == result.usage.requests == 1
    assert result.accounting.reported_tokens is None
    assert result.accounting.unknown_usage_requests == 1
    assert "陈立" not in result.failure.message and REASON not in result.failure.message
