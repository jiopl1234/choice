"""Deterministic movement, facility ownership, and sourced observations."""

import hashlib
from uuid import uuid4

from choice.cognition import INTERACTION_RADIUS, OBSERVATION_RADIUS, approach_destination, distance
from choice.models import (
    Conversation,
    DetectionClaim,
    DialogueTurn,
    EventState,
    Intent,
    Memory,
    NPCState,
    Relation,
    Suspicion,
    WorldFact,
)
from choice.npc_language import LanguageRequest, ReflectionProposal, SpeechProposal
from choice.traffic import TrafficSystem
from choice.values import FactProposal


def replace_npc(npc: NPCState, **changes: object) -> NPCState:
    return NPCState.model_validate({**npc.model_dump(), **changes})


def replace_event(event: EventState, **changes: object) -> EventState:
    return EventState.model_validate(
        {**event.model_dump(), "revision": event.revision + 1, **changes}
    )


def initialize_knowledge(event: EventState) -> EventState:
    if event.knowledge_initialized:
        return event
    if event.facts:
        return event.model_copy(
            update={
                "knowledge_initialized": True,
                "scoring_npc_ids": event.scoring_npc_ids or [npc.id for npc in event.npcs],
            }
        )
    facts = []
    npcs = []
    for npc in event.npcs:
        memories = []
        known = []
        for memory in npc.memories:
            source_id = (
                f"{event.event_id}:initial:{hashlib.sha256(memory.id.encode()).hexdigest()[:16]}"
            )
            facts.append(
                WorldFact(
                    id=source_id,
                    kind=memory.kind,
                    text=memory.text,
                    source=memory.source,
                    npc_ids=[npc.id],
                    witnesses=[npc.id],
                    public=False,
                    simulation_time_ms=memory.simulation_time_ms,
                    evidence_ids=list(memory.evidence_ids),
                )
            )
            memories.append(
                memory.model_copy(update={"evidence_ids": memory.evidence_ids or [source_id]})
            )
            known.append(source_id)
        npcs.append(replace_npc(npc, memories=memories, known_fact_ids=known))
    return EventState.model_validate(
        {
            **event.model_dump(),
            "facts": facts,
            "npcs": npcs,
            "scoring_npc_ids": [npc.id for npc in npcs],
            "knowledge_initialized": True,
        }
    )


def observed_fact(
    event: EventState,
    *,
    kind: str,
    text: str,
    source: str,
    actor_ids: list[str],
    x: float,
    y: float,
    listener_ids: list[str] | None = None,
    fact_id: str | None = None,
    public: bool = True,
    evidence_ids: list[str] | None = None,
    time_ms: int | None = None,
) -> EventState:
    at = event.simulation_time_ms if time_ms is None else time_ms
    if not 0 <= at <= event.simulation_time_ms:
        raise ValueError("事实时间必须来自已实际推进的世界，不能补造未来。")
    if at != event.simulation_time_ms and listener_ids is None:
        raise ValueError("过去边界的见证者必须来自当时的真实活动分段。")
    witnesses = (
        listener_ids
        if listener_ids is not None
        else [npc.id for npc in event.npcs if distance(npc.x, npc.y, x, y) <= OBSERVATION_RADIUS]
    )
    fact = WorldFact(
        id=fact_id or f"{event.event_id}:{uuid4().hex}",
        kind=kind,
        text=text,
        source=source,
        npc_ids=actor_ids,
        witnesses=witnesses,
        public=public,
        simulation_time_ms=at,
        evidence_ids=evidence_ids or [],
    )
    npcs = []
    for npc in event.npcs:
        if npc.id in witnesses:
            memory = Memory(
                id=f"{event.event_id}:{uuid4().hex}",
                kind=(
                    "inference"
                    if kind == "inference"
                    else "hearsay"
                    if kind == "hearsay" or (kind == "utterance" and npc.id != source)
                    else "experience"
                ),
                text=text,
                source=fact.id,
                simulation_time_ms=at,
                evidence_ids=[fact.id],
            )
            npc = replace_npc(
                npc,
                memories=[*npc.memories, memory],
                known_fact_ids=[*npc.known_fact_ids, fact.id],
                knowledge_version=npc.knowledge_version + 1,
            )
        npcs.append(npc)
    return replace_event(
        event, facts=[*event.facts, fact], npcs=npcs, fact_version=event.fact_version + 1
    )


