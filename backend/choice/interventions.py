"""Queued administrator proposals; only the authority commits physical delivery."""

from functools import partial
from typing import TYPE_CHECKING
from uuid import uuid4

from choice.admin import (
    AdminLocation,
    AdminPlan,
    AdminPlanner,
    AdminRequest,
    AdminStock,
    AdminWorldView,
)
from choice.ai import ModelResult
from choice.delivery_execution import reject, reserve
from choice.models import EventState, InterventionState, Prop, SupplySource
from choice.runtime_tasks import RuntimeTasks
from choice.world import replace_event

if TYPE_CHECKING:
    from choice.session import GameSession


ALTERNATIVE = "从有库存的社区供给点向公共设施配送茶或长椅，供人物自行选择。"


def administrator_view(event: EventState) -> AdminWorldView:
    locations: list[SupplySource | Prop] = [*event.supply_sources, *event.props]
    return AdminWorldView(
        event_id=event.event_id,
        epoch=event.epoch,
        fact_version=event.fact_version,
        simulation_time_ms=event.simulation_time_ms,
        width=event.width,
        height=event.height,
        locations=tuple(
            AdminLocation(id=item.id, name=item.name, x=item.x, y=item.y) for item in locations
        ),
        stocks=tuple(
            AdminStock(
                source_id=source.id,
                item_kind=kind,
                quantity=source.inventory.get(kind, 0) - source.reserved.get(kind, 0),
            )
            for source in event.supply_sources
            for kind in ("tea", "bench")
        ),
    )


class InterventionRuntime:
    def __init__(self, authority: "GameSession") -> None:
        self.authority = authority
        self.planner = AdminPlanner(authority.providers.llm)
        self.tasks = RuntimeTasks()
        self.ready: dict[tuple[str, str], tuple[AdminRequest, ModelResult[AdminPlan]]] = {}

    def invalidate(self, event_id: str) -> None:
        self.tasks.invalidate(event_id)
        self.ready = {key: value for key, value in self.ready.items() if key[0] != event_id}

    def dispatch(self) -> None:
        session = self.authority
        if session.paused or session.state.closed:
            return
        for key, (request, result) in list(self.ready.items()):
            if not session.settlement.holds(request.event_id):
                self.ready.pop(key)
                self.apply(request, result)
        for event in list(session.events.values()):
            if event.simulation_mode == "stopped" or session.settlement.holds(event.event_id):
                continue
            if any(key.startswith(event.event_id + ":") for key in self.tasks.pending):
                continue
            for intervention in event.interventions:
                if intervention.status not in {"queued", "planning"}:
                    continue
                request = AdminRequest(
                    event_id=event.event_id,
                    epoch=event.epoch,
                    fact_version=event.fact_version,
                    request_id=intervention.request_id,
                    text=intervention.text,
                )
                view = administrator_view(event)
                if self.tasks.submit(
                    f"{event.event_id}:administrator:{request.request_id}",
                    partial(self.planner.plan, request, view),
                    partial(self.complete, request),
                ):
                    updated = InterventionState.model_validate(
                        {
                            **intervention.model_dump(),
                            "status": "planning",
                            "epoch": event.epoch,
                            "fact_version": event.fact_version,
                            "message": "管理员正在检验有来源的配送计划。",
                        }
                    )
                    session.commit(
                        [
                            replace_event(
                                event,
                                interventions=[
                                    updated if item.request_id == request.request_id else item
                                    for item in event.interventions
                                ],
                            )
                        ],
                        "intervention_planning",
                    )
                break

    async def complete(self, request: AdminRequest, result: ModelResult[AdminPlan]) -> None:
        session = self.authority
        async with session.lock:
            session.store.record_usage(uuid4().hex, request.event_id, "administrator", result)
            event = session.events.get(request.event_id)
            if (
                event is None
                or session.state.closed
                or session.paused
                or event.epoch != request.epoch
                or event.simulation_mode == "stopped"
            ):
                return
            if session.settlement.holds(request.event_id):
                self.ready[request.event_id, request.request_id] = (request, result)
                return
            self.apply(request, result)

    def apply(self, request: AdminRequest, result: ModelResult[AdminPlan]) -> None:
        session = self.authority
        event = session.events.get(request.event_id)
        if event is None or event.epoch != request.epoch or event.simulation_mode == "stopped":
            return
        intervention = next(
            item for item in event.interventions if item.request_id == request.request_id
        )
        if intervention.status not in {"queued", "planning"}:
            return
        message = "规划期间事实发生变化；请根据当前库存重新提出配送意图。"
        candidate: EventState | None = None
        if result.ok and result.payload is not None:
            try:
                candidate = reserve(event, result.payload)
            except ValueError as error:
                message = str(error)
        elif result.failure:
            message = result.failure.message
        if candidate is None:
            candidate = reject(event, request.request_id, message)
            rows = [
                InterventionState.model_validate(
                    {**item.model_dump(), "alternatives": [ALTERNATIVE]}
                )
                if item.request_id == request.request_id
                else item
                for item in candidate.interventions
            ]
            candidate = replace_event(candidate, interventions=rows)
        session.commit([candidate], "intervention_planned")

    async def aclose(self) -> None:
        await self.tasks.aclose()
