"""The grounding review's budgets: output scales with its work, input is bounded."""

import json
from collections.abc import Callable, Mapping
from copy import deepcopy
from typing import Any

import pytest
from choice.ai import AIConfig, LLMProvider, ProviderConfig, create_providers
from choice.ai.types import ModelResult, ModelUsage, State
from choice.grounding import (
    GROUNDING_INSTRUCTIONS,
    GROUNDING_ROLE,
    FactGroundingReviewer,
    GroundingDraft,
    GroundingVerdict,
    _pointer_exists,
    grounding_input,
)
from choice.judging import EvaluationBatch, Evidence, JudgeNPCView, RelationView, evaluation_input
from choice.storage import WorldStore


def batch(members: int, facts: int = 2, memories: int = 1) -> EvaluationBatch:
    ids = [f"npc{index}" for index in range(members)]
    evidence = [
        Evidence(f"fact{index}", "action", f"第{index}件事。", (ids[index % members],), index, True)
        for index in range(facts)
    ]
    evidence += [
        Evidence(f"context:{npc}", "private_context", "{}", (npc,), facts, False, (npc,))
        for npc in ids
    ]
    views = [
        JudgeNPCView(
            npc,
            f"人物{position}",
            ("过日子",),
            tuple(
                Evidence(
                    f"{npc}:memory{index}",
                    "memory",
                    f"来源 fact{index % facts}；记得第{index}件事。",
                    (npc,),
                    index,
                    False,
                    (f"fact{index % facts}",),
                )
                for index in range(memories)
            ),
            {other: RelationView(0.5, "熟人") for other in ids if other != npc},
            {"rest": 0.5},
        )
        for position, npc in enumerate(ids)
    ]
    return EvaluationBatch("batch", "event", 1, 3, tuple(ids), tuple(evidence), tuple(views))


def review_state(members: int, clauses: int, **sizes: int) -> dict[str, Any]:
    evaluation = batch(members, **sizes)
    reason = "，".join(f"人物{index % members}做了第{index}件事" for index in range(clauses)) + "。"
    draft = GroundingDraft(reason, ("fact0",), tuple(evaluation.scoring_npc_ids))
    return grounding_input(evaluation_input(evaluation), draft)


def provider(**limits: int) -> LLMProvider:
    return LLMProvider(
        ProviderConfig("budget-secret", "https://llm.invalid/v1", "test-model", **limits)
    )


def output_limit(role: str, state: dict[str, Any], **limits: int) -> int:
    prepared = provider(**limits).prepare_completion(
        role, state, GROUNDING_INSTRUCTIONS, GroundingVerdict.model_json_schema()
    )
    assert prepared.body["max_tokens"] == prepared.output_limit
    return prepared.output_limit


@pytest.mark.parametrize(("default", "maximum"), [(1024, 8192), (4096, 8192)])
def test_small_review_keeps_the_flat_default_output_request(default: int, maximum: int) -> None:
    state = review_state(members=3, clauses=1)
    limits = {"default_output_tokens": default, "max_output_tokens": maximum}
    assert output_limit(GROUNDING_ROLE, state, **limits) == default


def test_large_review_requests_more_output_within_the_hard_cap() -> None:
    limits = {"default_output_tokens": 1024, "max_output_tokens": 100_000}
    small = output_limit(GROUNDING_ROLE, review_state(members=3, clauses=1), **limits)
    medium = output_limit(GROUNDING_ROLE, review_state(members=20, clauses=12), **limits)
    large = output_limit(GROUNDING_ROLE, review_state(members=20, clauses=40), **limits)
    assert small == 1024 < medium < large
    # The hard configured cap still wins.
    capped = {"default_output_tokens": 1024, "max_output_tokens": 3000}
    assert output_limit(GROUNDING_ROLE, review_state(members=20, clauses=40), **capped) == 3000


@pytest.mark.parametrize(
    ("role", "expected"),
    [
        ("goodwill_grounding:bound_source", 1024),
        ("goodwill_grounding:source_witness", 1024),
        ("goodwill_grounding:polarity_batch_probe", 8192),
        ("npc_dialogue", 1024),
    ],
)
def test_other_roles_keep_their_output_budget_for_the_same_large_request(
    role: str, expected: int
) -> None:
    state = review_state(members=20, clauses=40)
    limits = {"default_output_tokens": 1024, "max_output_tokens": 8192}
    assert output_limit(role, state, **limits) == expected


