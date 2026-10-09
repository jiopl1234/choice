"""Coalesced, immutable judge batches with one order-independent settlement."""

import asyncio
import hashlib
import json
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING
from uuid import uuid4

from choice.ai import ModelResult
from choice.cognition import facts_for_npc
from choice.judging import (
    DetectionCandidate,
    DetectionVerdict,
    EvaluationBatch,
    Evidence,
    GoodwillJudgment,
    Judge,
    JudgeNPCView,
    NPCDetectionView,
    RelationView,
)
from choice.models import EventState, Goodwill, OutcomeRecord
from choice.runtime_tasks import RuntimeTasks
from choice.world import replace_event

if TYPE_CHECKING:
    from choice.session import GameSession


@dataclass(frozen=True)
class BatchResult:
    judgment: ModelResult[GoodwillJudgment]
    detections: tuple[ModelResult[DetectionVerdict], ...]


def evaluation_batch(event: EventState) -> EvaluationBatch:
    evidence = [
        Evidence(
            fact.id,
            fact.kind,
            fact.text,
            tuple(fact.npc_ids),
            fact.simulation_time_ms,
            fact.public,
            tuple(dict.fromkeys([fact.source, *fact.evidence_ids])),
        )
        for fact in event.facts
    ]
    members = []
    for npc in event.npcs:
        # The independent scorer sees the actual private context of every fixed
        # member, including fear and exclusion; NPCs never receive this batch.
        identity = hashlib.sha256(npc.id.encode()).hexdigest()[:16]
        evidence.append(
            Evidence(
                f"{event.event_id}:psychology:{identity}",
                "private_context",
                json.dumps(
                    {
                        "traits": npc.traits,
                        "goals": npc.goals,
                        "needs": npc.needs,
                        "observable": npc.observable.model_dump(),
                    },
                    ensure_ascii=False,
                ),
                (npc.id,),
                event.simulation_time_ms,
                False,
                (npc.id,),
            )
        )
        memories = tuple(
            Evidence(
                memory.id,
                memory.kind,
                f"来源 {memory.source}；{memory.text}",
                (npc.id,),
                memory.simulation_time_ms,
                False,
                tuple(dict.fromkeys([memory.source, *memory.evidence_ids])),
            )
            for memory in npc.memories
        )
        members.append(
            JudgeNPCView(
                npc.id,
                npc.name,
                tuple(npc.goals),
                memories,
                {
                    identity: RelationView(relation.trust, relation.description)
                    for identity, relation in npc.relations.items()
                },
                dict(npc.needs),
            )
        )
    return EvaluationBatch(
        f"{event.event_id}:{uuid4().hex}",
        event.event_id,
        event.epoch,
        event.fact_version,
        tuple(event.scoring_npc_ids),
        tuple(evidence),
        tuple(members),
    )


