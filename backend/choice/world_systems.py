"""Compose pure capability deltas before the session's one durable commit."""

from choice.admin import AdminPlan
from choice.cognition import OBSERVATION_RADIUS, distance
from choice.delivery_execution import advance as advance_deliveries
from choice.delivery_execution import cancel as cancel_deliveries
from choice.delivery_execution import reserve
from choice.life import LifeSystem
from choice.life_types import LifeDelta, LifeInterval, TransitionWeatherStep
from choice.models import DeliveryState, EventState, InterventionState, Prop, SupplySource
from choice.social_runtime import advance_social, apply_social, social_system
from choice.social_types import SeatPurpose
from choice.traffic import TrafficSystem
from choice.traffic_types import MotionSpan, TrafficAdvance
from choice.values import FactProposal
from choice.world import (
    advance_world,
    apply_fact_proposal,
    execute_choice,
    replace_event,
    replace_npc,
)


def apply_life(event: EventState, delta: LifeDelta) -> EventState:
    candidate = event
    props = {prop.id: prop for prop in candidate.props}
    for consumption in delta.inventory_consumptions:
        prop = props.get(consumption.prop_id)
        if (
            prop is None
            or prop.version != consumption.expected_version
            or prop.inventory.get(consumption.item, 0) != consumption.expected_quantity
            or consumption.fact_id not in {fact.id for fact in delta.facts}
        ):
            raise ValueError("饮用或照料所需的真实库存已变化，本次提议不能产生部分效果。")
        props[prop.id] = Prop.model_validate(
            {
                **prop.model_dump(),
                "version": prop.version + 1,
                "inventory": {
                    **prop.inventory,
                    consumption.item: consumption.expected_quantity - consumption.quantity,
                },
            }
        )
    if delta.inventory_consumptions:
        candidate = replace_event(candidate, props=list(props.values()))
    for fact in delta.facts:
        candidate = apply_fact_proposal(candidate, fact)
    if not set(delta.needs_updates) <= {npc.id for npc in event.npcs}:
        raise ValueError("生活需要更新只能对应本事件的实际人物。")
    npcs = []
    for npc in candidate.npcs:
        needs = dict(npc.needs)
        for kind, value in delta.needs_updates.get(npc.id, {}).items():
            needs[kind] = value
        activity = npc.activity
        physical = (
            npc.intent is not None
            and npc.intent.kind == "use"
            and any(
                prop.id == npc.intent.target_id and npc.id in prop.occupants
                for prop in candidate.props
            )
        )
        if physical and npc.intent is not None:
            if npc.intent.purpose == "rest" and any(
                item.npc_id == npc.id and item.status == "active"
                for item in delta.state.rest_actions
            ):
                activity = "正在休息"
            elif npc.intent.purpose == "watering" and any(
                item.npc_id == npc.id and item.status == "active"
                for item in delta.state.care_actions
            ):
                activity = "正在照料植物"
        npcs.append(
            replace_npc(npc, needs=needs, activity=activity)
            if (needs, activity) != (npc.needs, npc.activity)
            else npc
        )
    candidate = replace_event(
        candidate,
        life=delta.state,
        npcs=npcs,
    )
    for release in delta.seat_releases:
        claim = next(
            (
                item
                for item in candidate.social.seat_claims
                if item.id == release.occupancy_claim_id
            ),
            None,
        )
        if (
            claim is None
            or claim.npc_id != release.npc_id
            or claim.resource_id != release.facility_id
        ):
            raise ValueError("生活过程只能释放同一分配器授予本人的实际占位。")
        if claim.status in {"using", "queued"}:
            candidate = apply_social(
                candidate,
                social_system(candidate).release_seat(
                    candidate,
                    release.npc_id,
                    release.facility_id,
                    at_ms=release.time_ms,
                    reason=release.reason,
                    voluntary=release.voluntary,
                ),
            )
    return candidate


