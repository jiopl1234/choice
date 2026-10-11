"""One NPC's information boundary, independent of the player's display mode."""

import math
from dataclasses import dataclass
from typing import Any

from choice.life import LifeSystem
from choice.models import EventState, NPCState, ProposalStamp, WorldFact
from choice.social import SocialSystem
from choice.social_types import SocialPolicy
from choice.traffic import TrafficSystem

OBSERVATION_RADIUS = 250.0
INTERACTION_RADIUS = 70.0


@dataclass(frozen=True)
class DecisionRequest:
    stamp: ProposalStamp
    state: dict[str, Any]
    question: str
    options: tuple[str, ...]


def distance(x: float, y: float, other_x: float, other_y: float) -> float:
    return math.hypot(x - other_x, y - other_y)


def facts_for_npc(event: EventState, npc: NPCState) -> list[WorldFact]:
    known = set(npc.known_fact_ids)
    return [fact for fact in event.facts if fact.id in known and npc.id in fact.witnesses]


def approach_destination(
    event: EventState, npc: NPCState, other: NPCState
) -> tuple[float, float, str | None] | None:
    separation = distance(npc.x, npc.y, other.x, other.y)
    if not INTERACTION_RADIUS < separation <= OBSERVATION_RADIUS:
        return None
    if event.traffic is None:
        return other.x, other.y, None
    definition = event.traffic.definition
    points = {point.id: point for point in definition.waypoints}
    candidates = sorted(
        (
            distance(other.x, other.y, points[node_id].x, points[node_id].y),
            identity,
            node_id,
        )
        for identity, node_id in definition.bindings.items()
    )
    system = TrafficSystem(definition)
    for separation, identity, node_id in candidates:
        if separation > INTERACTION_RADIUS:
            break
        try:
            system.preflight(npc.id, identity)
        except ValueError:
            continue
        point = points[node_id]
        return point.x, point.y, identity
    return None


