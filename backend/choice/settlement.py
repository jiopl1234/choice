"""Coalesced, immutable judge batches with one order-independent settlement."""

import asyncio
import hashlib
import json
from collections import Counter
from collections.abc import Mapping
from dataclasses import asdict, dataclass, field, replace
from functools import partial
from math import ceil, isfinite
from time import perf_counter, time_ns
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from jsonschema import ValidationError

from choice.ai import ModelResult
from choice.ai._send_guard import guarded_stage
from choice.ai._validation import validate_output
from choice.ai.types import CompletionProvider, FailureCode, ModelCallCancelled, ModelFailure, State
from choice.cognition import facts_for_npc
from choice.judging import (
    DetectionCandidate,
    DetectionVerdict,
    EvaluationBatch,
    Evidence,
    GoodwillJudgment,
    JudgeNPCView,
    NPCDetectionView,
    RelationView,
    create_judge,
    score_role,
)
from choice.models import EvaluationGate, EventState, Goodwill, OutcomeRecord
from choice.runtime_tasks import RuntimeTasks
from choice.scheduling import ScheduledJob, current_job
from choice.score_explanation import FrozenScoreInput
from choice.world import replace_event

if TYPE_CHECKING:
    from choice.session import GameSession


@dataclass(frozen=True)
class BatchResult:
    judgment: ModelResult[GoodwillJudgment]
    detections: tuple[ModelResult[DetectionVerdict], ...]
    draft_call_id: str | None = None
    reuse_job_id: str | None = None
    candidates: tuple[tuple[DetectionCandidate, NPCDetectionView], ...] = ()


@dataclass
class BatchCollection:
    batch: EvaluationBatch
    candidates: tuple[tuple[DetectionCandidate, NPCDetectionView], ...]
    judgment: ModelResult[GoodwillJudgment] | None = None
    detections: dict[int, ModelResult[DetectionVerdict]] = field(default_factory=dict)
    jobs: dict[str, ScheduledJob] = field(default_factory=dict)
    draft_call_id: str | None = None
    draft_result: ModelResult[dict[str, Any]] | None = None
    retained_workflow: bool = False
    source_review_reuse_ids: set[str] = field(default_factory=set)


class _StageDeferred(BaseException):
    """Private scheduling signal; provider validators must not make it a failure."""


@dataclass(frozen=True)
class _DeferredWork:
    """No provider was invoked; retain the collection and free this scheduler slot."""


_DEFERRED = _DeferredWork()


_TRANSIENT = {
    FailureCode.TIMEOUT,
    FailureCode.CONNECTION,
    FailureCode.RATE_LIMIT,
    FailureCode.OVERLOADED,
    FailureCode.QUEUE_FULL,
    FailureCode.PROVIDER_ERROR,
}
_MAX_DRAFT_AUDIT_BYTES = 2 * 1024 * 1024 + 128 * 1024


def _wall_time_ms() -> int:
    """UTC deadline seam, independent of the simulation clock and process lifetime."""
    return time_ns() // 1_000_000


def _policy_revision(event: EventState) -> int:
    return event.provenance.policies[-1].revision if event.provenance else 1


def _batch_from_input(state: Mapping[str, Any]) -> EvaluationBatch:
    def evidence(item: dict[str, Any]) -> Evidence:
        return Evidence(
            item["id"],
            item["kind"],
            item["text"],
            tuple(item["npc_ids"]),
            item["simulation_time_ms"],
            item["public"],
            tuple(item["source_ids"]),
        )

    return EvaluationBatch(
        state["batch_id"],
        state["event_id"],
        state["epoch"],
        state["fact_version"],
        tuple(state["scoring_npc_ids"]),
        tuple(evidence(i) for i in state["evidence"]),
        tuple(
            JudgeNPCView(
                m["npc_id"],
                m["name"],
                tuple(m["goals"]),
                tuple(evidence(i) for i in m["memories"]),
                {n: RelationView(**r) for n, r in m["relations"].items()},
                m["needs"],
            )
            for m in state["members"]
        ),
    )