def apply_fact_proposal(event: EventState, proposal: FactProposal) -> EventState:
    """Validate one ordered module fact against the same authority invariants."""
    if (
        not proposal.id.startswith(event.event_id + ":")
        or proposal.x > event.width
        or proposal.y > event.height
    ):
        raise ValueError("事实的身份与发生位置必须属于本事件。")
    existing = {fact.id for fact in event.facts} | {
        memory.id for npc in event.npcs for memory in npc.memories
    }
    if proposal.id in existing:
        raise ValueError("已发生事实与记忆不能覆盖或重复提交。")
    people = {npc.id for npc in event.npcs}
    if (
        len(set(proposal.actor_ids)) != len(proposal.actor_ids)
        or not set(proposal.actor_ids) <= people
    ):
        raise ValueError("事实主体必须是本事件内不同的实际人物。")
    if proposal.listener_ids is not None and (
        len(set(proposal.listener_ids)) != len(proposal.listener_ids)
        or not set(proposal.listener_ids) <= people
    ):
        raise ValueError("事实见证者必须是本事件内不同的实际人物。")
    if len(set(proposal.evidence_ids)) != len(proposal.evidence_ids):
        raise ValueError("事实来源链不能重复。")
    return observed_fact(
        event,
        kind=proposal.kind,
        text=proposal.text,
        source=proposal.source,
        actor_ids=proposal.actor_ids,
        x=proposal.x,
        y=proposal.y,
        listener_ids=proposal.listener_ids,
        fact_id=proposal.id,
        public=proposal.public,
        evidence_ids=proposal.evidence_ids,
        time_ms=proposal.time_ms,
    )