def initialize_systems(event: EventState) -> EventState:
    if event.life_config is not None and event.life is None:
        event = apply_life(event, LifeSystem(event.life_config).initialize(event))
    if event.social.policy is not None:
        event = apply_social(event, social_system(event).initialize(event))
    return event


def start_granted_life(event: EventState) -> EventState:
    """Execute an existing queued choice only when its real seat is granted."""
    if event.life_config is None or event.life is None:
        return event
    system = LifeSystem(event.life_config)
    candidate = event
    for claim in event.social.seat_claims:
        if (
            claim.status != "using"
            or claim.purpose not in {"rest", "watering"}
            or claim.started_at_ms != event.simulation_time_ms
        ):
            continue
        assert candidate.life is not None
        actions = (
            candidate.life.rest_actions if claim.purpose == "rest" else candidate.life.care_actions
        )
        if any(action.occupancy_claim_id == claim.id for action in actions):
            continue
        try:
            delta = (
                system.start_rest(candidate, candidate.life, claim)
                if claim.purpose == "rest"
                else system.start_care(candidate, candidate.life, claim)
            )
            candidate = apply_life(candidate, delta)
        except ValueError:
            # An earlier autonomous request cannot consume vanished resources
            # or retain a seat for a physical process that could not start.
            candidate = apply_social(
                candidate,
                social_system(candidate).release_seat(
                    candidate,
                    claim.npc_id,
                    claim.resource_id,
                    reason="原申请获座时执行所需的实际条件已变化，本次过程未开始。",
                    voluntary=False,
                ),
            )
    return candidate


def linear_spans(before: EventState, after: EventState) -> list[MotionSpan]:
    """Use the already executed linear move, including its actual arrival boundary."""
    result: list[MotionSpan] = []
    duration = after.simulation_time_ms - before.simulation_time_ms
    if duration <= 0:
        return result
    updated = {npc.id: npc for npc in after.npcs}
    for npc in before.npcs:
        end = updated[npc.id]
        intent = npc.intent
        moving_ms = (
            min(duration, intent.duration_ms - intent.elapsed_ms)
            if intent is not None and intent.kind == "move" and intent.status == "active"
            else 0
        )
        split = before.simulation_time_ms + moving_ms
        if moving_ms:
            result.append(
                MotionSpan(
                    actor_id=npc.id,
                    actor_kind="npc",
                    started_at_ms=before.simulation_time_ms,
                    ended_at_ms=split,
                    start_x=npc.x,
                    start_y=npc.y,
                    end_x=end.x,
                    end_y=end.y,
                    moving=True,
                )
            )
        if split < after.simulation_time_ms:
            result.append(
                MotionSpan(
                    actor_id=npc.id,
                    actor_kind="npc",
                    started_at_ms=split,
                    ended_at_ms=after.simulation_time_ms,
                    start_x=end.x,
                    start_y=end.y,
                    end_x=end.x,
                    end_y=end.y,
                    moving=False,
                )
            )
    return result


def advance_life(
    before: EventState, candidate: EventState, motions: list[MotionSpan]
) -> EventState:
    if candidate.life_config is None or candidate.life is None:
        return candidate
    system = LifeSystem(candidate.life_config)
    updated = apply_life(
        candidate,
        system.advance(
            candidate,
            candidate.life,
            LifeInterval(
                event_id=candidate.event_id,
                epoch=candidate.epoch,
                started_at_ms=before.simulation_time_ms,
                ended_at_ms=candidate.simulation_time_ms,
                activity_spans=system.decorate_activities(
                    before,
                    before.life or candidate.life,
                    system.activity_spans(motions),
                    before.social.seat_claims,
                ),
            ),
        ),
    )
    return refresh_interventions(updated)


def hold_life(candidate: EventState, elapsed_ms: int) -> EventState:
    if candidate.traffic is not None:
        candidate = replace_event(
            candidate,
            traffic=TrafficSystem(candidate.traffic.definition).hold(candidate.traffic, elapsed_ms),
        )
    candidate = apply_social(candidate, social_system(candidate).hold(candidate, elapsed_ms))
    if candidate.life_config is None or candidate.life is None:
        return candidate
    return apply_life(
        candidate,
        LifeSystem(candidate.life_config).hold(
            candidate,
            candidate.life,
            elapsed_ms,
        ),
    )


