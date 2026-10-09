"""Authoritative game session; requests observe projections of the committed world."""

import asyncio
import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal

from choice.ai import AIProviders
from choice.models import (
    AIStatus,
    CreateEventCommand,
    EventSnapshot,
    EventState,
    FocusCommand,
    InterventionCommand,
    InterventionResponse,
    LimitedNPC,
    NPCState,
    PauseCommand,
    SessionState,
    StreamNotification,
)
from choice.storage import RequestReceipt, WorldStore
from choice.templates import EventTemplate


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
    ) -> None:
        self.store = store
        self.templates = templates
        self.events = store.load_events()
        saved_session = store.load_session()
        self.state = saved_session or SessionState()
        self.lock = asyncio.Lock()
        self.subscriptions: set[Subscription] = set()
        self.clock = clock
        self.heartbeat_timeout_seconds = heartbeat_timeout_seconds
        self.last_tick = clock()
        self.lease_deadline: float | None = None
        self.providers = providers
        mode = providers.mode
        self.ai_status = AIStatus(
            mode=mode,
            status="unavailable" if mode == "unconfigured" else "waiting",
            message=(
                "尚未配置 AI 供应商；人物等待真实决策，干预尚不可用。"
                if mode == "unconfigured"
                else "开发验证模式；尚未启用人物决策与裁判，不代表真实 AI 质量。"
                if mode == "fixture"
                else "真实供应商已配置；人物决策与裁判尚未启用。"
            ),
        )
        if saved_session is not None or self.events:
            recovered = SessionState(
                paused=True,
                closed=False,
                revision=self.state.revision + 1,
                focus_event_id=self.state.focus_event_id,
            )
            self.commit(self.invalidate_events(), "session_recovered", state=recovered)

    @property
    def paused(self) -> bool:
        return self.state.paused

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
    ) -> None:
        # There is no await between validation, durable commit, and publication.
        # Every future causal capability must use this same boundary under self.lock.
        for event in events:
            previous = self.events.get(event.event_id)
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
        next_state = SessionState.model_validate(
            {
                **(state or self.state).model_dump(),
                "sequence": self.state.sequence + 1,
            }
        )
        self.store.commit(events, kind, receipt, next_state)
        self.events.update({event.event_id: event for event in events})
        self.state = next_state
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
                self.changed_event(event, simulation_time_ms=event.simulation_time_ms + elapsed_ms)
                for event in self.events.values()
                if event.simulation_mode != "stopped" and elapsed_ms > 0
            ]
            if now >= self.lease_deadline:
                by_id = {event.event_id: event for event in events}
                events = [
                    self.changed_event(
                        event,
                        simulation_time_ms=by_id.get(event.event_id, event).simulation_time_ms,
                        epoch=event.epoch + 1,
                    )
                    for event in self.events.values()
                ]
                state = SessionState(
                    paused=True,
                    revision=self.state.revision + 1,
                    focus_event_id=self.state.focus_event_id,
                )
                self.commit(events, "client_lease_expired", state=state)
                self.lease_deadline = None
            elif events:
                self.commit(events, "clock_advanced")
            self.last_tick = now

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
        return EventSnapshot(
            **event.model_dump(exclude={"schema_version", "width", "height", "npcs"}),
            npcs=npcs,
            paused=self.paused,
            session_revision=self.state.revision,
            focus_event_id=self.state.focus_event_id,
            ai_status=self.ai_status,
        )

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

    async def create_event(self, command: CreateEventCommand) -> EventSnapshot:
        async with self.lock:
            fingerprint = self.request_fingerprint(
                "create_event", {"template_id": command.template_id}
            )
            receipt = self.existing_receipt(command.request_id, fingerprint)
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
            event = template.instantiate()
            events = [
                self.changed_event(previous, simulation_mode="background", epoch=previous.epoch + 1)
                for previous in self.events.values()
                if previous.simulation_mode == "foreground"
            ]
            state = SessionState(
                paused=self.paused,
                revision=self.state.revision + 1,
                focus_event_id=event.event_id,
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
                events.append(
                    self.changed_event(event, simulation_mode=mode, epoch=event.epoch + 1)
                )
        state = SessionState(
            paused=self.paused,
            revision=self.state.revision + 1,
            focus_event_id=event_id,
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
            )
            events = self.invalidate_events() if command.paused != self.paused else []
            self.commit(
                events,
                "session_paused" if command.paused else "session_resumed",
                state=state,
                receipt=RequestReceipt(command.request_id, fingerprint, None),
            )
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
            )
            self.commit(self.invalidate_events(), "session_shutdown", state=state)
            self.lease_deadline = None
            self.last_tick = self.clock()
            return {"saved": True}

    async def heartbeat(self) -> dict[str, bool]:
        # Check an already expired lease before renewing it. A late reconnection
        # must never retroactively authorize its offline interval.
        await self.tick()
        async with self.lock:
            self.ensure_open()
            if not self.paused:
                self.lease_deadline = self.clock() + self.heartbeat_timeout_seconds
            return {"alive": True}

    async def intervene(self, event_id: str, command: InterventionCommand) -> InterventionResponse:
        async with self.lock:
            fingerprint = self.request_fingerprint(
                "intervene", {"event_id": event_id, "text": command.text}
            )
            receipt = self.existing_receipt(command.request_id, fingerprint)
            if receipt is None:
                self.ensure_open()
                if event_id not in self.events:
                    raise SessionError(404, "事件不存在。")
                self.commit(
                    [],
                    "intervention_unavailable",
                    receipt=RequestReceipt(command.request_id, fingerprint, event_id),
                )
            return InterventionResponse(
                request_id=command.request_id,
                message="管理员规划与因果执行尚未实现；此请求没有改变世界。",
            )

    def list_events(self) -> list[dict[str, str | int | bool]]:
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
            }
            for event in self.events.values()
        ]
