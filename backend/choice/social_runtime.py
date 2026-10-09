"""Apply social proposals through the authority's validated world boundary."""

from collections.abc import Callable

from choice.models import EventState, Intent, Prop
from choice.social import SocialSystem
from choice.social_types import CourierProgress, NoticeState, SocialDelta, SocialPolicy
from choice.traffic import TrafficSystem
from choice.world import apply_fact_proposal, replace_event, replace_npc

type WitnessesAt = Callable[[int, float, float], list[str]]


class CoreCourier:
    def __init__(self, witnesses_at: WitnessesAt | None = None) -> None:
        self.witnesses_at = witnesses_at

    def preflight(self, event: EventState, source_id: str, destination_id: str) -> None:
        if event.traffic is None:
            raise ValueError("共享公告通路尚未启用。")
        TrafficSystem(event.traffic.definition).preflight(source_id, destination_id)

    def progress(self, event: EventState, notice: NoticeState) -> CourierProgress:
        if event.traffic is None:
            raise ValueError("公告缺少已有共同通路。")
        position = TrafficSystem(event.traffic.definition).progress(event.traffic, notice.id)
        at = position.arrived_at_ms
        return CourierProgress(
            x=position.x,
            y=position.y,
            picked_up=position.picked_up,
            arrived=position.status == "arrived",
            arrived_at_ms=at,
            listener_ids=self.witnesses_at(at, position.x, position.y)
            if at is not None and self.witnesses_at is not None
            else None,
        )


def social_system(event: EventState, witnesses_at: WitnessesAt | None = None) -> SocialSystem:
    return SocialSystem(event.social.policy or SocialPolicy(), courier=CoreCourier(witnesses_at))


def apply_social(event: EventState, delta: SocialDelta | None) -> EventState:
    if delta is None:
        return event
    candidate = event
    for fact in delta.facts:
        candidate = apply_fact_proposal(candidate, fact)
    patches = {item.prop_id: item for item in delta.occupancies}
    if not set(patches) <= {prop.id for prop in candidate.props}:
        raise ValueError("社会占位只能更新本事件真实设施。")
    props = [
        Prop.model_validate(
            {
                **prop.model_dump(),
                "occupants": patches[prop.id].occupants,
                "version": prop.version + int(prop.occupants != patches[prop.id].occupants),
            }
        )
        if prop.id in patches
        else prop
        for prop in candidate.props
    ]
    intents = {item.npc_id: item for item in delta.intents}
    if not set(intents) <= {npc.id for npc in candidate.npcs}:
        raise ValueError("社会物理意图只能更新实际人物。")
    npcs = []
    for npc in candidate.npcs:
        patch = intents.get(npc.id)
        if patch is not None:
            npc = replace_npc(
                npc,
                intent=Intent.model_validate(patch.model_dump(exclude={"npc_id"})),
                activity="自主使用公共设施" if patch.kind == "use" else "自主等候",
            )
        npcs.append(npc)
    traffic = candidate.traffic
    if delta.courier_requests:
        if traffic is None:
            raise ValueError("公告不能绕过未启用的共同通路。")
        system = TrafficSystem(traffic.definition)
        for request in delta.courier_requests:
            traffic = system.request(
                traffic,
                actor_id=request.notice_id,
                actor_kind="notice",
                source_id=request.source_id,
                destination_id=request.destination_id,
                ready_at_ms=request.departed_at_ms,
                speed=request.speed,
            )
    return replace_event(candidate, social=delta.state, props=props, npcs=npcs, traffic=traffic)


def advance_social(event: EventState, witnesses_at: WitnessesAt | None = None) -> EventState:
    return apply_social(event, social_system(event, witnesses_at).advance(event))


def social_public(event: EventState) -> dict[str, object]:
    return social_system(event).public_view(event)
