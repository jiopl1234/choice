"""The grounding review's output budget scales with its work; other roles keep theirs."""

from typing import Any

import pytest
from choice.ai import LLMProvider, ProviderConfig
from choice.grounding import (
    GROUNDING_INSTRUCTIONS,
    GROUNDING_ROLE,
    GroundingDraft,
    GroundingVerdict,
    grounding_input,
)
from choice.judging import EvaluationBatch, Evidence, JudgeNPCView, RelationView, evaluation_input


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