# Bounded review input. Facts happen at 0, 10, ... 50; every member's private
# context is current (60); memory j of each member is at 10j + 5 and derives
# from fact j. That is 6 facts + 3 contexts + 12 memories = 21 sources.
def history() -> dict[str, Any]:
    ids = ["npc0", "npc1", "npc2"]
    evidence = [
        Evidence(f"fact{index}", "action", f"第{index}件事。", ("npc0",), 10 * index, True)
        for index in range(6)
    ]
    evidence += [
        Evidence(f"context:{npc}", "private_context", "{}", (npc,), 60, False, (npc,))
        for npc in ids
    ]
    views = [
        JudgeNPCView(
            npc,
            f"人物{position}",
            ("过日子",),
            tuple(
                Evidence(
                    f"{npc}:memory{index}",
                    "memory",
                    f"来源 fact{index}；记得第{index}件事。",
                    (npc,),
                    10 * index + 5,
                    False,
                    (f"fact{index}",),
                )
                for index in range(4)
            ),
            {other: RelationView(0.5, "熟人") for other in ids if other != npc},
            {"rest": 0.5},
        )
        for position, npc in enumerate(ids)
    ]
    return evaluation_input(
        EvaluationBatch("batch", "event", 1, 3, tuple(ids), tuple(evidence), tuple(views))
    )


DRAFT = GroundingDraft(
    "人物1记得第0件事。", ("npc1:memory0",), ("npc0", "npc1", "npc2"), (("person1", "npc1"),)
)


def kept_ids(state: Mapping[str, Any]) -> tuple[list[str], list[list[str]]]:
    canonical = state["canonical_input"]
    return (
        [record["id"] for record in canonical["evidence"]],
        [[record["id"] for record in member["memories"]] for member in canonical["members"]],
    )


def test_review_input_under_the_limit_is_identical() -> None:
    canonical = history()
    assert grounding_input(canonical, DRAFT, max_sources=21) == grounding_input(canonical, DRAFT)
    assert "source_bound" not in grounding_input(canonical, DRAFT, max_sources=21)


def test_bound_keeps_cited_sources_their_provenance_and_contexts_then_the_most_recent() -> None:
    canonical = history()
    state = grounding_input(canonical, DRAFT, max_sources=10)

    # Cited npc1:memory0 and its source fact0 survive although they are oldest;
    # contexts are kept; fact5, fact4 and the three memory3 records fill the rest.
    evidence, memories = kept_ids(state)
    assert evidence == ["fact0", "fact4", "fact5", "context:npc0", "context:npc1", "context:npc2"]
    assert memories == [["npc0:memory3"], ["npc1:memory0", "npc1:memory3"], ["npc2:memory3"]]
    assert state["source_bound"] == {"kept_sources": 10, "omitted_sources": 11}
    # Members, the draft and its reference navigation are never trimmed.
    unbounded = grounding_input(canonical, DRAFT)
    for field in ("draft", "draft_reference_legend", "member_reference_index"):
        assert state[field] == unbounded[field]
    assert [
        {key: value for key, value in member.items() if key != "memories"}
        for member in state["canonical_input"]["members"]
    ] == [
        {key: value for key, value in member.items() if key != "memories"}
        for member in canonical["members"]
    ]
    # The source index is rebuilt against the bounded document.
    index = state["source_reference_index"]
    assert set(index) == {*evidence, *(item for member in memories for item in member)}
    for identity, paths in index.items():
        for path in paths:
            parts = path.split("/")[1:]
            record: Any = state["canonical_input"]
            for part in parts:
                record = record[int(part)] if isinstance(record, list) else record[part]
            assert record["id"] == identity
    # The caller's canonical input is not modified.
    assert canonical == history()


def test_bound_keeps_every_required_source_even_above_the_limit() -> None:
    state = grounding_input(history(), DRAFT, max_sources=3)
    evidence, memories = kept_ids(state)
    assert evidence == ["fact0", "context:npc0", "context:npc1", "context:npc2"]
    assert memories == [[], ["npc1:memory0"], []]
    assert state["source_bound"] == {"kept_sources": 5, "omitted_sources": 16}


class ReviewFixture:
    def __init__(self, respond: Callable[[Mapping[str, Any]], dict[str, Any]]) -> None:
        self.respond = respond
        self.states: list[dict[str, Any]] = []

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        assert role == GROUNDING_ROLE and isinstance(state, Mapping)
        self.states.append(deepcopy(dict(state)))
        return ModelResult(self.respond(state), "fixture", "review-v1", ModelUsage(requests=1))

    async def aclose(self) -> None:
        pass


def verdict(evidence_paths: list[str], evidence_ids: list[str]) -> dict[str, Any]:
    return {
        "checks": [
            {
                "quote": DRAFT.reason,
                "evidence_paths": evidence_paths,
                "basis": "记忆记载人物1记得第0件事。",
                "status": "supported",
            }
        ],
        "reason": "引用的记忆支持该断言。",
        "evidence_ids": evidence_ids,
        "covered_npc_ids": ["npc0", "npc1", "npc2"],
        "evidence_paths": [],
        "verdict": "grounded",
    }