def life_public(event: EventState) -> dict[str, object] | None:
    if event.life_config is None or event.life is None:
        return None
    return LifeSystem(event.life_config).public_view(event.life).model_dump(mode="json")


def admit_plan(event: EventState, plan: AdminPlan) -> EventState:
    if any(not event.supports(step.kind) for step in plan.steps):
        raise ValueError("整份计划含此事件未启用的实际能力。")
    social_system(event).preflight(event, plan.steps)
    weather_steps = [step for step in plan.steps if isinstance(step, TransitionWeatherStep)]
    if weather_steps:
        if (
            not event.supports("transition_weather")
            or event.life_config is None
            or event.life is None
        ):
            raise ValueError("本事件未启用有来源的天气过渡。")
        if len(weather_steps) != 1:
            raise ValueError("整份计划不能安排重叠的天气过程。")
        LifeSystem(event.life_config).validate_weather_step(event, event.life, weather_steps[0])
    candidate = reserve(event, plan)
    if candidate.traffic is not None:
        traffic = candidate.traffic
        system = TrafficSystem(traffic.definition)
        for delivery in candidate.deliveries:
            if delivery.request_id == plan.request_id:
                source = next(
                    item for item in candidate.supply_sources if item.id == delivery.source_id
                )
                traffic = system.request(
                    traffic,
                    actor_id=delivery.id,
                    actor_kind="delivery",
                    source_id=source.id,
                    destination_id=delivery.destination_id,
                    ready_at_ms=delivery.departed_at_ms,
                    speed=source.speed_pixels_per_second,
                )
        candidate = replace_event(candidate, traffic=traffic)
    if weather_steps and candidate.life_config is not None and candidate.life is not None:
        candidate = apply_life(
            candidate,
            LifeSystem(candidate.life_config).admit_weather(
                candidate,
                candidate.life,
                weather_steps[0],
                request_id=plan.request_id,
            ),
        )
    candidate = apply_social(candidate, social_system(candidate).admit(candidate, plan))
    return candidate


def can_cancel_intervention(event: EventState, row: InterventionState) -> bool:
    if event.outcome == "failure" or event.simulation_mode == "stopped" or row.cancel_requested:
        return False
    if row.status in {"rejected", "unavailable", "cancelled"}:
        return False
    if row.status in {"queued", "planning"}:
        return True
    if any(
        item.request_id == row.request_id and item.status == "in_transit"
        for item in event.deliveries
    ):
        return True
    transition = event.life.transition if event.life is not None else None
    if (
        transition is not None
        and transition.request_id == row.request_id
        and transition.status == "scheduled"
    ):
        return True
    for notice in event.social.notices:
        if (
            notice.request_id != row.request_id
            or notice.kind == "cancellation"
            or notice.cancel_requested
        ):
            continue
        if notice.status == "in_transit":
            return True
        if notice.status != "posted":
            continue
        invitation = next(
            (item for item in event.social.invitations if item.id == notice.subject_id), None
        )
        if invitation is not None and invitation.status in {"publishing", "open", "active"}:
            return True
        discussion = next(
            (item for item in event.social.discussions if item.id == notice.subject_id), None
        )
        if discussion is not None and discussion.status in {
            "publishing",
            "nominating",
            "voting",
            "awaiting_authorization",
        }:
            return True
    return False


