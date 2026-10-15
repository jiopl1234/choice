"""Typed judge boundaries preserve paid work even when a proposal is rejected."""

from collections.abc import Mapping
from typing import Any

import pytest
from choice.ai.types import (
    FailureCode,
    ModelAccounting,
    ModelFailure,
    ModelResult,
    ModelUsage,
    State,
)
from choice.judging import (
    DetectionCandidate,
    EvaluationBatch,
    Evidence,
    Judge,
    JudgeNPCView,
    NPCDetectionView,
)

from tests.support.grounding_fixture import grounded_payload


class RecordedReply:
    def __init__(self, outcome: str) -> None:
        self.outcome = outcome
        self.roles: list[str] = []

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        self.roles.append(role)
        if role == "goodwill_grounding":
            return ModelResult(
                grounded_payload(state),
                "fixture",
                "paid-review",
                ModelUsage(input_tokens=6, output_tokens=4, total_tokens=10, requests=1),
                accounting=ModelAccounting(400, 10, 0),
            )
        output: dict[str, Any] = {
            "reason": "基于人物已有的实际经历进行独立判断。",
            "evidence_ids": ["foreign:invented" if self.outcome == "invalid" else "e:fact"],
        }
        if role == "goodwill_judge":
            output.update(value=50.0, covered_npc_ids=["e:npc"])
        else:
            output["verified"] = True
        return ModelResult(
            output if self.outcome != "failed" else None,
            "fixture",
            "paid-reply",
            ModelUsage(requests=1 if role == "goodwill_judge" else 2),
            ModelFailure(FailureCode.TIMEOUT, "Recorded failure")
            if self.outcome == "failed"
            else None,
            ModelAccounting(900, None if role == "goodwill_judge" else 10, 1),
        )

    async def aclose(self) -> None:
        pass


@pytest.mark.asyncio
@pytest.mark.parametrize("outcome", ["accepted", "invalid", "failed"])
@pytest.mark.parametrize("role", ["goodwill_judge", "detection_verifier"])
async def test_judge_keeps_known_subtotal_and_unknown_attempt_after_validation(
    role: str, outcome: str
) -> None:
    provider = RecordedReply(outcome)
    judge = Judge(provider)
    evidence = Evidence(
        "e:fact", "experience", "人物亲耳听到一段有来源的说明。", ("e:npc",), 0, True
    )
    if role == "goodwill_judge":
        batch = EvaluationBatch(
            "batch",
            "e",
            1,
            1,
            ("e:npc",),
            (evidence,),
            (JudgeNPCView("e:npc", "邻居", ("理解真实情况",), (), {}, {}),),
        )
        result = await judge.evaluate(batch)
    else:
        candidate = DetectionCandidate(
            "claim", "e:npc", "我认为有人暗中操控关系。", ("e:fact",), True
        )
        view = NPCDetectionView("batch", "e", 1, 1, "e:npc", (evidence,))
        verdict = await judge.verify_detection(candidate, view)
        assert verdict.ok == (outcome == "accepted")
        assert verdict.accounting == ModelAccounting(900, 10, 1)
        assert verdict.usage.total_tokens is None and verdict.usage.requests == 2
        return
    assert result.ok == (outcome == "accepted")
    if outcome == "accepted":
        assert provider.roles == ["goodwill_judge", "goodwill_grounding"]
        assert result.accounting == ModelAccounting(1300, 10, 1)
        assert result.usage.total_tokens is None and result.usage.requests == 2
    else:
        assert provider.roles == ["goodwill_judge"]
        assert result.accounting == ModelAccounting(900, None, 1)
        assert result.usage.total_tokens is None and result.usage.requests == 1