def _retained_result[T](saved: dict[str, Any], payload_type: type[T]) -> ModelResult[T]:
    payload = payload_type(**saved["payload"]) if saved["payload"] is not None else None
    failure = (
        ModelFailure(FailureCode(saved["failure"]), "原冻结判断未通过，保留该结果。")
        if saved["failure"]
        else None
    )
    return ModelResult(payload, "retained", "", failure=failure)


def _save_result(result: ModelResult[Any]) -> dict[str, Any]:
    return {
        "payload": asdict(result.payload) if result.payload is not None else None,
        "failure": result.failure.code.value if result.failure else None,
    }


def _retained_candidates(
    saved: list[dict[str, Any]],
) -> tuple[tuple[DetectionCandidate, NPCDetectionView], ...]:
    return tuple(
        (
            DetectionCandidate(**item["candidate"]),
            NPCDetectionView(
                item["view"]["batch_id"],
                item["view"]["event_id"],
                item["view"]["epoch"],
                item["view"]["fact_version"],
                item["view"]["npc_id"],
                tuple(Evidence(**evidence) for evidence in item["view"]["evidence"]),
            ),
        )
        for item in saved
    )


class _ObservedJudgeProvider:
    """Persist each actual stage before the next stage or cancellation can erase it."""

    def __init__(self, runtime: "SettlementRuntime", collection: BatchCollection) -> None:
        self.runtime, self.collection = runtime, collection
        self.provider: CompletionProvider = runtime.authority.providers.llm

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        if not self.runtime.collection_current(self.collection):
            return ModelResult(
                None,
                "local",
                "",
                failure=ModelFailure(FailureCode.INVALID_REQUEST, "本批评估已经失效。"),
            )
        if self.runtime.retry_after_wait() is not None:
            raise _StageDeferred
        from choice.polarity_review import POLARITY_ROLE

        request_digest = None
        if role == POLARITY_ROLE:
            request_digest = hashlib.sha256(
                json.dumps(
                    {
                        "role": role,
                        "state": dict(state) if isinstance(state, Mapping) else state,
                        "instructions": instructions,
                        "schema": dict(schema),
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                    allow_nan=False,
                ).encode()
            ).hexdigest()
            if self.collection.retained_workflow:
                async with self.runtime.authority.lock:
                    saved = self.runtime.authority.store.source_review_calls(
                        self.collection.batch.event_id,
                        self.collection.batch.batch_id,
                        request_digest,
                    )
                    for call_id, details in saved:
                        audit = details["judge_audit"]
                        code = details.get("failure")
                        failure = None
                        if code == FailureCode.INVALID_RESPONSE.value:
                            failure = ModelFailure(
                                FailureCode.INVALID_RESPONSE, "本批已记录的来源复核格式无效。"
                            )
                        elif code is not None:
                            continue
                        else:
                            try:
                                validate_output(schema, audit["output"])
                            except (ValueError, TypeError, ValidationError):
                                failure = ModelFailure(
                                    FailureCode.INVALID_RESPONSE, "本批已记录的来源复核格式无效。"
                                )
                        self.collection.source_review_reuse_ids.add(call_id)
                        return ModelResult(
                            audit["output"] if failure is None else None,
                            "retained",
                            "",
                            failure=failure,
                            output_reference_legend=tuple(
                                tuple(pair) for pair in audit["output_reference_legend"]
                            ),
                        )
        started = perf_counter()
        try:
            with guarded_stage(partial(self.runtime.before_send, self.collection)):
                raw = await self.provider.complete(role, state, instructions, schema)
        except ModelCallCancelled as error:
            await self.observe(role, state, error.result, started, request_digest)
            # Already recorded: the scheduler must not manufacture a duplicate call.
            raise asyncio.CancelledError from error
        except TimeoutError:
            raw = ModelResult(
                None,
                "llm",
                "",
                failure=ModelFailure(FailureCode.TIMEOUT, "裁判请求超时；等待评估。", True),
            )
        except Exception:
            raw = ModelResult(
                None,
                "llm",
                "",
                failure=ModelFailure(FailureCode.PROVIDER_ERROR, "裁判暂不可用；等待评估。"),
            )
        accepted = await self.observe(role, state, raw, started, request_digest)
        if not accepted or not self.runtime.collection_current(self.collection):
            return replace(
                raw,
                payload=None,
                failure=ModelFailure(FailureCode.INVALID_REQUEST, "本批评估已经失效。"),
            )
        return raw

    async def observe(
        self,
        role: str,
        state: State,
        raw: ModelResult[dict[str, Any]],
        started: float,
        request_digest: str | None = None,
    ) -> bool:
        call_id = uuid4().hex
        audit = {
            "batch_id": self.collection.batch.batch_id,
            "input": state,
            "output": raw.payload,
            "output_reference_legend": list(raw.output_reference_legend),
            "score_role": role,
        }
        if request_digest is not None:
            audit["request_digest"] = request_digest
        from choice.polarity_review import FrozenPolarityInput

        if isinstance(state, (FrozenScoreInput, FrozenPolarityInput)):
            legend = state.reference_legend
            audit["input"] = state.audit_input()
            audit["output_reference_legend"] = list(legend)
            raw = replace(raw, output_reference_legend=legend)
            if isinstance(state, FrozenPolarityInput):
                audit["input_encoding"] = "canonical_source_questions"

        async def record() -> bool:
            async with self.runtime.authority.lock:
                accepted = self.runtime.authority.record_model_result(
                    self.collection.batch.event_id,
                    role,
                    raw,
                    self.collection.batch.epoch,
                    call_id=call_id,
                    latency_ms=(perf_counter() - started) * 1000,
                    judge_audit=audit,
                )
                self.runtime.remember_retry_after(self.collection.batch.event_id, raw.failure)
                return accepted

        task = asyncio.create_task(record())
        self.runtime.accounting_tasks.add(task)
        task.add_done_callback(self.runtime.accounting_tasks.discard)
        accepted = await asyncio.shield(task)
        if role == score_role(self.runtime.authority.providers.goodwill_profile):
            self.collection.draft_call_id = call_id
            if accepted and raw.ok:
                self.collection.draft_result = ModelResult(
                    raw.payload,
                    "retained",
                    "",
                    output_reference_legend=raw.output_reference_legend,
                )
        return accepted

    async def aclose(self) -> None:
        pass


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
        self.judge = create_judge(
            authority.providers.llm,
            authority.providers.goodwill_profile,
            grounding_max_sources=authority.providers.grounding_max_sources,
        )
        self.tasks = RuntimeTasks(authority.scheduler)
        self.pending: dict[str, EvaluationBatch] = {}
        self.collections: dict[str, BatchCollection] = {}
        self.next_attempt: dict[str, int] = {}
        self.draining: dict[str, Counter[tuple[str, str]]] = {}
        self.accounting_tasks: set[asyncio.Task[bool]] = set()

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
            and self.gate_allows(event)
            and not self.holds(event.event_id)
            and self.next_attempt.get(event.event_id, 0) <= event.simulation_time_ms
            and (event.evaluated_fact_version < event.fact_version or event.m.pending)
            and set(event.scoring_npc_ids)
            <= session.npc_runtime.initial_round.get(event.event_id, set())
        )

    def gate_allows(self, event: EventState) -> bool:
        gate = event.evaluation_gate
        return self.retry_after_wait() is None and (
            gate is None
            or (
                gate.fact_version != event.fact_version
                or gate.policy_revision != _policy_revision(event)
            )
            or (
                gate.status == "retry"
                and gate.attempts < 2
                and gate.epoch == event.epoch
                and gate.next_attempt_ms <= event.simulation_time_ms
            )
        )

    def retry_after_wait(self) -> ModelResult[dict[str, Any]] | None:
        # The session has one LLM provider. Switching focus, evidence or policy
        # must not bypass a still-live supplier wait recorded by another event.
        deadline = max(
            (
                event.evaluation_gate.retry_not_before_unix_ms
                for event in self.authority.events.values()
                if event.evaluation_gate is not None
            ),
            default=0,
        )
        remaining = deadline - _wall_time_ms()
        if remaining <= 0:
            return None
        return ModelResult(
            None,
            "local",
            "",
            failure=ModelFailure(
                FailureCode.RATE_LIMIT,
                "供应商要求的等待期限未到；保留当前状态。",
                True,
                retry_after_seconds=remaining / 1000,
            ),
        )

    def remember_retry_after(self, event_id: str, failure: ModelFailure | None) -> None:
        seconds = failure.retry_after_seconds if failure is not None else None
        if seconds is None or not isfinite(seconds) or seconds <= 0:
            return
        event = self.authority.events.get(event_id)
        if event is None or event.evaluation_gate is None or event.simulation_mode == "stopped":
            return
        gate = event.evaluation_gate
        # Split the fractional part to avoid overflowing a finite large delay.
        delay_ms = int(seconds) * 1000 + ceil((seconds % 1) * 1000)
        deadline = max(gate.retry_not_before_unix_ms, _wall_time_ms() + delay_ms)
        self.authority.commit(
            [
                replace_event(
                    event,
                    evaluation_gate=gate.model_copy(update={"retry_not_before_unix_ms": deadline}),
                )
            ],
            "evaluation_supplier_wait",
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
            gate = event.evaluation_gate
            same_gate = (
                gate is not None
                and gate.fact_version == event.fact_version
                and gate.policy_revision == _policy_revision(event)
            )
            batch = evaluation_batch(event)
            draft_result = None
            recovery_data = None
            if same_gate and gate is not None and gate.draft_call_id is not None:
                audit = session.store.judge_audit(gate.draft_call_id, event.event_id)
                if (
                    audit is None
                    or len(json.dumps(audit).encode()) > _MAX_DRAFT_AUDIT_BYTES
                    or audit.get("score_role", "goodwill_judge")
                    != score_role(session.providers.goodwill_profile)
                ):
                    session.commit(
                        [
                            replace_event(
                                event, evaluation_gate=gate.model_copy(update={"status": "closed"})
                            )
                        ],
                        "evaluation_recovery_unavailable",
                    )
                    continue
                batch = _batch_from_input(audit["input"])
                if batch.epoch != event.epoch or batch.fact_version != event.fact_version:
                    session.commit(
                        [
                            replace_event(
                                event, evaluation_gate=gate.model_copy(update={"status": "closed"})
                            )
                        ],
                        "evaluation_recovery_unavailable",
                    )
                    continue
                recovery_data = audit.get("recovery")
                if audit["output"] is not None:
                    draft_result = ModelResult(
                        audit["output"],
                        "retained",
                        "",
                        output_reference_legend=tuple(
                            tuple(pair) for pair in audit["output_reference_legend"]
                        ),
                    )
            candidates = (
                _retained_candidates(recovery_data["candidates"])
                if recovery_data
                else self.detection_inputs(batch, event)
            )
            collection = BatchCollection(batch, candidates)
            if recovery_data and gate is not None:
                collection.retained_workflow = True
                if gate.recovery_kind == "verification":
                    collection.judgment = _retained_result(
                        recovery_data["judgment"], GoodwillJudgment
                    )
                    draft_result = None
                collection.detections = {
                    index: _retained_result(saved, DetectionVerdict)
                    for index, saved in enumerate(recovery_data["detections"])
                    if saved["failure"] not in {code.value for code in _TRANSIENT}
                }
            collection.draft_result = draft_result
            collection.draft_call_id = gate.draft_call_id if same_gate and gate else None
            self.pending[event.event_id] = batch
            self.collections[event.event_id] = collection
            self.next_attempt[event.event_id] = event.simulation_time_ms + 5000
            candidate = replace_event(
                event,
                evaluation_gate=EvaluationGate(
                    fact_version=event.fact_version,
                    policy_revision=_policy_revision(event),
                    epoch=event.epoch,
                    attempts=gate.attempts + 1 if same_gate and gate else 1,
                    status="active",
                    retry_not_before_unix_ms=gate.retry_not_before_unix_ms if gate else 0,
                    draft_call_id=collection.draft_call_id,
                ),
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
        if self.retry_after_wait() is not None:
            return
        batch = collection.batch
        if collection.judgment is None and "grade" not in collection.jobs:
            key = f"{batch.event_id}:judgment:{batch.batch_id}"
            if self.tasks.submit(
                key,
                partial(self.evaluate_grade, collection),
                partial(self.complete_grade, collection),
                role="goodwill_judge",
                valid=partial(self.collection_current, collection),
            ):
                collection.jobs["grade"] = self.tasks.pending[key]
        for index, (candidate, view) in enumerate(collection.candidates):
            if index in collection.detections:
                continue
            identity = f"detection:{index}"
            if identity in collection.jobs:
                continue
            key = f"{batch.event_id}:{identity}:{batch.batch_id}"
            if self.tasks.submit(
                key,
                partial(self.evaluate_detection, collection, candidate, view),
                partial(self.complete_detection, collection, index),
                role="detection_verifier",
                valid=partial(self.collection_current, collection),
            ):
                collection.jobs[identity] = self.tasks.pending[key]

    async def evaluate_grade(
        self, collection: BatchCollection
    ) -> ModelResult[GoodwillJudgment] | _DeferredWork:
        try:
            return await create_judge(
                _ObservedJudgeProvider(self, collection),
                self.authority.providers.goodwill_profile,
                grounding_max_sources=self.authority.providers.grounding_max_sources,
            ).evaluate(collection.batch, draft_result=collection.draft_result)
        except _StageDeferred:
            return _DEFERRED

    async def before_send(self, collection: BatchCollection) -> None:
        # A returned draft/review releases its provider slot before its short,
        # shielded accounting task persists Retry-After. Let that publication
        # finish before another admitted request can pass the send boundary.
        while self.accounting_tasks:
            for task in tuple(self.accounting_tasks):
                await asyncio.shield(task)
                # An already-done task need not yield to its removal callback.
                self.accounting_tasks.discard(task)
        async with self.authority.lock:
            if not self.collection_current(collection) or self.retry_after_wait() is not None:
                raise _StageDeferred

    async def evaluate_detection(
        self, collection: BatchCollection, candidate: DetectionCandidate, view: NPCDetectionView
    ) -> ModelResult[DetectionVerdict] | _DeferredWork:
        if self.retry_after_wait() is not None:
            return _DEFERRED
        try:
            with guarded_stage(partial(self.before_send, collection)):
                return await self.judge.verify_detection(candidate, view)
        except _StageDeferred:
            return _DEFERRED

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
        self, collection: BatchCollection, result: ModelResult[GoodwillJudgment] | _DeferredWork
    ) -> bool | None:
        async with self.authority.lock:
            if not self.collection_current(collection):
                return False
            if isinstance(result, _DeferredWork):
                collection.jobs.pop("grade", None)
                collection.retained_workflow |= collection.draft_result is not None
                return False
            collection.judgment = result
            return self.finish_collection(collection)

    async def complete_detection(
        self,
        collection: BatchCollection,
        index: int,
        result: ModelResult[DetectionVerdict] | _DeferredWork,
    ) -> bool | None:
        async with self.authority.lock:
            if isinstance(result, _DeferredWork):
                if self.collection_current(collection):
                    collection.jobs.pop(f"detection:{index}", None)
                return False
            self.remember_retry_after(collection.batch.event_id, result.failure)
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
            collection.draft_call_id,
            next(iter(collection.jobs.values())).job_id if collection.retained_workflow else None,
            collection.candidates,
        )
        adopted = self.settle(collection.batch, result)
        for call_id in collection.source_review_reuse_ids:
            self.authority.store.record_judge_reuse(
                call_id,
                collection.batch.event_id,
                collection.batch.batch_id,
                collection.jobs["grade"].job_id,
                adopted,
                source_review=True,
            )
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
        gate = event.evaluation_gate
        failure = result.judgment.failure or next(
            (item.failure for item in result.detections if item.failure), None
        )
        grade_retry = (
            result.judgment.failure is not None and result.judgment.failure.code in _TRANSIENT
        )
        verification_retry = any(
            item.failure is not None and item.failure.code in _TRANSIENT
            for item in result.detections
        )
        recovery = (
            not valid
            and (grade_retry or verification_retry)
            and gate is not None
            and gate.attempts < 2
        )
        recovery_kind = (
            "both"
            if grade_retry and verification_retry
            else "grade"
            if grade_retry
            else "verification"
        )
        # Only a draft which actually reached review can be reused. Invalid
        # drafts never get a second draw under the same evidence/policy key.
        collection_id = result.draft_call_id
        audit = session.store.judge_audit(collection_id, batch.event_id) if collection_id else None
        recovery_data = {
            "judgment": _save_result(result.judgment),
            "detections": [_save_result(item) for item in result.detections],
            "candidates": [
                {"candidate": asdict(candidate), "view": asdict(view)}
                for candidate, view in result.candidates
            ],
        }
        if (
            recovery
            and audit is not None
            and collection_id is not None
            and len(json.dumps({**audit, "recovery": recovery_data}).encode())
            <= _MAX_DRAFT_AUDIT_BYTES
        ):
            session.store.retain_judge_recovery(collection_id, batch.event_id, recovery_data)
        else:
            recovery = False
        if result.reuse_job_id is not None and collection_id is not None:
            session.store.record_judge_reuse(
                collection_id, batch.event_id, batch.batch_id, result.reuse_job_id, valid
            )
        retained_value = "保留最近有效值" if event.evaluated_fact_version >= 0 else "当前仍为初始值"
        m = Goodwill.model_validate(
            {
                **event.m.model_dump(),
                "value": grade.value if valid and grade else event.m.value,
                "pending": not valid,
                "reason": "已根据固定人物名单的真实处境完成关系评估。"
                if valid
                else f"关系依据未通过复核；{retained_value}，等待新事实。"
                if failure is not None and failure.code == FailureCode.UNGROUNDED_RESPONSE
                else f"关系评估暂不可用；{retained_value}，等待评估。",
            }
        )
        changes: dict[str, object] = {
            "m": m,
            "judgment_reason": grade.reason if valid and grade else event.judgment_reason,
            "judgment_explanation": (
                json.loads(grade.explanation_json) if grade.explanation_json is not None else None
            )
            if valid and grade
            else event.judgment_explanation,
            "evaluated_fact_version": batch.fact_version if valid else event.evaluated_fact_version,
            "evaluation_gate": gate.model_copy(
                update={
                    "status": "retry" if recovery else "closed",
                    "next_attempt_ms": event.simulation_time_ms + 5000,
                    "failure_code": failure.code.value if failure else None,
                    "draft_call_id": collection_id if recovery else None,
                    "recovery_kind": recovery_kind if recovery else None,
                }
            )
            if gate is not None
            else None,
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
                changes["judgment_explanation"] = None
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
        if self.accounting_tasks:
            await asyncio.gather(*self.accounting_tasks, return_exceptions=True)