def refresh_interventions(event: EventState) -> EventState:
    rows = []
    for row in event.interventions:
        if row.status != "executing":
            rows.append(row)
            continue
        completed = sum(
            item.status == "delivered"
            for item in event.deliveries
            if item.request_id == row.request_id
        )
        transition = event.life.transition if event.life is not None else None
        completed += int(
            transition is not None
            and transition.request_id == row.request_id
            and transition.status == "completed"
        )
        completed += sum(
            notice.status == "posted"
            for notice in event.social.notices
            if notice.request_id == row.request_id and notice.kind != "cancellation"
        )
        ongoing = (
            any(
                item.request_id == row.request_id and item.status == "in_transit"
                for item in event.deliveries
            )
            or any(
                item.request_id == row.request_id and item.status == "in_transit"
                for item in event.social.notices
            )
            or (
                transition is not None
                and transition.request_id == row.request_id
                and transition.status in {"scheduled", "active"}
            )
        )
        message = row.message
        if row.cancel_requested and not ongoing:
            retraction_delivered = any(
                notice.request_id == row.request_id
                and notice.kind == "cancellation"
                and notice.status == "posted"
                for notice in event.social.notices
            )
            message = (
                "撤回公告已送达；尚未履行的机会已撤回，已经发生的事实保留。"
                if retraction_delivered
                else "未发生的步骤已取消；已经发生的事实保留。"
            )
        rows.append(
            InterventionState.model_validate(
                {
                    **row.model_dump(),
                    "completed_steps": completed,
                    "message": message,
                    "status": ("executing" if ongoing else "cancelled")
                    if row.cancel_requested
                    else ("completed" if completed == row.total_steps else row.status),
                }
            )
        )
    return replace_event(event, interventions=rows) if rows != event.interventions else event


def cancel_plan(event: EventState, request_id: str) -> EventState:
    candidate = cancel_deliveries(event, request_id)
    transition = candidate.life.transition if candidate.life is not None else None
    weather_continues = (
        transition is not None
        and transition.request_id == request_id
        and transition.status == "active"
    )
    weather_cancelled = (
        transition is not None
        and transition.request_id == request_id
        and transition.status == "scheduled"
    )
    if (
        (weather_cancelled or weather_continues)
        and candidate.life_config is not None
        and candidate.life is not None
    ):
        candidate = apply_life(
            candidate,
            LifeSystem(candidate.life_config).cancel_weather(candidate, candidate.life, request_id),
        )
    delta = social_system(candidate).cancel(candidate, request_id)
    candidate = apply_social(candidate, delta)
    if delta is not None or weather_cancelled or weather_continues:
        candidate = replace_event(
            candidate,
            interventions=[
                row.model_copy(
                    update={
                        "cancel_requested": True,
                        "status": "executing",
                        "message": (
                            "尚未开始的步骤已取消；已开始的自然天气继续到原定合法终点，已有事实保留。"
                            if weather_continues
                            else "撤回尚未发生的机会；需要送达的撤回公告正在运输，已有事实保留。"
                            if delta is not None
                            else "尚未开始的天气安排已取消，当前天气与已有事实保留。"
                        ),
                    }
                )
                if row.request_id == request_id
                else row
                for row in candidate.interventions
            ],
        )
    if candidate.traffic is not None:
        traffic = candidate.traffic
        system = TrafficSystem(traffic.definition)
        cancelled_ids = {
            item.id
            for item in candidate.deliveries
            if item.status == "cancelled" and not item.picked_up
        } | {
            item.id
            for item in candidate.social.notices
            if item.status == "cancelled" and not item.picked_up
        }
        for identity in cancelled_ids:
            traffic = system.discard_unstarted(traffic, identity)
        candidate = replace_event(candidate, traffic=traffic)
    return refresh_interventions(candidate)


def listeners_at(
    event: EventState, spans: list[MotionSpan], at: int, x: float, y: float
) -> list[str]:
    positions = {npc.id: (npc.x, npc.y) for npc in event.npcs}
    for span in spans:
        if span.actor_kind != "npc" or not span.started_at_ms <= at <= span.ended_at_ms:
            continue
        fraction = (at - span.started_at_ms) / (span.ended_at_ms - span.started_at_ms)
        positions[span.actor_id] = (
            span.start_x + (span.end_x - span.start_x) * fraction,
            span.start_y + (span.end_y - span.start_y) * fraction,
        )
    return [
        identity
        for identity, (px, py) in positions.items()
        if distance(px, py, x, y) <= OBSERVATION_RADIUS
    ]