def decision_request(event: EventState, npc: NPCState) -> DecisionRequest:
    actions: list[dict[str, str | None]] = [
        {"id": "wait", "label": "继续等候", "kind": "wait", "target_id": None}
    ]
    observations: list[dict[str, Any]] = [fact.model_dump() for fact in facts_for_npc(event, npc)]
    for prop in event.props:
        separation = distance(npc.x, npc.y, prop.x, prop.y)
        if separation > OBSERVATION_RADIUS:
            continue
        observations.append(
            {
                "id": prop.id,
                "kind": "facility",
                "text": f"{prop.name}，可用位置 {prop.capacity - len(prop.occupants)}。",
                "source": prop.id,
                "simulation_time_ms": event.simulation_time_ms,
                "x": prop.x,
                "y": prop.y,
                "capacity": prop.capacity,
                "occupants": list(prop.occupants),
                "inventory": dict(prop.inventory),
            }
        )
        if separation > INTERACTION_RADIUS:
            actions.append(
                {
                    "id": f"move:{prop.id}",
                    "label": f"前往{prop.name}",
                    "kind": "move",
                    "target_id": prop.id,
                }
            )
        elif npc.id not in prop.occupants and len(prop.occupants) < prop.capacity:
            actions.append(
                {
                    "id": f"use:{prop.id}",
                    "label": f"自愿使用{prop.name}",
                    "kind": "use",
                    "target_id": prop.id,
                }
            )
        if separation <= INTERACTION_RADIUS and prop.inventory.get("tea", 0) > 0:
            actions.append(
                {
                    "id": f"drink:{prop.id}",
                    "label": f"自愿取用{prop.name}的一杯茶",
                    "kind": "use",
                    "target_id": prop.id,
                }
            )
    for other in event.npcs:
        if other.id == npc.id or distance(npc.x, npc.y, other.x, other.y) > OBSERVATION_RADIUS:
            continue
        observations.append(
            {
                "id": other.id,
                "kind": "person",
                "name": other.name,
                "text": f"{other.name}在附近，正在{other.activity}。",
                "source": other.id,
                "simulation_time_ms": event.simulation_time_ms,
                "x": other.x,
                "y": other.y,
                "activity": other.activity,
            }
        )
        if approach_destination(event, npc, other) is not None:
            actions.append(
                {
                    "id": f"approach:{other.id}",
                    "label": f"走到目前看见的{other.name}附近；是否交谈另行决定",
                    "kind": "move",
                    "target_id": other.id,
                }
            )
        if distance(npc.x, npc.y, other.x, other.y) > INTERACTION_RADIUS:
            continue
        if not any(
            conversation.open
            and (npc.id in conversation.participants or other.id in conversation.participants)
            for conversation in event.conversations
        ):
            actions.append(
                {
                    "id": f"talk:{other.id}",
                    "label": f"与{other.name}交谈",
                    "kind": "speak",
                    "target_id": other.id,
                }
            )
    for conversation in event.conversations:
        if conversation.open and conversation.next_speaker_id == npc.id and conversation.turns:
            previous = conversation.turns[-1]
            speaker = next(item for item in event.npcs if item.id == previous.speaker_id)
            if (
                npc.id in previous.listener_ids
                and distance(npc.x, npc.y, speaker.x, speaker.y) <= INTERACTION_RADIUS
            ):
                actions.append(
                    {
                        "id": f"reply:{conversation.id}",
                        "label": "自愿回应已听到的话",
                        "kind": "respond",
                        "target_id": conversation.id,
                    }
                )
            actions.append(
                {
                    "id": f"end:{conversation.id}",
                    "label": "结束交谈",
                    "kind": "end",
                    "target_id": conversation.id,
                }
            )
    actions = [
        action
        for action in actions
        if action["kind"] in {"wait", "end"} or event.supports(str(action["kind"]))
    ]
    social_system = SocialSystem(event.social.policy or SocialPolicy())
    actions = [
        action
        for action in actions
        if not (
            str(action["id"]).startswith("use:")
            and social_system.blocks_use(event, str(action["target_id"]))
        )
    ]
    state: dict[str, Any] = {
        "event_id": event.event_id,
        "npc_id": npc.id,
        "name": npc.name,
        "epoch": event.epoch,
        "knowledge_version": npc.knowledge_version,
        "simulation_time_ms": event.simulation_time_ms,
        "self": npc.model_dump(
            include={
                "name",
                "role",
                "needs",
                "traits",
                "goals",
                "relations",
                "suspicion",
                "memories",
                "x",
                "y",
                "activity",
                "intent",
            }
        ),
        "observations": observations,
        "actions": actions,
    }
    if event.life_config is not None and event.life is not None:
        life = LifeSystem(event.life_config).choices(event, event.life, npc.id)
        existing = {action["id"] for action in actions}
        for action in life.actions:
            if action.code not in existing:
                kind, _, target = action.code.partition(":")
                actions.append(
                    {"id": action.code, "label": action.label, "kind": kind, "target_id": target}
                )
        state["life"] = life.model_dump(mode="json", exclude={"actions"})
    if event.supports("social_choice") and event.social.policy is not None:
        social = social_system.choices(event, npc.id)
        actions.extend(action.model_dump() for action in social.actions)
        observations.extend(social.observations)
        state["social"] = {"observations": social.observations}
    return DecisionRequest(
        ProposalStamp(
            event_id=event.event_id,
            epoch=event.epoch,
            npc_id=npc.id,
            knowledge_version=npc.knowledge_version,
            fact_version=event.fact_version,
            expires_at_ms=event.simulation_time_ms + 120000,
        ),
        state,
        f"你是 {npc.name}（人物 ID {npc.id}）。"
        "只根据自己知道的信息，选择下一步合法行动代码；actions 包含中文说明。",
        tuple(str(action["id"]) for action in actions),
    )