class SettlementRuntime:
    def __init__(self, authority: "GameSession") -> None:
        self.authority = authority
        self.judge = Judge(authority.providers.llm)
        self.tasks = RuntimeTasks()
        self.pending: dict[str, EvaluationBatch] = {}
        self.next_attempt: dict[str, int] = {}

    def holds(self, event_id: str) -> bool:
        return event_id in self.pending

    def invalidate(self, event_id: str) -> None:
        self.tasks.invalidate(event_id)
        self.pending.pop(event_id, None)
        self.next_attempt.pop(event_id, None)

    def dispatch(self) -> None:
        session = self.authority
        if session.paused or session.state.closed or session.providers.mode == "unconfigured":
            return
        for event in list(session.events.values()):
            if event.simulation_mode == "stopped" or self.holds(event.event_id):
                continue
            if self.next_attempt.get(event.event_id, 0) > event.simulation_time_ms:
                continue
            if event.evaluated_fact_version >= event.fact_version and not event.m.pending:
                continue
            ready = session.npc_runtime.initial_round.get(event.event_id, set())
            if not set(event.scoring_npc_ids) <= ready:
                continue
            if any(
                key.startswith(event.event_id + ":") for key in session.npc_runtime.tasks.pending
            ):
                continue
            batch = evaluation_batch(event)
            if self.tasks.submit(
                f"{event.event_id}:judgment",
                partial(self.evaluate, batch, event),
                partial(self.complete, batch),
            ):
                self.pending[event.event_id] = batch
                self.next_attempt[event.event_id] = event.simulation_time_ms + 5000
                candidate = replace_event(
                    event,
                    m=Goodwill.model_validate(
                        {
                            **event.m.model_dump(),
                            "pending": True,
                            "reason": "正在根据真实事实评估关系。",
                        }
                    ),
                )
                session.commit([candidate], "evaluation_requested")

    async def evaluate(self, batch: EvaluationBatch, event: EventState) -> BatchResult:
        candidates = []
        for claim in event.detection_claims:
            npc = next(npc for npc in event.npcs if npc.id == claim.npc_id)
            evidence = tuple(
                Evidence(
                    fact.id,
                    fact.kind,
                    fact.text,
                    tuple(fact.npc_ids),
                    fact.simulation_time_ms,
                    fact.public,
                    tuple(dict.fromkeys([fact.source, *fact.evidence_ids])),
                )
                for fact in facts_for_npc(event, npc)
            )
            evidence += tuple(
                Evidence(
                    memory.id,
                    memory.kind,
                    memory.text,
                    (npc.id,),
                    memory.simulation_time_ms,
                    False,
                    tuple(dict.fromkeys([memory.source, *memory.evidence_ids])),
                )
                for memory in npc.memories
            )
            candidates.append(
                (
                    DetectionCandidate(
                        claim.id,
                        claim.npc_id,
                        claim.claim,
                        tuple(claim.evidence_ids),
                        claim.explicit,
                    ),
                    NPCDetectionView(
                        batch.batch_id,
                        batch.event_id,
                        batch.epoch,
                        batch.fact_version,
                        npc.id,
                        evidence,
                    ),
                )
            )
        grade, verdicts = await asyncio.gather(
            self.judge.evaluate(batch),
            asyncio.gather(
                *(self.judge.verify_detection(candidate, view) for candidate, view in candidates)
            ),
        )
        return BatchResult(grade, tuple(verdicts))

    async def complete(self, batch: EvaluationBatch, result: BatchResult) -> None:
        session = self.authority
        async with session.lock:
            session.store.record_usage(
                uuid4().hex, batch.event_id, "goodwill_judge", result.judgment
            )
            for verdict in result.detections:
                session.store.record_usage(
                    uuid4().hex, batch.event_id, "detection_verifier", verdict
                )
            if self.pending.get(batch.event_id) != batch:
                return
            self.pending.pop(batch.event_id)
            event = session.events.get(batch.event_id)
            if (
                event is None
                or session.state.closed
                or session.paused
                or event.simulation_mode == "stopped"
                or event.epoch != batch.epoch
                or event.fact_version != batch.fact_version
            ):
                self.next_attempt[batch.event_id] = 0
                return
            grade = result.judgment.payload if result.judgment.ok else None
            verdicts = [verdict.payload for verdict in result.detections if verdict.ok]
            complete_detection = len(verdicts) == len(result.detections)
            confirmed = next(
                (verdict for verdict in verdicts if verdict and verdict.verified), None
            )
            valid = grade is not None and complete_detection
            self.next_attempt[batch.event_id] = 0 if valid else event.simulation_time_ms + 5000
            m = Goodwill.model_validate(
                {
                    **event.m.model_dump(),
                    "value": grade.value if valid and grade else event.m.value,
                    "pending": not valid,
                    "reason": "已根据固定人物名单的真实处境完成关系评估。"
                    if valid
                    else "关系评估暂不可用；保留最近有效值，等待评估。",
                }
            )
            changes: dict[str, object] = {
                "m": m,
                "judgment_reason": grade.reason if valid and grade else event.judgment_reason,
                "evaluated_fact_version": batch.fact_version
                if valid
                else event.evaluated_fact_version,
            }
            if event.outcome != "success":
                if confirmed is not None:
                    changes["m"] = Goodwill.model_validate(
                        {
                            **m.model_dump(),
                            "value": 0.0,
                            "pending": False,
                            "reason": "已有明确且有效的识破证据，事件已归档。",
                        }
                    )
                    changes["judgment_reason"] = confirmed.reason
                    record = OutcomeRecord(
                        cause="manipulation_detected",
                        reason=confirmed.reason,
                        simulation_time_ms=event.simulation_time_ms,
                        batch_id=batch.batch_id,
                        evidence_ids=list(confirmed.evidence_ids),
                    )
                    changes.update(
                        outcome="failure",
                        simulation_mode="stopped",
                        epoch=event.epoch + 1,
                        archive=record,
                    )
                elif valid and grade is not None and grade.value <= m.loss_threshold:
                    record = OutcomeRecord(
                        cause="ordinary_failure",
                        reason=grade.reason,
                        simulation_time_ms=event.simulation_time_ms,
                        batch_id=batch.batch_id,
                        evidence_ids=list(grade.evidence_ids),
                    )
                    changes.update(
                        outcome="failure",
                        simulation_mode="stopped",
                        epoch=event.epoch + 1,
                        archive=record,
                    )
                elif valid and grade is not None and grade.value >= m.win_threshold:
                    record = OutcomeRecord(
                        cause="success",
                        reason=grade.reason,
                        simulation_time_ms=event.simulation_time_ms,
                        batch_id=batch.batch_id,
                        evidence_ids=list(grade.evidence_ids),
                    )
                    changes.update(outcome="success", success_record=record)
            checked_ids = {verdict.candidate_id for verdict in verdicts if verdict is not None}
            changes["detection_claims"] = [
                claim for claim in event.detection_claims if claim.id not in checked_ids
            ]
            session.commit([replace_event(event, **changes)], "evaluation_settled")
            if not valid:
                session.set_ai_message("裁判等待有效评估；世界保留已提交的真实事实。")

    async def aclose(self) -> None:
        await self.tasks.aclose()