def execute_choice(event: EventState, npc_id: str, option: str) -> EventState:
    npc = next(npc for npc in event.npcs if npc.id == npc_id)
    kind, _, target = option.partition(":")
    released = any(npc_id in prop.occupants for prop in event.props)
    props = [
        prop.model_copy(
            update={
                "occupants": [identity for identity in prop.occupants if identity != npc_id],
                "version": prop.version + 1,
            }
        )
        if npc_id in prop.occupants
        else prop
        for prop in event.props
    ]
    conversations = list(event.conversations)
    if kind == "wait":
        npc = replace_npc(
            npc,
            activity="自主等候",
            intent=Intent(kind="wait", status="waiting", started_at_ms=event.simulation_time_ms),
        )
    elif kind == "approach":
        other = next((item for item in event.npcs if item.id == target and item.id != npc.id), None)
        destination = approach_destination(event, npc, other) if other is not None else None
        if other is None or destination is None:
            raise ValueError("靠近对象已不在可见范围内或没有合法可达位置。")
        x, y, route_target = destination
        npc = replace_npc(
            npc,
            activity=f"前往刚刚看到的{other.name}附近",
            intent=Intent(
                kind="move",
                target_id=other.id,
                started_at_ms=event.simulation_time_ms,
                origin_x=npc.x,
                origin_y=npc.y,
                duration_ms=max(1, round(distance(npc.x, npc.y, x, y) / 100.0 * 1000)),
                destination_x=x,
                destination_y=y,
            ),
        )
        event = replace_event(
            event, props=props, npcs=[npc if item.id == npc_id else item for item in event.npcs]
        )
        if event.traffic is not None and route_target is not None:
            event = replace_event(
                event,
                traffic=TrafficSystem(event.traffic.definition).request(
                    event.traffic,
                    actor_id=npc.id,
                    actor_kind="npc",
                    source_id=npc.id,
                    destination_id=route_target,
                    ready_at_ms=event.simulation_time_ms,
                ),
            )
        return observed_fact(
            event,
            kind="activity",
            text=f"{npc.name}{npc.activity}。",
            source=npc.id,
            actor_ids=[npc.id],
            x=npc.x,
            y=npc.y,
        )
    elif kind in {"move", "use", "drink"}:
        prop = next((prop for prop in props if prop.id == target), None)
        if prop is None:
            raise ValueError("行动目标不存在。")
        separation = distance(npc.x, npc.y, prop.x, prop.y)
        if kind == "move":
            npc = replace_npc(
                npc,
                activity=f"前往{prop.name}",
                intent=Intent(
                    kind="move",
                    target_id=prop.id,
                    started_at_ms=event.simulation_time_ms,
                    origin_x=npc.x,
                    origin_y=npc.y,
                    duration_ms=max(1, round(separation / 100.0 * 1000)),
                ),
            )
        elif kind == "drink":
            if separation > INTERACTION_RADIUS or prop.inventory.get("tea", 0) < 1:
                raise ValueError("人物尚未到达或该设施已经没有茶。")
            changed = prop.model_copy(
                update={
                    "inventory": {**prop.inventory, "tea": prop.inventory["tea"] - 1},
                    "version": prop.version + 1,
                }
            )
            props = [changed if item.id == prop.id else item for item in props]
            needs = dict(npc.needs)
            if "thirst" in needs:
                needs["thirst"] = max(0.0, needs["thirst"] - 25.0)
            npc = replace_npc(
                npc,
                activity=f"自愿取用{prop.name}的一杯茶",
                needs=needs,
                intent=Intent(
                    kind="use",
                    target_id=prop.id,
                    status="completed",
                    started_at_ms=event.simulation_time_ms,
                ),
            )
        else:
            if (
                separation > INTERACTION_RADIUS
                or npc.id in prop.occupants
                or len(prop.occupants) >= prop.capacity
            ):
                raise ValueError("设施当前已无可用位置或尚未到达。")
            changed = prop.model_copy(
                update={"occupants": [*prop.occupants, npc.id], "version": prop.version + 1}
            )
            props = [changed if item.id == prop.id else item for item in props]
            npc = replace_npc(
                npc,
                activity=f"自愿使用{prop.name}",
                intent=Intent(
                    kind="use", target_id=prop.id, started_at_ms=event.simulation_time_ms
                ),
            )
        event = replace_event(
            event, props=props, npcs=[npc if item.id == npc_id else item for item in event.npcs]
        )
        if kind == "move" and event.traffic is not None:
            event = replace_event(
                event,
                traffic=TrafficSystem(event.traffic.definition).request(
                    event.traffic,
                    actor_id=npc.id,
                    actor_kind="npc",
                    source_id=npc.id,
                    destination_id=prop.id,
                    ready_at_ms=event.simulation_time_ms,
                ),
            )
        return observed_fact(
            event,
            kind="consumption" if kind == "drink" else "activity",
            text=f"{npc.name}{npc.activity}。",
            source=prop.id if kind == "drink" else npc.id,
            actor_ids=[npc.id],
            x=npc.x,
            y=npc.y,
        )
    elif kind in {"talk", "reply"}:
        if kind == "talk":
            other = next((other for other in event.npcs if other.id == target), None)
            if other is None or distance(npc.x, npc.y, other.x, other.y) > INTERACTION_RADIUS:
                raise ValueError("交谈对象不在实际可交谈范围内。")
            conversation = Conversation(
                id=f"{event.event_id}:{uuid4().hex}",
                participants=[npc.id, other.id],
                next_speaker_id=npc.id,
            )
            conversations.append(conversation)
        else:
            conversation = next(item for item in conversations if item.id == target)
            if not conversation.open or conversation.next_speaker_id != npc.id:
                raise ValueError("当前不是该人物的有效对话轮次。")
        npc = replace_npc(
            npc,
            activity="准备发言",
            intent=Intent(
                kind="speak" if kind == "talk" else "respond",
                target_id=conversation.id,
                started_at_ms=event.simulation_time_ms,
            ),
        )
    elif kind == "end":
        conversations = [
            item.model_copy(update={"open": False}) if item.id == target else item
            for item in conversations
        ]
        npc = replace_npc(
            npc,
            activity="结束交谈",
            intent=Intent(kind="wait", status="waiting", started_at_ms=event.simulation_time_ms),
        )
    else:
        raise ValueError("模型没有选择当前合法行动。")
    event = replace_event(
        event,
        conversations=conversations,
        props=props,
        npcs=[npc if item.id == npc_id else item for item in event.npcs],
    )
    if released:
        event = observed_fact(
            event,
            kind="activity",
            text=f"{npc.name}离开原来的设施，{npc.activity}。",
            source=npc.id,
            actor_ids=[npc.id],
            x=npc.x,
            y=npc.y,
        )
    return event


