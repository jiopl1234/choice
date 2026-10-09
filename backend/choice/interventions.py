"""Queued administrator proposals; only the authority commits physical delivery."""

from functools import partial
from typing import TYPE_CHECKING

from choice.admin import (
    AdminLocation,
    AdminPlan,
    AdminPlanner,
    AdminRequest,
    AdminStock,
    AdminWorldView,
)
from choice.ai import ModelResult
from choice.delivery_execution import reject
from choice.models import EventState, InterventionState, Prop, SupplySource
from choice.runtime_tasks import RuntimeTasks
from choice.scheduling import ScheduledJob, current_job
from choice.social_types import SocialAdminView
from choice.world import replace_event
from choice.world_systems import admit_plan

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
            for kind in ("tea", "bench", "water", "watering_can")
        ),
        weather=event.life_config.weather if event.life_config is not None else None,
        social=SocialAdminView(policy=event.social.policy, npc_ids=[npc.id for npc in event.npcs])
        if event.social.policy is not None
        else None,
        weather_kind=event.life.weather.kind
        if event.life is not None and event.life.weather is not None
        else None,
    )


class InterventionRuntime:
    def __init__(self, authority: "GameSession") -> None:
        self.authority = authority
        self.planner = AdminPlanner(authority.providers.llm)
        self.tasks = RuntimeTasks(authority.scheduler)
        self.ready: dict[
            tuple[str, str], tuple[AdminRequest, ModelResult[AdminPlan], ScheduledJob | None]
        ] = {}

    def invalidate(self, event_id: str) -> None:
        self.tasks.invalidate(event_id)
        for key, (_, _, job) in self.ready.items():
            if key[0] == event_id and job is not None:
                job.adopted = False
                job.status = "discarded"
                self.authority.scheduler.report(job)
        self.ready = {key: value for key, value in self.ready.items() if key[0] != event_id}

    def dispatch(self) -> None:
        session = self.authority
        if session.paused or session.state.closed:
            return
        for key, (request, result, job) in list(self.ready.items()):
            if not session.settlement.holds(request.event_id):
                self.ready.pop(key)
                adopted = self.apply(request, result)
                if job is not None:
                    job.adopted = adopted
                    job.status = "adopted" if adopted else "discarded"
                    session.scheduler.report(job)
        for event in list(session.events.values()):
            if (
                event.simulation_mode == "stopped"
                or session.settlement.holds(event.event_id)
                or not session.model_policy_ready(event)
            ):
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
                    role="administrator",
                    valid=partial(self.request_current, request),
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

    def request_current(self, request: AdminRequest) -> bool:
        session = self.authority
        event = session.events.get(request.event_id)
        return (
            not session.paused
            and not session.state.closed
            and event is not None
            and event.epoch == request.epoch
            and event.simulation_mode != "stopped"
            and any(
                row.request_id == request.request_id and row.status in {"queued", "planning"}
                for row in event.interventions
            )
        )

    async def complete(self, request: AdminRequest, result: ModelResult[AdminPlan]) -> bool | None:
        session = self.authority
        async with session.lock:
            if not session.record_model_result(
                request.event_id, "administrator", result, request.epoch
            ):
                return False
            event = session.events.get(request.event_id)
            if (
                event is None
                or session.state.closed
                or session.paused
                or event.epoch != request.epoch
                or event.simulation_mode == "stopped"
            ):
                return False
            if session.settlement.holds(request.event_id):
                self.ready[request.event_id, request.request_id] = (
                    request,
                    result,
                    current_job.get(),
                )
                return None
            return self.apply(request, result)

    def apply(self, request: AdminRequest, result: ModelResult[AdminPlan]) -> bool:
        session = self.authority
        event = session.events.get(request.event_id)
        if event is None or event.epoch != request.epoch or event.simulation_mode == "stopped":
            return False
        intervention = next(
            item for item in event.interventions if item.request_id == request.request_id
        )
        if intervention.status not in {"queued", "planning"}:
            return False
        message = "规划期间事实发生变化；请根据当前库存重新提出配送意图。"
        candidate: EventState | None = None
        if result.ok and result.payload is not None:
            try:
                candidate = admit_plan(event, result.payload)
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
        return (
            result.ok
            and result.payload is not None
            and next(
                row.status
                for row in candidate.interventions
                if row.request_id == request.request_id
            )
            != "rejected"
        )

    async def aclose(self) -> None:
        await self.tasks.aclose()
