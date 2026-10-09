"""Pure delivery candidates; the authoritative session performs every commit."""

from collections import Counter
from math import ceil, hypot, isfinite
from uuid import uuid4

from choice.admin import AdminPlan, DeliveryStep
from choice.models import (
    DeliveryState,
    DeliveryStepState,
    EventState,
    InterventionState,
    Prop,
    SupplySource,
)
from choice.world import observed_fact, replace_event


def _request(event: EventState, request_id: str) -> InterventionState:
    request = next((item for item in event.interventions if item.request_id == request_id), None)
    if request is None:
        raise ValueError("找不到本事件中的管理员请求。")
    return request


def reserve(event: EventState, plan: AdminPlan) -> EventState:
    """Preflight the entire plan, then reserve all stock as one candidate."""
    if (
        (plan.event_id, plan.epoch) != (event.event_id, event.epoch)
        or event.outcome == "failure"
        or event.simulation_mode == "stopped"
    ):
        raise ValueError("配送计划对应的事件生命周期已失效。")
    request = _request(event, plan.request_id)
    if request.status not in {"queued", "planning"} or request.cancel_requested:
        raise ValueError("该管理员请求已经执行、终结或取消。")
    if (request.epoch, request.fact_version) != (plan.epoch, plan.fact_version):
        raise ValueError("配送提议与原请求的事实版本不一致。")
    # Dialogue can change the global facts without changing logistics. Validate
    # every live dependency below instead of expiring an otherwise legal plan.
    sources = {item.id: item for item in event.supply_sources}
    props = {item.id: item for item in event.props}
    if len(sources) != len(event.supply_sources) or sources.keys() & props.keys():
        raise ValueError("配送供给点身份不唯一。")
    needed: Counter[tuple[str, str]] = Counter()
    receiving: Counter[tuple[str, str]] = Counter()
    for delivery in event.deliveries:
        if delivery.status == "in_transit":
            receiving[delivery.destination_id, delivery.item_kind] += delivery.quantity
    deliveries: list[DeliveryState] = []
    for index, step in enumerate(plan.steps):
        if not isinstance(step, DeliveryStep):
            continue
        source, target = sources.get(step.source_id), props.get(step.destination_id)
        if source is None or target is None:
            raise ValueError("配送必须有本事件中的供给来源和目的设施。")
        if not all(
            identity.startswith(event.event_id + ":") for identity in (source.id, target.id)
        ):
            raise ValueError("配送不能引用其他事件。")
        if source.x > event.width or source.y > event.height:
            raise ValueError("配送来源超出场景范围。")
        needed[source.id, step.item_kind] += step.quantity
        available = source.inventory.get(step.item_kind, 0) - source.reserved.get(step.item_kind, 0)
        if needed[source.id, step.item_kind] > available:
            raise ValueError("整份配送计划超过供给来源的可用库存。")
        receiving[target.id, step.item_kind] += step.quantity
        current = (
            target.capacity
            if step.item_kind == "bench"
            else target.inventory.get(step.item_kind, 0)
        )
        if current + receiving[target.id, step.item_kind] > 1000:
            raise ValueError("整份配送计划超过目的设施的容纳范围。")
        travel_ms = (
            hypot(target.x - source.x, target.y - source.y) / source.speed_pixels_per_second * 1000
        )
        if not isfinite(travel_ms):
            raise ValueError("配送路线的耗时超出支持范围。")
        departed = event.simulation_time_ms + source.dispatch_delay_ms
        deliveries.append(
            DeliveryState(
                id=f"{event.event_id}:{uuid4().hex}",
                request_id=plan.request_id,
                source_id=source.id,
                destination_id=target.id,
                item_kind=step.item_kind,
                quantity=step.quantity,
                x=source.x,
                y=source.y,
                origin_x=source.x,
                origin_y=source.y,
                target_x=target.x,
                target_y=target.y,
                departed_at_ms=departed,
                arrival_at_ms=departed + ceil(travel_ms),
                step_index=index,
            )
        )
    # No caller-visible mutation occurs before all steps, routes and bounds pass.
    supplies = []
    for source in event.supply_sources:
        reserved = dict(source.reserved)
        for kind in ("tea", "bench", "water", "watering_can"):
            quantity = needed[source.id, kind]
            if quantity:
                reserved[kind] = reserved.get(kind, 0) + quantity
        supplies.append(SupplySource.model_validate({**source.model_dump(), "reserved": reserved}))
    request = InterventionState.model_validate(
        {
            **request.model_dump(),
            "status": "executing",
            "message": plan.reason,
            "steps": [
                DeliveryStepState.model_validate(step.model_dump())
                if isinstance(step, DeliveryStep)
                else step
                for step in plan.steps
            ],
            "total_steps": len(plan.steps),
            "completed_steps": 0,
        }
    )
    return replace_event(
        event,
        supply_sources=supplies,
        deliveries=[*event.deliveries, *deliveries],
        interventions=[
            request if item.request_id == plan.request_id else item for item in event.interventions
        ],
        fact_version=event.fact_version + bool(needed),
    )