def commit_speech(
    event: EventState, request: LanguageRequest, proposal: SpeechProposal
) -> EventState:
    npc = next(npc for npc in event.npcs if npc.id == request.stamp.npc_id)
    conversation = next(
        (item for item in event.conversations if item.id == request.conversation_id), None
    )
    if (
        conversation is None
        or not conversation.open
        or conversation.next_speaker_id != npc.id
        or len(conversation.turns) != request.turn_index
    ):
        raise ValueError("对话轮次已失效。")
    previous = conversation.turns[-1] if conversation.turns else None
    if previous is not None and npc.id not in previous.listener_ids:
        raise ValueError("人物没有听到上一轮发言，不能凭空回应。")
    other_id = next(identity for identity in conversation.participants if identity != npc.id)
    other = next(item for item in event.npcs if item.id == other_id)
    if distance(npc.x, npc.y, other.x, other.y) > INTERACTION_RADIUS:
        raise ValueError("交谈对象已经不在可听见的范围内。")
    listeners = [
        item.id
        for item in event.npcs
        if distance(npc.x, npc.y, item.x, item.y) <= INTERACTION_RADIUS
    ]
    turn = DialogueTurn(
        id=f"{event.event_id}:{uuid4().hex}",
        conversation_id=conversation.id,
        index=len(conversation.turns),
        speaker_id=npc.id,
        text=proposal.text,
        reply_to_id=previous.id if previous else None,
        listener_ids=listeners,
        simulation_time_ms=event.simulation_time_ms,
    )
    conversation = conversation.model_copy(
        update={"turns": [*conversation.turns, turn], "next_speaker_id": other_id}
    )
    npc = replace_npc(
        npc,
        activity="刚刚发言",
        intent=npc.intent.model_copy(update={"status": "completed"}) if npc.intent else None,
    )
    event = replace_event(
        event,
        npcs=[npc if item.id == npc.id else item for item in event.npcs],
        conversations=[
            conversation if item.id == conversation.id else item for item in event.conversations
        ],
        dialogue=[*event.dialogue, f"{npc.name}：{proposal.text}"][-100:],
    )
    return observed_fact(
        event,
        kind="utterance",
        text=f"{npc.name}说：{proposal.text}",
        source=npc.id,
        actor_ids=[npc.id],
        x=npc.x,
        y=npc.y,
        listener_ids=listeners,
        fact_id=turn.id,
    )


def commit_reflection(
    event: EventState, request: LanguageRequest, proposal: ReflectionProposal
) -> EventState:
    npc = next(npc for npc in event.npcs if npc.id == request.stamp.npc_id)
    accessible = {str(item["id"]): item for item in request.state["observations"]}
    accessible.update({str(item["id"]): item for item in request.state["self"]["memories"]})
    required = [*proposal.memory.evidence_ids, *proposal.detection.evidence_ids]
    if not set(required) <= set(accessible) or len(set(proposal.memory.evidence_ids)) != len(
        proposal.memory.evidence_ids
    ):
        raise ValueError("反思引用了人物没有实际获得的材料。")
    allowed_people = {str(item["id"]) for item in request.state["relationship_targets"]}
    targets = [item.npc_id for item in proposal.relation_updates]
    if not set(targets) <= allowed_people or len(set(targets)) != len(targets):
        raise ValueError("反思关系提议不能引用未知、重复或其他事件人物。")
    facts = list(event.facts)
    known = list(npc.known_fact_ids)
    mapping = {fact.id: fact.id for fact in facts if fact.id in known}
    # A remembered inference is its own source material, not the first fact
    # supporting it. Preserve the record and its complete provenance chain.
    mapping.update({record.id: record.id for record in npc.memories})
    for identity in set(required):
        if identity in mapping:
            continue
        observation = accessible[identity]
        fact = WorldFact(
            id=f"{event.event_id}:{uuid4().hex}",
            kind="observation",
            text=str(observation["text"]),
            source=str(observation["source"]),
            npc_ids=[npc.id],
            witnesses=[npc.id],
            public=False,
            simulation_time_ms=request.state["simulation_time_ms"],
        )
        facts.append(fact)
        known.append(fact.id)
        mapping[identity] = fact.id
    references = [mapping[identity] for identity in proposal.memory.evidence_ids]
    memory = Memory(
        id=f"{event.event_id}:{uuid4().hex}",
        kind=proposal.memory.kind,
        text=proposal.memory.text,
        source=references[0],
        evidence_ids=references,
        simulation_time_ms=event.simulation_time_ms,
    )
    reflection_fact = WorldFact(
        id=f"{event.event_id}:{uuid4().hex}",
        kind=memory.kind,
        text=memory.text,
        source=memory.source,
        npc_ids=[npc.id],
        witnesses=[npc.id],
        public=False,
        simulation_time_ms=event.simulation_time_ms,
        evidence_ids=references,
    )
    facts.append(reflection_fact)
    known.append(reflection_fact.id)
    relations = dict(npc.relations)
    for update in proposal.relation_updates:
        relations[update.npc_id] = Relation(trust=update.trust, description=update.description)
    claims = list(event.detection_claims)
    memories = [*npc.memories, memory]
    suspicion = npc.suspicion
    if proposal.detection.explicit:
        detection_ids = [mapping[identity] for identity in proposal.detection.evidence_ids]
        claims.append(
            DetectionClaim(
                id=f"{event.event_id}:{uuid4().hex}",
                npc_id=npc.id,
                claim=proposal.detection.claim,
                evidence_ids=detection_ids,
            )
        )
        conclusion_memory = Memory(
            id=f"{event.event_id}:{uuid4().hex}",
            kind="inference",
            text=proposal.detection.claim,
            source=detection_ids[0],
            evidence_ids=detection_ids,
            simulation_time_ms=event.simulation_time_ms,
        )
        conclusion_fact = WorldFact(
            id=f"{event.event_id}:{uuid4().hex}",
            kind="inference",
            text=proposal.detection.claim,
            source=detection_ids[0],
            evidence_ids=detection_ids,
            npc_ids=[npc.id],
            witnesses=[npc.id],
            public=False,
            simulation_time_ms=event.simulation_time_ms,
        )
        memories.append(conclusion_memory)
        facts.append(conclusion_fact)
        known.append(conclusion_fact.id)
        suspicion = Suspicion(level=npc.suspicion.level, evidence_ids=detection_ids)
    npc = replace_npc(
        npc,
        memories=memories,
        relations=relations,
        suspicion=suspicion,
        known_fact_ids=known,
        knowledge_version=npc.knowledge_version + 1,
    )
    return replace_event(
        event,
        facts=facts,
        detection_claims=claims,
        npcs=[npc if item.id == npc.id else item for item in event.npcs],
        fact_version=event.fact_version + 1,
    )