def execute_runtime_choice(event: EventState, npc_id: str, option: str) -> EventState:
    system = social_system(event)
    if event.supports("social_choice") and option in {
        item.id for item in system.choices(event, npc_id).actions
    }:
        return apply_social(event, system.execute(event, npc_id, option))
    event = start_granted_life(advance_social(event))
    if event.life_config is not None and event.life is not None:
        life = LifeSystem(event.life_config)
        choices = {item.code for item in life.choices(event, event.life, npc_id).actions}
        if option in choices and not option.startswith("move:"):
            kind, _, target = option.partition(":")
            if kind in {"rest", "water_plant"}:
                purpose: SeatPurpose
                if kind == "rest":
                    life.validate_rest_request(event, event.life, npc_id, target)
                    purpose = "rest"
                else:
                    definition = life.validate_care_request(event, event.life, npc_id, target)
                    target, purpose = definition.facility_id, "watering"
                candidate = apply_social(
                    event, system.request_seat(event, npc_id, target, purpose=purpose)
                )
                claim = next(
                    item
                    for item in candidate.social.seat_claims
                    if item.npc_id == npc_id and item.status in {"using", "queued"}
                )
                if claim.status == "using":
                    assert candidate.life is not None
                    return apply_life(
                        candidate,
                        life.start_rest(candidate, candidate.life, claim)
                        if purpose == "rest"
                        else life.start_care(candidate, candidate.life, claim),
                    )
                return candidate
            return apply_life(event, life.execute(event, event.life, npc_id, option))
    candidate = execute_choice(event, npc_id, option)
    candidate = apply_social(candidate, social_system(candidate).reconcile(candidate))
    if candidate.life_config is not None and candidate.life is not None:
        candidate = apply_life(
            candidate, LifeSystem(candidate.life_config).reconcile(candidate, candidate.life)
        )
    return candidate


def advance_physics(
    before: EventState, candidate: EventState, elapsed_ms: int
) -> tuple[EventState, list[MotionSpan]]:
    if candidate.traffic is None:
        updated = advance_deliveries(advance_world(candidate, elapsed_ms))
        return updated, linear_spans(before, updated)
    advanced = TrafficSystem(candidate.traffic.definition).advance(
        candidate.traffic, candidate.simulation_time_ms
    )
    positions = {item.actor_id: item for item in advanced.positions if item.actor_kind == "npc"}
    motions = list(advanced.spans)
    for npc in before.npcs:
        if npc.id not in positions:
            motions.append(
                MotionSpan(
                    actor_id=npc.id,
                    actor_kind="npc",
                    started_at_ms=before.simulation_time_ms,
                    ended_at_ms=candidate.simulation_time_ms,
                    start_x=npc.x,
                    start_y=npc.y,
                    end_x=npc.x,
                    end_y=npc.y,
                    moving=False,
                )
            )
    npcs = []
    for npc in candidate.npcs:
        position = positions.get(npc.id)
        if position is None:
            npcs.append(npc)
            continue
        intent = npc.intent
        changes: dict[str, object] = {"x": position.x, "y": position.y}
        if (
            intent is not None
            and intent.kind == "move"
            and position.status in {"arrived", "stopped"}
        ):
            changes["intent"] = intent.model_copy(update={"status": "completed"})
            changes["activity"] = "已到达目的地" if position.status == "arrived" else "已在路点停下"
        npcs.append(replace_npc(npc, **changes))
    candidate = replace_event(candidate, traffic=advanced.state, npcs=npcs)
    pending_facts: list[FactProposal] = []
    for arrival in advanced.arrivals:
        if arrival.actor_kind != "npc":
            continue
        npc = next(item for item in candidate.npcs if item.id == arrival.actor_id)
        position = next(item for item in advanced.positions if item.actor_id == npc.id)
        pending_facts.append(
            FactProposal(
                id=f"{candidate.event_id}:arrival:{npc.id.rsplit(':', 1)[-1]}:{arrival.at_ms}",
                kind="arrival",
                text=f"{npc.name}{npc.activity}。",
                source=npc.id,
                actor_ids=[npc.id],
                x=position.x,
                y=position.y,
                listener_ids=listeners_at(before, motions, arrival.at_ms, position.x, position.y),
                time_ms=arrival.at_ms,
            )
        )
    candidate, shipping_facts = advance_routed_deliveries(candidate, advanced, before, motions)
    for fact in sorted([*pending_facts, *shipping_facts], key=lambda item: item.time_ms or 0):
        candidate = apply_fact_proposal(candidate, fact)
    return refresh_interventions(candidate), motions