def advance(event: EventState) -> EventState:
    """Advance existing shipments, preserving the facts of prior departures."""
    if event.outcome == "failure" or event.simulation_mode == "stopped":
        return event
    sources = {source.id: source for source in event.supply_sources}
    props = {prop.id: prop for prop in event.props}
    deliveries = list(event.deliveries)
    facts: list[tuple[str, str, str, float, float]] = []
    for index, delivery in enumerate(deliveries):
        if delivery.status != "in_transit" or event.simulation_time_ms < delivery.departed_at_ms:
            continue
        source = sources.get(delivery.source_id)
        target = props.get(delivery.destination_id)
        if source is None or target is None:
            raise ValueError("配送过程缺少有效的来源或目的设施。")
        if not delivery.picked_up:
            remaining = source.inventory.get(delivery.item_kind, 0)
            reserved = source.reserved.get(delivery.item_kind, 0)
            if min(remaining, reserved) < delivery.quantity:
                raise ValueError("配送预留库存已经失效，不能凭空出货。")
            source = SupplySource.model_validate(
                {
                    **source.model_dump(),
                    "inventory": {
                        **source.inventory,
                        delivery.item_kind: remaining - delivery.quantity,
                    },
                    "reserved": {
                        **source.reserved,
                        delivery.item_kind: reserved - delivery.quantity,
                    },
                }
            )
            sources[source.id] = source
            delivery = DeliveryState.model_validate({**delivery.model_dump(), "picked_up": True})
            noun = {"tea": "茶", "bench": "长椅", "water": "水", "watering_can": "浇水壶"}[
                delivery.item_kind
            ]
            facts.append(
                (
                    "delivery_departure",
                    f"{source.name}向{target.name}送出{delivery.quantity}份{noun}。",
                    source.id,
                    source.x,
                    source.y,
                )
            )
        duration = delivery.arrival_at_ms - delivery.departed_at_ms - delivery.held_ms
        fraction = (
            min(
                1.0,
                (event.simulation_time_ms - delivery.departed_at_ms - delivery.held_ms) / duration,
            )
            if duration
            else 1.0
        )
        arrived = event.simulation_time_ms >= delivery.arrival_at_ms
        delivery = DeliveryState.model_validate(
            {
                **delivery.model_dump(),
                "x": delivery.origin_x + (delivery.target_x - delivery.origin_x) * fraction,
                "y": delivery.origin_y + (delivery.target_y - delivery.origin_y) * fraction,
                "status": "delivered" if arrived else "in_transit",
            }
        )
        deliveries[index] = delivery
        if arrived:
            changes: dict[str, object] = {"version": target.version + 1}
            if delivery.item_kind != "bench":
                changes["inventory"] = {
                    **target.inventory,
                    delivery.item_kind: target.inventory.get(delivery.item_kind, 0)
                    + delivery.quantity,
                }
            else:
                changes["capacity"] = target.capacity + delivery.quantity
            target = Prop.model_validate({**target.model_dump(), **changes})
            props[target.id] = target
            noun = {"tea": "茶", "bench": "长椅", "water": "水", "watering_can": "浇水壶"}[
                delivery.item_kind
            ]
            facts.append(
                (
                    "delivery_arrival",
                    f"来自{source.name}的{delivery.quantity}份{noun}已送达{target.name}，人物可以自行选择是否使用。",
                    source.id,
                    target.x,
                    target.y,
                )
            )
    requests = []
    for request in event.interventions:
        own = [delivery for delivery in deliveries if delivery.request_id == request.request_id]
        if request.status != "executing" or not own:
            requests.append(request)
            continue
        completed = sum(delivery.status == "delivered" for delivery in own)
        terminal = len(own) == request.total_steps and all(
            delivery.status != "in_transit" for delivery in own
        )
        status: str = request.status
        message = request.message
        if terminal:
            cancelled = any(delivery.status == "cancelled" for delivery in own)
            status = "cancelled" if cancelled else "completed"
            message = (
                "未出货部分已取消；已经发生的配送事实保留。"
                if cancelled
                else "配送已完成，是否使用由人物自行决定。"
            )
        requests.append(
            InterventionState.model_validate(
                {
                    **request.model_dump(),
                    "completed_steps": completed,
                    "status": status,
                    "message": message,
                }
            )
        )
    supplies = list(sources.values())
    facilities = list(props.values())
    if (deliveries, requests, supplies, facilities) == (
        event.deliveries,
        event.interventions,
        event.supply_sources,
        event.props,
    ):
        return event
    candidate = replace_event(
        event,
        deliveries=deliveries,
        interventions=requests,
        supply_sources=supplies,
        props=facilities,
    )
    for kind, text, source_id, x, y in facts:
        candidate = observed_fact(
            candidate, kind=kind, text=text, source=source_id, actor_ids=[], x=x, y=y
        )
    return candidate