def interrupt_unreachable_conversations(event: EventState) -> EventState:
    npcs_by_id = {npc.id: npc for npc in event.npcs}
    interrupted = set()
    for conversation in event.conversations:
        if not conversation.open:
            continue
        first, second = (npcs_by_id[identity] for identity in conversation.participants)
        if distance(first.x, first.y, second.x, second.y) > INTERACTION_RADIUS:
            interrupted.add(conversation.id)
    if not interrupted:
        return event
    return replace_event(
        event,
        conversations=[
            conversation.model_copy(update={"open": False})
            if conversation.id in interrupted
            else conversation
            for conversation in event.conversations
        ],
        npcs=[
            replace_npc(npc, intent=None, activity="交谈已中断")
            if npc.intent is not None
            and npc.intent.status == "active"
            and npc.intent.kind in {"speak", "respond"}
            and npc.intent.target_id in interrupted
            else npc
            for npc in event.npcs
        ],
        fact_version=event.fact_version + 1,
    )


def advance_world(event: EventState, elapsed_ms: int) -> EventState:
    if event.traffic is not None:
        raise ValueError("启用共享通路的世界必须只由同一时序推进，不能再走独立线性移动。")
    npcs = list(event.npcs)
    arrivals: list[str] = []
    for index, npc in enumerate(npcs):
        intent = npc.intent
        if intent is None or intent.kind != "move" or intent.status != "active":
            continue
        target = next((prop for prop in event.props if prop.id == intent.target_id), None)
        if intent.destination_x is not None and intent.destination_y is not None:
            target_x, target_y = intent.destination_x, intent.destination_y
            arrival = "已到达先前看到的位置"
        elif target is not None:
            target_x, target_y = target.x, target.y
            arrival = f"已到达{target.name}"
        else:
            continue
        elapsed = min(intent.duration_ms, intent.elapsed_ms + elapsed_ms)
        fraction = elapsed / intent.duration_ms
        complete = elapsed >= intent.duration_ms
        npcs[index] = replace_npc(
            npc,
            x=target_x if complete else intent.origin_x + (target_x - intent.origin_x) * fraction,
            y=target_y if complete else intent.origin_y + (target_y - intent.origin_y) * fraction,
            activity=arrival if complete else npc.activity,
            intent=intent.model_copy(
                update={"elapsed_ms": elapsed, "status": "completed" if complete else "active"}
            ),
        )
        if complete:
            arrivals.append(npc.id)
    if npcs == event.npcs:
        return event
    event = replace_event(event, npcs=npcs)
    for npc_id in arrivals:
        npc = next(npc for npc in event.npcs if npc.id == npc_id)
        event = observed_fact(
            event,
            kind="arrival",
            text=f"{npc.name}{npc.activity}。",
            source=npc.id,
            actor_ids=[npc.id],
            x=npc.x,
            y=npc.y,
        )
    return event