def advance_routed_deliveries(
    event: EventState, advanced: TrafficAdvance, before: EventState, motions: list[MotionSpan]
) -> tuple[EventState, list[FactProposal]]:
    sources = {source.id: source for source in event.supply_sources}
    props = {prop.id: prop for prop in event.props}
    positions = {position.actor_id: position for position in advanced.positions}
    journeys = {journey.actor_id: journey for journey in advanced.state.journeys}
    deliveries = []
    facts = []
    nouns = {"tea": "茶", "bench": "长椅", "water": "水", "watering_can": "浇水壶"}
    for delivery in event.deliveries:
        position = positions.get(delivery.id)
        if delivery.status != "in_transit" or position is None:
            deliveries.append(delivery)
            continue
        source, target = sources[delivery.source_id], props[delivery.destination_id]
        changes: dict[str, object] = {"x": position.x, "y": position.y}
        boundaries = []
        if not delivery.picked_up and position.picked_up:
            inventory = dict(source.inventory)
            reserved = dict(source.reserved)
            if (
                min(inventory.get(delivery.item_kind, 0), reserved.get(delivery.item_kind, 0))
                < delivery.quantity
            ):
                raise ValueError("共同通路配送缺少已预留的真实库存。")
            inventory[delivery.item_kind] -= delivery.quantity
            reserved[delivery.item_kind] -= delivery.quantity
            sources[source.id] = SupplySource.model_validate(
                {**source.model_dump(), "inventory": inventory, "reserved": reserved}
            )
            changes["picked_up"] = True
            boundaries.append(
                (
                    "delivery_departure",
                    source.x,
                    source.y,
                    journeys[delivery.id].ready_at_ms,
                    f"{source.name}送出{delivery.quantity}份{nouns[delivery.item_kind]}。",
                )
            )
        if position.status == "arrived":
            at = position.arrived_at_ms
            assert at is not None
            changes.update(status="delivered", arrival_at_ms=at)
            prop_changes: dict[str, object] = {"version": target.version + 1}
            if delivery.item_kind == "bench":
                prop_changes["capacity"] = target.capacity + delivery.quantity
            else:
                prop_changes["inventory"] = {
                    **target.inventory,
                    delivery.item_kind: target.inventory.get(delivery.item_kind, 0)
                    + delivery.quantity,
                }
            props[target.id] = Prop.model_validate({**target.model_dump(), **prop_changes})
            boundaries.append(
                (
                    "delivery_arrival",
                    target.x,
                    target.y,
                    at,
                    f"来自{source.name}的{delivery.quantity}份{nouns[delivery.item_kind]}已送达{target.name}。",
                )
            )
        deliveries.append(DeliveryState.model_validate({**delivery.model_dump(), **changes}))
        for kind, x, y, at, text in boundaries:
            facts.append(
                FactProposal(
                    id=f"{delivery.id}:{kind}",
                    kind=kind,
                    text=text,
                    source=source.id,
                    x=x,
                    y=y,
                    listener_ids=listeners_at(before, motions, at, x, y),
                    time_ms=at,
                )
            )
    return replace_event(
        event,
        deliveries=deliveries,
        props=list(props.values()),
        supply_sources=list(sources.values()),
    ), facts