def cancel(event: EventState, request_id: str) -> EventState:
    request = _request(event, request_id)
    if request.status in {"completed", "cancelled", "rejected", "unavailable"}:
        return event
    # Bring already-due departures into the candidate before deciding what is unshipped.
    if event.traffic is None:
        event = advance(event)
    request = _request(event, request_id)
    if request.status == "completed":
        return event
    sources = {source.id: source for source in event.supply_sources}
    deliveries = list(event.deliveries)
    for index, delivery in enumerate(deliveries):
        if (
            delivery.request_id != request_id
            or delivery.status != "in_transit"
            or delivery.picked_up
        ):
            continue
        source = sources.get(delivery.source_id)
        if source is None or source.reserved.get(delivery.item_kind, 0) < delivery.quantity:
            raise ValueError("尚未出货的配送缺少有效预留库存。")
        sources[source.id] = SupplySource.model_validate(
            {
                **source.model_dump(),
                "reserved": {
                    **source.reserved,
                    delivery.item_kind: source.reserved[delivery.item_kind] - delivery.quantity,
                },
            }
        )
        deliveries[index] = DeliveryState.model_validate(
            {**delivery.model_dump(), "status": "cancelled"}
        )
    own = [delivery for delivery in deliveries if delivery.request_id == request_id]
    continuing = any(delivery.status == "in_transit" for delivery in own)
    updated = InterventionState.model_validate(
        {
            **request.model_dump(),
            "cancel_requested": True,
            "completed_steps": sum(delivery.status == "delivered" for delivery in own),
            "status": "executing" if continuing else "cancelled",
            "message": "尚未出货部分已取消；已出货配送继续，已经发生的事实保留。"
            if continuing
            else "尚未出货部分已取消；已经发生的配送事实保留。",
        }
    )
    supplies = list(sources.values())
    if updated == request and deliveries == event.deliveries and supplies == event.supply_sources:
        return event
    return replace_event(
        event,
        supply_sources=supplies,
        deliveries=deliveries,
        interventions=[
            updated if item.request_id == request_id else item for item in event.interventions
        ],
        fact_version=event.fact_version + int(supplies != event.supply_sources),
    )


def reject(event: EventState, request_id: str, message: str) -> EventState:
    request = _request(event, request_id)
    if request.status not in {"queued", "planning"}:
        return event
    request = InterventionState.model_validate(
        {**request.model_dump(), "status": "rejected", "message": message}
    )
    return replace_event(
        event,
        interventions=[
            request if item.request_id == request_id else item for item in event.interventions
        ],
    )
