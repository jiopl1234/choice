"""Coalesced, immutable judge batches with one order-independent settlement."""

import hashlib
import json
from collections import Counter
from dataclasses import dataclass, field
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
from choice.scheduling import ScheduledJob, current_job
from choice.world import replace_event

if TYPE_CHECKING:
    from choice.session import GameSession


@dataclass(frozen=True)
class BatchResult:
    judgment: ModelResult[GoodwillJudgment]
    detections: tuple[ModelResult[DetectionVerdict], ...]


@dataclass
class BatchCollection:
    batch: EvaluationBatch
    candidates: tuple[tuple[DetectionCandidate, NPCDetectionView], ...]
    judgment: ModelResult[GoodwillJudgment] | None = None
    detections: dict[int, ModelResult[DetectionVerdict]] = field(default_factory=dict)
    jobs: dict[str, ScheduledJob] = field(default_factory=dict)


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
        self.tasks = RuntimeTasks(authority.scheduler)
        self.pending: dict[str, EvaluationBatch] = {}
        self.collections: dict[str, BatchCollection] = {}
        self.next_attempt: dict[str, int] = {}
        self.draining: dict[str, Counter[tuple[str, str]]] = {}

    def holds(self, event_id: str) -> bool:
        return event_id in self.pending

    def invalidate(self, event_id: str) -> None:
        for job in self.tasks.pending.values():
            if job.event_id == event_id and job is not current_job.get():
                self.authority.scheduler.cancel(job)
        collection = self.collections.pop(event_id, None)
        if collection is not None:
            self.report_collection(collection, False)
        self.pending.pop(event_id, None)
        self.next_attempt.pop(event_id, None)
        self.draining.pop(event_id, None)

    def evaluation_due(self, event: EventState) -> bool:
        session = self.authority
        return (
            not session.paused
            and not session.state.closed
            and session.providers.mode != "unconfigured"
            and event.simulation_mode != "stopped"
            and session.model_policy_ready(event)
            and not self.holds(event.event_id)
            and self.next_attempt.get(event.event_id, 0) <= event.simulation_time_ms
            and (event.evaluated_fact_version < event.fact_version or event.m.pending)
            and set(event.scoring_npc_ids)
            <= session.npc_runtime.initial_round.get(event.event_id, set())
        )

    def drain_round(self, event: EventState) -> Counter[tuple[str, str]] | None:
        if not self.evaluation_due(event):
            self.draining.pop(event.event_id, None)
            return None
        if event.event_id not in self.draining:
            pending = self.authority.npc_runtime.tasks.pending
            self.draining[event.event_id] = Counter(
                (npc.id, job.role)
                for npc in event.npcs
                if (job := pending.get(f"{event.event_id}:npc:{npc.id}")) is not None
                and job.role != "npc_decision"
            )
        return self.draining[event.event_id]

    def npc_admission_allowed(self, event: EventState, npc_id: str, role: str) -> bool:
        admitted = self.drain_round(event)
        if admitted is None:
            return True
        # Preserve a bounded causal turn: one reflection and utterance, plus
        # two social decisions per member. The second decision keeps an initial
        # wait from denying a later end/move while a partner is still speaking.
        # New facts do not restart this window or replenish its admission budget.
        if role == "npc_decision" and not any(item.open for item in event.conversations):
            return False
        limit = 2 if role == "npc_decision" else 1
        return admitted[npc_id, role] < limit

    def note_npc_admission(self, event: EventState, npc_id: str, role: str) -> None:
        admitted = self.drain_round(event)
        if admitted is not None:
            admitted[npc_id, role] += 1

    def dispatch(self) -> None:
        session = self.authority
        if session.paused or session.state.closed or session.providers.mode == "unconfigured":
            return
        for collection in list(self.collections.values()):
            self.queue_collection(collection)
        for event in list(session.events.values()):
            if not self.evaluation_due(event):
                self.draining.pop(event.event_id, None)
                continue
            if any(
                key.startswith(event.event_id + ":") for key in session.npc_runtime.tasks.pending
            ):
                continue
            self.draining.pop(event.event_id, None)
            batch = evaluation_batch(event)
            collection = BatchCollection(batch, self.detection_inputs(batch, event))
            self.pending[event.event_id] = batch
            self.collections[event.event_id] = collection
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
            self.queue_collection(collection)

    def detection_inputs(
        self, batch: EvaluationBatch, event: EventState
    ) -> tuple[tuple[DetectionCandidate, NPCDetectionView], ...]:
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
        return tuple(candidates)

    def queue_collection(self, collection: BatchCollection) -> None:
        batch = collection.batch
        if "grade" not in collection.jobs:
            key = f"{batch.event_id}:judgment:{batch.batch_id}"
            if self.tasks.submit(
                key,
                partial(self.judge.evaluate, batch),
                partial(self.complete_grade, collection),
                role="goodwill_judge",
                valid=partial(self.collection_current, collection),
            ):
                collection.jobs["grade"] = self.tasks.pending[key]
        for index, (candidate, view) in enumerate(collection.candidates):
            identity = f"detection:{index}"
            if identity in collection.jobs:
                continue
            key = f"{batch.event_id}:{identity}:{batch.batch_id}"
            if self.tasks.submit(
                key,
                partial(self.judge.verify_detection, candidate, view),
                partial(self.complete_detection, collection, index),
                role="detection_verifier",
                valid=partial(self.collection_current, collection),
            ):
                collection.jobs[identity] = self.tasks.pending[key]

    def collection_current(self, collection: BatchCollection) -> bool:
        session = self.authority
        event = session.events.get(collection.batch.event_id)
        return (
            not session.paused
            and not session.state.closed
            and event is not None
            and event.simulation_mode != "stopped"
            and event.epoch == collection.batch.epoch
            and event.fact_version == collection.batch.fact_version
            and self.collections.get(collection.batch.event_id) is collection
        )

    async def complete_grade(
        self, collection: BatchCollection, result: ModelResult[GoodwillJudgment]
    ) -> bool | None:
        async with self.authority.lock:
            if not self.authority.record_model_result(
                collection.batch.event_id, "goodwill_judge", result, collection.batch.epoch
            ):
                return False
            if self.collections.get(collection.batch.event_id) is not collection:
                return False
            collection.judgment = result
            return self.finish_collection(collection)

    async def complete_detection(
        self, collection: BatchCollection, index: int, result: ModelResult[DetectionVerdict]
    ) -> bool | None:
        async with self.authority.lock:
            if not self.authority.record_model_result(
                collection.batch.event_id, "detection_verifier", result, collection.batch.epoch
            ):
                return False
            if self.collections.get(collection.batch.event_id) is not collection:
                return False
            collection.detections[index] = result
            return self.finish_collection(collection)

    def report_collection(self, collection: BatchCollection, adopted: bool) -> None:
        for identity, job in collection.jobs.items():
            result = (
                collection.judgment
                if identity == "grade"
                else collection.detections.get(int(identity.split(":")[1]))
            )
            job.adopted = adopted and result is not None and result.ok
            job.status = "adopted" if job.adopted else "discarded"
            self.authority.scheduler.report(job)

    def finish_collection(self, collection: BatchCollection) -> bool | None:
        if collection.judgment is None or len(collection.detections) != len(collection.candidates):
            return None
        self.collections.pop(collection.batch.event_id, None)
        result = BatchResult(
            collection.judgment,
            tuple(collection.detections[index] for index in range(len(collection.candidates))),
        )
        adopted = self.settle(collection.batch, result)
        self.report_collection(collection, adopted)
        job = current_job.get()
        return job.adopted if job is not None else adopted

    def settle(self, batch: EvaluationBatch, result: BatchResult) -> bool:
        session = self.authority
        if self.pending.get(batch.event_id) != batch:
            return False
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
            return False
        grade = result.judgment.payload if result.judgment.ok else None
        verdicts = [verdict.payload for verdict in result.detections if verdict.ok]
        complete_detection = len(verdicts) == len(result.detections)
        confirmed = next((verdict for verdict in verdicts if verdict and verdict.verified), None)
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
            "evaluated_fact_version": batch.fact_version if valid else event.evaluated_fact_version,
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
        return valid or confirmed is not None

    async def aclose(self) -> None:
        await self.tasks.aclose()