@pytest.mark.asyncio
async def test_reviewer_validates_paths_against_the_bounded_input_and_counts_omissions() -> None:
    # /members/1/memories/0 is npc1:memory0 in both; /evidence/1 is fact4 only
    # in the bounded input.
    provider = ReviewFixture(
        lambda state: verdict(["/members/1/memories/0", "/evidence/1"], ["npc1:memory0", "fact4"])
    )
    result = await FactGroundingReviewer(provider, max_sources=10).review(history(), DRAFT)
    assert result.ok and result.payload is not None
    assert result.accounting.omitted_sources == 11
    assert provider.states[0] == grounding_input(history(), DRAFT, max_sources=10)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("paths", "ids"),
    [
        (["/evidence/7"], ["npc1:memory0"]),  # exists only in the complete input
        (["/members/1/memories/0"], ["fact2"]),  # an omitted record
    ],
)
async def test_reviewer_rejects_references_outside_the_bounded_input(
    paths: list[str], ids: list[str]
) -> None:
    assert all(_pointer_exists(history(), path) for path in paths)
    provider = ReviewFixture(lambda state: verdict(paths, ids))
    result = await FactGroundingReviewer(provider, max_sources=10).review(history(), DRAFT)
    assert result.failure is not None and result.failure.code.value == "invalid_response"
    assert result.accounting.omitted_sources == 11


@pytest.mark.asyncio
async def test_reviewer_under_the_limit_sends_the_complete_input_and_omits_nothing() -> None:
    provider = ReviewFixture(lambda state: verdict(["/evidence/7"], ["npc1:memory0"]))
    result = await FactGroundingReviewer(provider).review(history(), DRAFT)
    assert result.ok and result.accounting.omitted_sources == 0
    assert provider.states[0] == grounding_input(history(), DRAFT)


def test_bounded_review_input_still_uses_the_lossless_wire() -> None:
    state = grounding_input(history(), DRAFT, max_sources=10)
    prepared = provider().prepare_completion(
        GROUNDING_ROLE, state, GROUNDING_INSTRUCTIONS, GroundingVerdict.model_json_schema()
    )
    wire = json.loads(prepared.body["messages"][1]["content"])
    assert wire["source_bound"] == {"kept_sources": 10, "omitted_sources": 11}
    assert len(wire["canonical_input"]["evidence"]) == 6
    eligible = prepared.transport_schema["properties"]["evidence_ids"]["items"]["enum"]
    assert len(eligible) == 10


def test_grounding_source_bound_is_an_llm_setting_with_a_default() -> None:
    assert AIConfig.from_env({}).llm.grounding_max_sources == 256
    configured = AIConfig.from_env({"CHOICE_LLM_GROUNDING_MAX_SOURCES": "40"})
    assert configured.llm.grounding_max_sources == 40
    assert create_providers(configured).grounding_max_sources == 40
    for raw in ("0", "-3", "1000001", "private-many-sources"):
        with pytest.raises(ValueError) as error:
            AIConfig.from_env({"CHOICE_LLM_GROUNDING_MAX_SOURCES": raw})
    assert "private-many-sources" not in str(error.value)


def test_usage_ledger_records_omitted_sources_from_the_recorded_review_input(tmp_path) -> None:
    bounded = grounding_input(history(), DRAFT, max_sources=10)
    store = WorldStore(tmp_path / "world.db")
    try:
        for call_id, state in (
            ("bounded", bounded),
            ("complete", grounding_input(history(), DRAFT)),
        ):
            store.record_usage(
                call_id,
                "event",
                GROUNDING_ROLE,
                ModelResult({}, "llm", "review-v1", ModelUsage(requests=1)),
                judge_audit={"input": state, "output": {}, "score_role": GROUNDING_ROLE},
            )
        calls = {call["call_id"]: call for call in store.usage()}
    finally:
        store.close()
    assert calls["bounded"]["omitted_sources"] == 11
    assert "omitted_sources" not in calls["complete"]


def test_bound_keeps_sources_the_reason_names_by_alias_or_id() -> None:
    # The judge's reason keeps wire aliases (restore_response only rewrites the ID
    # fields), so a source named only in the text must survive the bound too.
    draft = GroundingDraft(
        "人物1记得第0件事，见 X.e1；npc2:memory1 也相关，e10 不是别名。",
        ("npc1:memory0",),
        ("npc0", "npc1", "npc2"),
        (("X.e1", "fact1"), ("e10", "fact5"), ("person1", "npc1")),
    )
    state = grounding_input(history(), draft, max_sources=3)
    evidence, memories = kept_ids(state)
    # fact1 (alias X.e1) and npc2:memory1 (raw ID) join the required set;
    # fact5 is named by alias e10 and is kept as well; X.e10 is not in the text.
    assert "fact1" in evidence and "fact5" in evidence
    assert memories[2] == ["npc2:memory1"]
    assert state["source_bound"]["kept_sources"] == len(evidence) + sum(map(len, memories))
