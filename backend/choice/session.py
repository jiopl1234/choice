"""Authoritative game session; requests observe projections of the committed world."""

import asyncio
import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict, dataclass
from typing import Any, Literal
from uuid import uuid4

from choice.ai import AIProviders, ModelResult
from choice.archive_types import ArchiveVersioning, VersionPolicyCommand
from choice.generation import PreparationProgress, PreparationResult
from choice.interventions import InterventionRuntime
from choice.models import (
    AIStatus,
    CancelInterventionCommand,
    CreateEventCommand,
    EventSnapshot,
    EventState,
    FocusCommand,
    InterventionCommand,
    InterventionResponse,
    InterventionState,
    LimitedNPC,
    NPCState,
    PauseCommand,
    PreparationRecord,
    PreparationStatus,
    RuntimeStatus,
    SessionState,
    StreamNotification,
)
from choice.npc_runtime import NPCRuntime
from choice.preparation_runtime import PreparationRuntime
from choice.preparation_state import TERMINAL_PREPARATION, cancel_pending, cohort, configured_event
from choice.scheduling import RuntimeScheduler, SchedulerConfig, cadence, decision_interval_ms
from choice.settlement import SettlementRuntime
from choice.social_runtime import advance_social, social_public
from choice.storage import RequestReceipt, WorldStore
from choice.templates import EventTemplate
from choice.versioning import current_policy, new_provenance, public_versioning, recovered_event
from choice.world import initialize_knowledge
from choice.world_systems import (
    advance_life,
    advance_physics,
    can_cancel_intervention,
    cancel_plan,
    hold_life,
    initialize_systems,
    life_public,
    listeners_at,
    refresh_interventions,
    start_granted_life,
)


class SessionError(Exception):
    def __init__(self, status_code: int, message: str) -> None:
        self.status_code = status_code
        self.message = message
        super().__init__(message)


@dataclass(eq=False)
class Subscription:
    view: Literal["limited", "full"]
    queue: asyncio.Queue[StreamNotification]


class GameSession:
    def __init__(
        self,
        store: WorldStore,
        templates: dict[str, EventTemplate],
        clock: Callable[[], float],
        heartbeat_timeout_seconds: float,
        providers: AIProviders,
        scheduler_config: SchedulerConfig | None = None,
    ) -> None:
        self.store = store
        self.templates = templates
        self.events = {
            key: recovered_event(event, providers) for key, event in store.load_events().items()
        }
        self.preparations = store.load_preparations()
        saved_session = store.load_session()
        self.state = saved_session or SessionState()
        self.lock = asyncio.Lock()
        self.subscriptions: set[Subscription] = set()
        self.clock = clock
        self.heartbeat_timeout_seconds = heartbeat_timeout_seconds
        self.last_tick = clock()
        self.lease_deadline: float | None = None
        self.providers = providers
        self.scheduler = RuntimeScheduler(
            scheduler_config or SchedulerConfig(),
            lambda identity: (
                identity not in self.events or cadence(self.events[identity]) == "foreground"
            ),
            lambda identity: (
                self.events[identity].simulation_time_ms if identity in self.events else 0
            ),
            self.store.record_job,
            self.record_model_call,
        )
        self.npc_runtime = NPCRuntime(self)
        self.settlement = SettlementRuntime(self)
        self.intervention_runtime = InterventionRuntime(self)
        self.preparation_runtime = PreparationRuntime(self)
        mode = providers.mode
        self.ai_status = AIStatus(
            mode=mode,
            status="unavailable" if mode == "unconfigured" else "waiting",
            message=(
                "尚未配置 AI 供应商；人物等待真实决策，干预尚不可用。"
                if mode == "unconfigured"
                else "开发验证模式；人物等待模型决策，不代表真实 AI 质量。"
                if mode == "fixture"
                else "真实供应商已配置；人物等待模型决策。"
            ),
        )
        if saved_session is not None or self.events:
            recovered = SessionState(
                paused=True,
                closed=False,
                revision=self.state.revision + 1,
                focus_event_id=self.state.focus_event_id,
                preparation_epoch=self.state.preparation_epoch + 1,
            )
            self.commit(
                self.invalidate_events(),
                "session_recovered",
                state=recovered,
                preparations=cancel_pending(
                    self.preparations, "服务已重开，旧准备已取消；候选未进入挑战，可重新准备。"
                ),
            )

    @property
    def paused(self) -> bool:
        return self.state.paused

    def set_ai_message(self, message: str) -> None:
        self.ai_status = AIStatus(mode=self.providers.mode, status="waiting", message=message)

    def changed_event(self, event: EventState, **changes: object) -> EventState:
        return EventState.model_validate(
            {**event.model_dump(), "revision": event.revision + 1, **changes}
        )

    def invalidate_events(self) -> list[EventState]:
        return [self.changed_event(event, epoch=event.epoch + 1) for event in self.events.values()]

    def commit(
        self,
        events: list[EventState],
        kind: str,
        *,
        state: SessionState | None = None,
        receipt: RequestReceipt | None = None,
        preparations: list[PreparationRecord] | None = None,
        npc_id: str | None = None,
    ) -> None:
        # There is no await between validation, durable commit, and publication.
        # Every future causal capability must use this same boundary under self.lock.
        updated_events = []
        for event in events:
            previous = self.events.get(event.event_id)
            if previous is None or (
                event.fact_version != previous.fact_version
                or event.npcs != previous.npcs
                or [
                    item.model_dump(include={"id", "status", "x", "y", "picked_up"})
                    for item in event.deliveries
                ]
                != [
                    item.model_dump(include={"id", "status", "x", "y", "picked_up"})
                    for item in previous.deliveries
                ]
            ):
                event = event.model_copy(
                    update={"last_semantic_update_ms": event.simulation_time_ms}
                )
            updated_events.append(event)
            if previous is not None:
                if event.revision <= previous.revision or event.epoch < previous.epoch:
                    raise ValueError("事件提交不能覆盖较新的版本。")
                if previous.outcome == "success" and event.outcome != "success":
                    raise ValueError("已提交的成功不能撤销。")
                if previous.outcome == "failure" and event != previous:
                    # Lifecycle metadata may advance; archived facts may not.
                    old_facts = previous.model_dump(exclude={"epoch", "revision"})
                    new_facts = event.model_dump(exclude={"epoch", "revision"})
                    if old_facts != new_facts:
                        raise ValueError("失败归档的世界不能继续改写。")
        events = updated_events
        next_state = SessionState.model_validate(
            {
                **(state or self.state).model_dump(),
                "sequence": self.state.sequence + 1,
            }
        )
        self.store.commit(events, kind, receipt, next_state, preparations, npc_id=npc_id)
        for event in events:
            previous = self.events.get(event.event_id)
            if previous is not None and (
                previous.epoch != event.epoch or event.outcome == "failure"
            ):
                self.npc_runtime.invalidate(event.event_id)
                self.settlement.invalidate(event.event_id)
                self.intervention_runtime.invalidate(event.event_id)
        self.events.update({event.event_id: event for event in events})
        self.state = next_state
        self.preparations.update({record.request_id: record for record in preparations or []})
        changed_ids = {event.event_id for event in events}
        if state is not None and self.state.focus_event_id is not None:
            changed_ids.add(self.state.focus_event_id)
        for subscription in self.subscriptions:
            for event_id in changed_ids:
                notification = self.notification(event_id, subscription.view)
                if subscription.queue.full():
                    # A slow observer recovers skipped sequences using a GET snapshot.
                    subscription.queue.get_nowait()
                subscription.queue.put_nowait(notification)

    def notification(self, event_id: str, view: Literal["limited", "full"]) -> StreamNotification:
        snapshot = self.snapshot(event_id, view)
        return StreamNotification(
            event_id=event_id,
            epoch=snapshot.epoch,
            sequence=self.state.sequence,
            snapshot=snapshot,
        )

    def subscribe(self, view: Literal["limited", "full"]) -> Subscription:
        subscription = Subscription(view, asyncio.Queue(maxsize=32))
        self.subscriptions.add(subscription)
        if self.state.focus_event_id is not None:
            subscription.queue.put_nowait(self.notification(self.state.focus_event_id, view))
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        self.subscriptions.discard(subscription)

    def ensure_open(self) -> None:
        if self.state.closed:
            raise SessionError(410, "会话已保存并关闭，请重新启动后继续。")

    async def tick(self) -> None:
        async with self.lock:
            now = self.clock()
            if self.state.closed or self.paused or self.lease_deadline is None:
                self.last_tick = now
                return
            effective_now = min(now, self.lease_deadline)
            elapsed_ms = max(0, round((effective_now - self.last_tick) * 1000))
            events = [
                self.advance_event(event, elapsed_ms)
                for event in self.events.values()
                if event.simulation_mode != "stopped"
                and elapsed_ms > 0
                and self.model_policy_ready(event)
            ]
            if now >= self.lease_deadline:
                by_id = {event.event_id: event for event in events}
                events = [
                    self.changed_event(
                        by_id.get(event.event_id, event),
                        epoch=event.epoch + 1,
                    )
                    for event in self.events.values()
                ]
                state = SessionState(
                    paused=True,
                    revision=self.state.revision + 1,
                    focus_event_id=self.state.focus_event_id,
                    preparation_epoch=self.state.preparation_epoch + 1,
                )
                self.commit(
                    events,
                    "client_lease_expired",
                    state=state,
                    preparations=cancel_pending(
                        self.preparations, "客户端已离开，准备已取消；候选未进入挑战，可重新准备。"
                    ),
                )
                self.preparation_runtime.invalidate()
                self.lease_deadline = None
            elif events:
                self.commit(events, "clock_advanced")
            self.last_tick = now
            self.intervention_runtime.dispatch()
            self.npc_runtime.dispatch()
            self.settlement.dispatch()
            self.preparation_runtime.dispatch()

    def advance_event(self, event: EventState, elapsed_ms: int) -> EventState:
        candidate = self.changed_event(
            event, simulation_time_ms=event.simulation_time_ms + elapsed_ms
        )
        if self.settlement.holds(event.event_id):
            # Clock revisions keep observers responsive while the semantic batch
            # is frozen. Shipping deadlines shift; no catch-up fact is invented.
            return hold_life(
                self.changed_event(
                    candidate,
                    deliveries=[
                        item.model_copy(
                            update={
                                **(
                                    {"held_ms": item.held_ms + elapsed_ms}
                                    if item.picked_up
                                    else {"departed_at_ms": item.departed_at_ms + elapsed_ms}
                                ),
                                "arrival_at_ms": item.arrival_at_ms + elapsed_ms,
                            }
                        )
                        if item.status == "in_transit"
                        else item
                        for item in candidate.deliveries
                    ],
                ),
                elapsed_ms,
            )
        updated, motions = advance_physics(event, candidate, elapsed_ms)
        updated = advance_life(event, updated, motions)
        updated = advance_social(updated, lambda at, x, y: listeners_at(event, motions, at, x, y))
        updated = start_granted_life(updated)
        return refresh_interventions(updated)

    def snapshot(self, event_id: str, view: Literal["limited", "full"]) -> EventSnapshot:
        event = self.events.get(event_id)
        if event is None:
            raise SessionError(404, "事件不存在。")
        npcs: list[NPCState | LimitedNPC]
        if view == "full":
            npcs = list(event.npcs)
        else:
            npcs = [
                LimitedNPC.model_validate(npc.model_dump(include=set(LimitedNPC.model_fields)))
                for npc in event.npcs
            ]
        fields = set(EventSnapshot.model_fields) - {
            "archive_versioning",
            "history_provenance",
            "npcs",
            "interventions",
            "deliveries",
            "supply_sources",
            "facts",
            "archive",
            "life",
            "social",
        }
        data = event.model_dump(include=fields)
        if event.outcome != "failure" and event.evaluated_fact_version < event.fact_version:
            data["m"]["pending"] = True
        if view == "full" and event.judgment_reason:
            data["m"]["reason"] = event.judgment_reason
        if view == "full" and event.judgment_explanation is not None:
            data["m"]["explanation"] = event.judgment_explanation
        return EventSnapshot(
            **data,
            archive_versioning=public_versioning(event, set(self.templates)),
            history_provenance=event.provenance if view == "full" else None,
            npcs=npcs,
            paused=self.paused,
            session_revision=self.state.revision,
            focus_event_id=self.state.focus_event_id,
            ai_status=self.ai_status,
            life=life_public(event),
            social=social_public(event),
            interventions=[
                self.intervention_response(event, item).model_dump() for item in event.interventions
            ],
            deliveries=[
                item.model_dump(
                    include={
                        "id",
                        "request_id",
                        "source_id",
                        "destination_id",
                        "item_kind",
                        "quantity",
                        "status",
                        "x",
                        "y",
                        "departed_at_ms",
                        "arrival_at_ms",
                        "picked_up",
                    }
                )
                for item in event.deliveries
            ],
            supply_sources=[
                item.model_dump(include={"id", "name", "x", "y", "inventory", "reserved"})
                for item in event.supply_sources
            ],
            facts=[fact for fact in event.facts if view == "full" or fact.public],
            dialogue_turns=[
                turn for conversation in event.conversations for turn in conversation.turns
            ],
            outcome_reason=event.archive.reason
            if view == "full" and event.archive
            else "事件已失败归档。"
            if event.archive
            else None,
            archive=event.archive.model_dump()
            if view == "full" and event.archive
            else {
                "cause": event.archive.cause,
                "reason": "事件已失败归档。",
                "simulation_time_ms": event.archive.simulation_time_ms,
                "batch_id": event.archive.batch_id,
            }
            if event.archive
            else None,
            runtime=self.runtime_status(event),
            preparation=event.preparation_metadata
            if view == "full"
            else {
                "template_version": event.preparation_metadata.get("template_version"),
                "content_schema_version": event.preparation_metadata.get("content_schema_version"),
                "generator_schema_version": event.preparation_metadata.get(
                    "generator_schema_version"
                ),
                "initial_value": event.preparation_metadata.get("initial_evaluation", {}).get(
                    "value"
                ),
            }
            if event.preparation_metadata
            else None,
        )

    def runtime_status(self, event: EventState) -> RuntimeStatus:
        active, queued = self.scheduler.counts(event.event_id)
        mode = cadence(event)
        message = (
            "事件已归档，停止生活。"
            if mode == "stopped"
            else self.version_status(event).message
            if not self.model_policy_ready(event)
            else "会话已暂停，全部事件停止推进。"
            if self.paused
            else "成功已保留，人物以低频继续生活。"
            if mode == "success"
            else "后台以低频继续生活，已有移动和配送持续推进。"
            if mode == "background"
            else "前台优先，人物等待自己的合法决定。"
        )
        return RuntimeStatus(
            cadence=mode,
            decision_interval_ms=0 if mode == "stopped" else decision_interval_ms(event),
            waiting=mode != "stopped"
            and (
                not self.model_policy_ready(event)
                or not self.paused
                and (active + queued > 0 or event.m.pending)
            ),
            active_calls=active,
            queued_calls=queued,
            last_semantic_update_ms=event.last_semantic_update_ms,
            lag_ms=max(
                (
                    max(0, event.simulation_time_ms - job.queued_at_ms)
                    for job in [*self.scheduler.queue, *self.scheduler.active.values()]
                    if job.event_id == event.event_id and not job.cancelled
                ),
                default=0,
            ),
            message=message,
        )

    def version_status(self, event: EventState) -> ArchiveVersioning:
        return public_versioning(event, set(self.templates))

    def model_policy_ready(self, event: EventState) -> bool:
        return self.version_status(event).continuation_status == "ready"

    def record_model_result(
        self,
        event_id: str,
        role: str,
        result: ModelResult[Any],
        epoch: int,
        *,
        call_id: str | None = None,
        latency_ms: float | None = None,
        judge_audit: dict[str, Any] | None = None,
        npc_id: str | None = None,
    ) -> bool:
        """Record consumption even when the historical model policy rejects adoption."""
        event = self.events.get(event_id)
        record = event.provenance if event else None
        policies = (
            [policy for policy in record.policies if policy.event_epoch <= epoch] if record else []
        )
        policy = policies[-1] if policies else None
        context = {
            "policy_revision": policy.revision if policy else None,
            "prompt_version": policy.prompt_versions.get(role) if policy else None,
            "evaluation_version": policy.evaluation_version if policy else None,
            "configured_model_label": policy.policy.configured_labels.get(
                "jev" if role == "npc_decision" else "llm"
            )
            if policy
            else None,
            "model_verification": "unverified_alias"
            if result.provider in {"llm", "jev"}
            else "fixture"
            if self.providers.mode == "fixture"
            else "unknown",
            "version_status": "recorded",
        }
        if npc_id is not None:
            context["npc_id"] = npc_id
        current = (
            event is not None
            and epoch == event.epoch
            and not self.paused
            and not self.state.closed
            and self.model_policy_ready(event)
        )
        expected = policy.policy.reported_labels.get(role) if policy else None
        changed = (
            current
            and result.ok
            and bool(result.model)
            and expected is not None
            and result.model != expected
        )
        if changed:
            context["version_status"] = "model_label_changed"
        if judge_audit is not None:
            audit_input = judge_audit.get("input", {})
            canonical = audit_input.get("canonical_input", audit_input)
            context.update(
                batch_id=canonical.get("batch_id"),
                fact_version=canonical.get("fact_version"),
                evaluation_epoch=epoch,
            )
        self.store.record_usage(
            call_id or uuid4().hex,
            event_id,
            role,
            result,
            version_context=context,
            latency_ms=latency_ms,
            judge_audit=judge_audit,
        )
        if not current or event is None or record is None or policy is None:
            return False
        if changed:
            blocked = record.model_copy(
                update={
                    "continuation_required": True,
                    "blocked_reason": (
                        "模型报告的版本标签已改变；本次输出未采用，原事实与 M 保留，"
                        "请明确选择今后的版本。"
                    ),
                }
            )
            self.commit(
                [self.changed_event(event, epoch=event.epoch + 1, provenance=blocked)],
                "model_label_changed",
            )
            return False
        if result.ok and result.model and expected is None:
            observed = policy.model_copy(
                update={
                    "policy": policy.policy.model_copy(
                        update={
                            "reported_labels": {**policy.policy.reported_labels, role: result.model}
                        }
                    )
                }
            )
            updated = record.model_copy(update={"policies": [*record.policies[:-1], observed]})
            self.commit([self.changed_event(event, provenance=updated)], "model_label_observed")
        return True

    async def accept_version_policy(
        self, event_id: str, command: VersionPolicyCommand
    ) -> EventSnapshot:
        async with self.lock:
            fingerprint = self.request_fingerprint(
                "version_policy", {"event_id": event_id, "decision": command.decision}
            )
            if self.existing_receipt(command.request_id, fingerprint) is not None:
                return self.snapshot(event_id, "limited")
            self.ensure_open()
            event = self.events.get(event_id)
            if event is None:
                raise SessionError(404, "事件不存在。")
            if event.outcome == "failure":
                raise SessionError(409, "失败档案只读，不能通过模型迁移重开挑战。")
            if self.version_status(event).continuation_status == "missing_dependencies":
                raise SessionError(
                    409, "原事件依赖缺失，请先安装相应资源或模板版本；不能重新生成。"
                )
            record = event.provenance
            if record is None:
                raise SessionError(409, "事件缺少版本记录，不能静默继续。")
            accepted = record.model_copy(
                update={
                    "policies": [
                        *record.policies,
                        current_policy(self.providers, event, request_id=command.request_id),
                    ],
                    "continuation_required": False,
                    "blocked_reason": None,
                }
            )
            self.commit(
                [self.changed_event(event, epoch=event.epoch + 1, provenance=accepted)],
                "model_policy_accepted",
                receipt=RequestReceipt(command.request_id, fingerprint, event_id),
            )
            return self.snapshot(event_id, "limited")

    def diagnostics(self) -> dict[str, object]:
        return {
            "scheduler": self.scheduler.snapshot(),
            "providers": {
                name: asdict(snapshot)
                for name, snapshot in self.providers.limits_snapshot().items()
            },
            "events": [
                {"event_id": event.event_id, "runtime": self.runtime_status(event).model_dump()}
                for event in self.events.values()
            ],
            "jobs": self.store.jobs(),
        }

    def request_fingerprint(self, operation: str, payload: dict[str, str | bool]) -> str:
        encoded = json.dumps(
            {"operation": operation, "payload": payload}, sort_keys=True, ensure_ascii=False
        ).encode("utf-8")
        return hashlib.sha256(encoded).hexdigest()

    def existing_receipt(self, request_id: str, fingerprint: str) -> RequestReceipt | None:
        receipt = self.store.receipt(request_id)
        if receipt is not None and receipt.fingerprint != fingerprint:
            raise SessionError(409, "该请求标识已用于不同内容，请为新操作使用新的请求标识。")
        return receipt

    async def create_event(self, command: CreateEventCommand) -> EventSnapshot | PreparationStatus:
        async with self.lock:
            fingerprint = self.request_fingerprint(
                "create_event", {"template_id": command.template_id}
            )
            receipt = self.existing_receipt(command.request_id, fingerprint)
            if command.request_id in self.preparations:
                return self.preparations[command.request_id].public()
            if receipt is not None:
                if receipt.event_id is None:
                    raise SessionError(409, "该请求没有对应的事件。")
                return self.snapshot(receipt.event_id, "limited")
            self.ensure_open()
            existing = next(
                (
                    event
                    for event in self.events.values()
                    if event.template_id == command.template_id
                ),
                None,
            )
            if existing is not None:
                self.focus_event(
                    existing.event_id,
                    RequestReceipt(command.request_id, fingerprint, existing.event_id),
                    "candidate_reentered",
                )
                return self.snapshot(existing.event_id, "limited")
            template = self.templates.get(command.template_id)
            if template is None:
                raise SessionError(404, "事件模板不存在。")
            if template.generation is not None:
                return self.queue_preparation(command, fingerprint)
            event = initialize_systems(
                configured_event(template, initialize_knowledge(template.instantiate()))
            )
            event = event.model_copy(update={"provenance": new_provenance(event, self.providers)})
            events = [
                self.changed_event(previous, simulation_mode="background")
                for previous in self.events.values()
                if previous.simulation_mode == "foreground"
            ]
            state = SessionState(
                paused=self.paused,
                revision=self.state.revision + 1,
                focus_event_id=event.event_id,
                preparation_epoch=self.state.preparation_epoch,
            )
            self.ensure_open()
            self.commit(
                [*events, event],
                "event_created",
                receipt=RequestReceipt(command.request_id, fingerprint, event.event_id),
                state=state,
            )
            self.lease_deadline = self.clock() + self.heartbeat_timeout_seconds
            self.last_tick = self.clock()
            return self.snapshot(event.event_id, "limited")

    def queue_preparation(self, command: CreateEventCommand, fingerprint: str) -> PreparationStatus:
        pending = next(
            (
                record
                for record in self.preparations.values()
                if record.template_id == command.template_id
                and record.status not in TERMINAL_PREPARATION
            ),
            None,
        )
        record = (
            pending.model_copy(update={"request_id": command.request_id})
            if pending
            else (
                PreparationRecord(
                    request_id=command.request_id,
                    template_id=command.template_id,
                    job_id=command.request_id,
                    reserved_event_id=uuid4().hex,
                    epoch=self.state.preparation_epoch,
                    message="候选已排队准备；完整生成与独立初评通过后才进入挑战。",
                )
            )
        )
        self.commit(
            [],
            "preparation_queued",
            preparations=[record],
            receipt=RequestReceipt(command.request_id, fingerprint, None),
        )
        if not self.paused:
            self.lease_deadline = self.clock() + self.heartbeat_timeout_seconds
            self.last_tick = self.clock()
        return record.public()

    def preparation_status(self, request_id: str) -> PreparationStatus:
        record = self.preparations.get(request_id)
        if record is None:
            raise SessionError(404, "准备请求不存在。")
        return record.public()

    def update_preparation_progress(self, job_id: str, progress: PreparationProgress) -> None:
        record = self.preparations.get(job_id)
        if (
            record is None
            or record.status in TERMINAL_PREPARATION
            or self.paused
            or self.state.closed
            or record.epoch != self.state.preparation_epoch
            or progress.stage == "failed"
        ):
            return
        stage = "evaluating" if progress.stage == "ready" else progress.stage
        if record.status == stage:
            return
        self.commit(
            [],
            "preparation_progress",
            preparations=cohort(
                self.preparations,
                job_id,
                status=stage,
                message="内容校验与初评已完成，正在保存完整事件。"
                if progress.stage == "ready"
                else progress.message,
            ),
        )

    async def record_model_call(
        self,
        event_id: str,
        role: str,
        result: ModelResult[Any],
        latency_ms: float | None = None,
        *,
        judge_audit: dict[str, Any] | None = None,
    ) -> None:
        async with self.lock:
            from choice.generation import GROUNDING_PROMPT_VERSION, JUDGE_PROMPT_VERSION
            from choice.score_explanation import (
                EXPLANATION_VERSION,
                SCORE_PROMPT_VERSION,
                SCORE_ROLE,
            )

            prompts = {
                "goodwill_judge": JUDGE_PROMPT_VERSION,
                "goodwill_grounding": GROUNDING_PROMPT_VERSION,
                SCORE_ROLE: SCORE_PROMPT_VERSION,
            }
            from choice.polarity_review import POLARITY_ROLE
            from choice.reviewed_score import (
                BALANCE_PROMPT_VERSION,
                POLARITY_PROMPT_VERSION,
                REVIEWED_VERSION,
            )
            from choice.source_balance import BALANCE_ROLE

            prompts.update(
                {BALANCE_ROLE: BALANCE_PROMPT_VERSION, POLARITY_ROLE: POLARITY_PROMPT_VERSION}
            )
            self.store.record_usage(
                uuid4().hex,
                event_id,
                role,
                result,
                latency_ms=latency_ms,
                judge_audit=judge_audit,
                version_context={
                    "prompt_version": prompts.get(role),
                    "evaluation_version": REVIEWED_VERSION
                    if role in {BALANCE_ROLE, POLARITY_ROLE}
                    else EXPLANATION_VERSION
                    if role == SCORE_ROLE
                    else "goodwill-evidence-v3"
                    if role in prompts
                    else None,
                },
            )

    async def accept_preparation(
        self, record: PreparationRecord, result: PreparationResult
    ) -> bool:
        async with self.lock:
            current = self.preparations.get(record.job_id)
            if (
                current is None
                or current.status in TERMINAL_PREPARATION
                or self.state.closed
                or self.paused
                or record.epoch != self.state.preparation_epoch
                or current.reserved_event_id != record.reserved_event_id
                or current.epoch != record.epoch
            ):
                return False
            metadata = result.metadata.model_dump(mode="json")
            if not result.ok or result.prepared is None:
                self.commit(
                    [],
                    "preparation_failed",
                    preparations=cohort(
                        self.preparations,
                        record.job_id,
                        status="failed",
                        metadata=metadata,
                        message=result.failure.message
                        if result.failure
                        else "内容准备失败，候选未进入挑战，可重新准备。",
                    ),
                )
                return False
            prepared = result.prepared.event
            if (
                prepared.event_id != record.reserved_event_id
                or prepared.template_id != record.template_id
            ):
                raise ValueError("准备结果不能更改候选或事件的身份。")
            if any(event.template_id == record.template_id for event in self.events.values()):
                return False
            event = initialize_systems(
                configured_event(self.templates[record.template_id], initialize_knowledge(prepared))
            ).model_copy(update={"preparation_metadata": metadata})
            event = event.model_copy(update={"provenance": new_provenance(event, self.providers)})
            events = [
                self.changed_event(previous, simulation_mode="background")
                for previous in self.events.values()
                if previous.simulation_mode == "foreground"
            ]
            state = self.state.model_copy(
                update={
                    "revision": self.state.revision + 1,
                    "focus_event_id": event.event_id,
                }
            )
            self.commit(
                [*events, event],
                "prepared_event_created",
                state=state,
                preparations=cohort(
                    self.preparations,
                    record.job_id,
                    status="ready",
                    metadata=metadata,
                    bound_event_id=event.event_id,
                    message="完整内容与独立初评已保存，可以进入挑战。",
                ),
            )
            return True

    async def focus(self, command: FocusCommand) -> EventSnapshot:
        async with self.lock:
            fingerprint = self.request_fingerprint("focus", {"event_id": command.event_id})
            if self.existing_receipt(command.request_id, fingerprint) is not None:
                return self.snapshot(command.event_id, "limited")
            self.ensure_open()
            self.focus_event(
                command.event_id,
                RequestReceipt(command.request_id, fingerprint, command.event_id),
                "event_focused",
            )
            return self.snapshot(command.event_id, "limited")

    def focus_event(self, event_id: str, receipt: RequestReceipt, kind: str) -> None:
        if event_id not in self.events:
            raise SessionError(404, "事件不存在。")
        events = []
        for event in self.events.values():
            mode = (
                "stopped"
                if event.outcome == "failure"
                else "foreground"
                if event.event_id == event_id
                else "background"
            )
            if event.simulation_mode != mode:
                events.append(self.changed_event(event, simulation_mode=mode))
        state = SessionState(
            paused=self.paused,
            revision=self.state.revision + 1,
            focus_event_id=event_id,
            preparation_epoch=self.state.preparation_epoch,
        )
        self.commit(events, kind, state=state, receipt=receipt)

    async def pause(self, command: PauseCommand) -> dict[str, bool]:
        async with self.lock:
            fingerprint = self.request_fingerprint("pause", {"paused": command.paused})
            if self.existing_receipt(command.request_id, fingerprint) is not None:
                return {"paused": self.paused}
            self.ensure_open()
            state = SessionState(
                paused=command.paused,
                revision=self.state.revision + 1,
                focus_event_id=self.state.focus_event_id,
                preparation_epoch=self.state.preparation_epoch + int(command.paused != self.paused),
            )
            events = self.invalidate_events() if command.paused != self.paused else []
            preparations = (
                cancel_pending(
                    self.preparations, "会话已暂停，旧准备已取消；候选未进入挑战，可重新准备。"
                )
                if command.paused and not self.paused
                else [
                    record.model_copy(update={"epoch": state.preparation_epoch})
                    for record in self.preparations.values()
                    if record.status == "queued" and not command.paused
                ]
            )
            self.commit(
                events,
                "session_paused" if command.paused else "session_resumed",
                state=state,
                receipt=RequestReceipt(command.request_id, fingerprint, None),
                preparations=preparations,
            )
            if command.paused:
                self.preparation_runtime.invalidate()
            now = self.clock()
            self.last_tick = now
            self.lease_deadline = None if command.paused else now + self.heartbeat_timeout_seconds
            return {"paused": self.paused}

    async def shutdown(self) -> dict[str, bool]:
        async with self.lock:
            if self.state.closed:
                return {"saved": True}
            state = SessionState(
                paused=True,
                closed=True,
                revision=self.state.revision + 1,
                focus_event_id=self.state.focus_event_id,
                preparation_epoch=self.state.preparation_epoch + 1,
            )
            self.commit(
                self.invalidate_events(),
                "session_shutdown",
                state=state,
                preparations=cancel_pending(
                    self.preparations, "会话已保存关闭，旧准备已取消；重开后可重新准备。"
                ),
            )
            self.preparation_runtime.invalidate()
            self.lease_deadline = None
            self.last_tick = self.clock()
            return {"saved": True}

    async def close_tasks(self) -> None:
        await asyncio.gather(
            self.npc_runtime.aclose(),
            self.settlement.aclose(),
            self.intervention_runtime.aclose(),
            self.preparation_runtime.aclose(),
        )
        await self.scheduler.aclose()

    async def heartbeat(self) -> dict[str, bool]:
        # Check an already expired lease before renewing it. A late reconnection
        # must never retroactively authorize its offline interval.
        await self.tick()
        async with self.lock:
            self.ensure_open()
            if not self.paused:
                self.lease_deadline = self.clock() + self.heartbeat_timeout_seconds
            return {"alive": True}

    def intervention_response(
        self, event: EventState, row: InterventionState
    ) -> InterventionResponse:
        return InterventionResponse.model_validate(
            {
                **row.model_dump(include=set(InterventionResponse.model_fields)),
                "can_cancel": not self.state.closed and can_cancel_intervention(event, row),
            }
        )

    async def intervene(self, event_id: str, command: InterventionCommand) -> InterventionResponse:
        async with self.lock:
            fingerprint = self.request_fingerprint(
                "intervene", {"event_id": event_id, "text": command.text}
            )
            receipt = self.existing_receipt(command.request_id, fingerprint)
            event = self.events.get(event_id)
            if event is None:
                raise SessionError(404, "事件不存在。")
            row = next(
                (item for item in event.interventions if item.request_id == command.request_id),
                None,
            )
            if receipt is not None:
                if row is not None:
                    return self.intervention_response(event, row)
                return InterventionResponse(
                    request_id=command.request_id,
                    message="尚未配置管理员模型；此请求没有改变世界。",
                )
            self.ensure_open()
            if event.outcome == "failure":
                raise SessionError(409, "失败归档只供阅读，不能再接受干预。")
            if not self.model_policy_ready(event):
                raise SessionError(409, self.version_status(event).message)
            if not any(
                event.supports(capability)
                for capability in (
                    "delivery",
                    "transition_weather",
                    "publish_invitation",
                    "open_resource_discussion",
                )
            ):
                raise SessionError(409, "此事件未启用配送能力；可观察人物已启用的日常行动。")
            if self.providers.mode == "unconfigured":
                self.commit(
                    [],
                    "intervention_unavailable",
                    receipt=RequestReceipt(command.request_id, fingerprint, event_id),
                )
                return InterventionResponse(
                    request_id=command.request_id,
                    message="尚未配置管理员模型；此请求没有改变世界。",
                )
            if sum(item.status in {"queued", "planning"} for item in event.interventions) >= 16:
                raise SessionError(429, "此事件已有过多等待规划的请求，请等待或取消。")
            row = InterventionState(
                request_id=command.request_id,
                status="queued",
                message="已排队；管理员将检验有来源的配送能力。",
                text=command.text,
                epoch=event.epoch,
                fact_version=event.fact_version,
            )
            candidate = self.changed_event(event, interventions=[*event.interventions, row])
            self.commit(
                [candidate],
                "intervention_queued",
                receipt=RequestReceipt(command.request_id, fingerprint, event_id),
            )
            return self.intervention_response(candidate, row)

    async def cancel_intervention(
        self, event_id: str, intervention_id: str, command: CancelInterventionCommand
    ) -> InterventionResponse:
        async with self.lock:
            fingerprint = self.request_fingerprint(
                "cancel_intervention",
                {
                    "event_id": event_id,
                    "intervention_id": intervention_id,
                },
            )
            receipt = self.existing_receipt(command.request_id, fingerprint)
            event = self.events.get(event_id)
            if event is None:
                raise SessionError(404, "事件不存在。")
            row = next(
                (item for item in event.interventions if item.request_id == intervention_id), None
            )
            if row is None:
                raise SessionError(404, "管理员请求不存在。")
            if receipt is None:
                self.ensure_open()
                if event.outcome == "failure":
                    raise SessionError(409, "失败归档只供阅读，不能再取消或改变事实。")
                candidate = cancel_plan(event, intervention_id)
                self.commit(
                    [candidate] if candidate != event else [],
                    "intervention_cancelled",
                    receipt=RequestReceipt(command.request_id, fingerprint, event_id),
                )
                row = next(
                    item
                    for item in self.events[event_id].interventions
                    if item.request_id == intervention_id
                )
            return self.intervention_response(self.events[event_id], row)

    def list_events(self) -> list[dict[str, object]]:
        return [
            {
                "event_id": event.event_id,
                "template_id": event.template_id,
                "title": event.title,
                "description": event.description,
                "outcome": event.outcome,
                "simulation_mode": event.simulation_mode,
                "simulation_time_ms": event.simulation_time_ms,
                "paused": self.paused,
                "runtime": self.runtime_status(event).model_dump(),
                "archive_versioning": self.version_status(event).model_dump(),
            }
            for event in self.events.values()
        ]
