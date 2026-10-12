"""Validated state and the public observation contract."""

from typing import Annotated, Any, Literal

from pydantic import Field, model_validator

from choice.archive_types import ArchiveProvenance, ArchiveVersioning
from choice.life_types import LifeConfiguration, LifeState, TransitionWeatherStep
from choice.social_types import OpenResourceDiscussionStep, PublishInvitationStep, SocialState
from choice.traffic_types import TrafficState
from choice.values import Coordinate as Coordinate
from choice.values import Identifier as Identifier
from choice.values import ItemKind as ItemKind
from choice.values import Score as Score
from choice.values import Text as Text
from choice.values import ValueModel as ValueModel


class Memory(ValueModel):
    id: Identifier
    kind: Literal["experience", "hearsay", "inference"]
    text: Text
    source: Identifier
    simulation_time_ms: int = Field(ge=0)
    evidence_ids: list[Identifier] = Field(default_factory=list)


class Relation(ValueModel):
    trust: Score
    description: Text


class Suspicion(ValueModel):
    level: Score = 0.0
    evidence_ids: list[Identifier] = Field(default_factory=list)


class Observable(ValueModel):
    mood: Text
    detail: Text


class Intent(ValueModel):
    kind: Literal["wait", "move", "use", "speak", "respond"]
    target_id: Identifier | None = None
    status: Literal["active", "waiting", "completed"] = "active"
    started_at_ms: int = Field(ge=0)
    origin_x: Coordinate = 0.0
    origin_y: Coordinate = 0.0
    duration_ms: int = Field(default=0, ge=0)
    elapsed_ms: int = Field(default=0, ge=0)
    purpose: Literal["facility_use", "social_stay", "rest", "watering"] | None = None
    destination_x: Coordinate | None = Field(default=None, exclude_if=lambda value: value is None)
    destination_y: Coordinate | None = Field(default=None, exclude_if=lambda value: value is None)

    @model_validator(mode="after")
    def complete_destination(self) -> "Intent":
        if (self.destination_x is None) != (self.destination_y is None):
            raise ValueError("移动目的位置必须同时提供两个坐标。")
        return self


class LimitedNPC(ValueModel):
    id: Identifier
    name: Text
    role: Text
    x: Coordinate
    y: Coordinate
    activity: Text
    color: str = Field(pattern=r"^#[0-9A-Fa-f]{6}$")
    observable: Observable


class NPCState(LimitedNPC):
    memories: list[Memory] = Field(default_factory=list)
    goals: list[Text] = Field(default_factory=list)
    relations: dict[Identifier, Relation] = Field(default_factory=dict)
    suspicion: Suspicion = Field(default_factory=Suspicion)
    needs: dict[str, Score] = Field(default_factory=dict)
    traits: list[Text] = Field(default_factory=list)
    intent: Intent | None = None
    knowledge_version: int = Field(default=0, ge=0)
    known_fact_ids: list[Identifier] = Field(default_factory=list)


class Prop(ValueModel):
    id: Identifier
    kind: Identifier
    name: Text
    x: Coordinate
    y: Coordinate
    capacity: int = Field(ge=1, le=1000)
    occupants: list[Identifier] = Field(default_factory=list)
    inventory: dict[ItemKind, Annotated[int, Field(ge=0, le=1000)]] = Field(default_factory=dict)
    version: int = Field(default=0, ge=0)


class WorldFact(ValueModel):
    id: Identifier
    kind: Identifier
    text: Text
    source: Identifier
    npc_ids: list[Identifier] = Field(default_factory=list)
    witnesses: list[Identifier] = Field(default_factory=list)
    public: bool = True
    simulation_time_ms: int = Field(ge=0)
    evidence_ids: list[Identifier] = Field(default_factory=list)


class SupplySource(ValueModel):
    id: Identifier
    name: Text
    x: Coordinate
    y: Coordinate
    inventory: dict[ItemKind, Annotated[int, Field(ge=0, le=1000)]]
    reserved: dict[ItemKind, Annotated[int, Field(ge=0, le=1000)]] = Field(default_factory=dict)
    dispatch_delay_ms: int = Field(default=1000, ge=0, le=60000)
    speed_pixels_per_second: float = Field(default=100.0, gt=0, le=1000, allow_inf_nan=False)


class EnvironmentSource(ValueModel):
    id: Identifier
    name: Text
    kind: Identifier


class DeliveryStepState(ValueModel):
    kind: Literal["delivery"] = "delivery"
    source_id: Identifier
    destination_id: Identifier
    item_kind: ItemKind
    quantity: int = Field(ge=1, le=10)


class InterventionState(ValueModel):
    request_id: Identifier
    status: Literal[
        "queued", "planning", "executing", "completed", "rejected", "cancelled", "unavailable"
    ]
    message: Text
    alternatives: list[str] = Field(default_factory=list)
    completed_steps: int = Field(default=0, ge=0)
    total_steps: int = Field(default=0, ge=0)
    text: Text
    epoch: int = Field(ge=1)
    fact_version: int = Field(ge=0)
    steps: list[
        DeliveryStepState
        | TransitionWeatherStep
        | PublishInvitationStep
        | OpenResourceDiscussionStep
    ] = Field(default_factory=list)
    cancel_requested: bool = False


class DeliveryState(ValueModel):
    id: Identifier
    request_id: Identifier
    source_id: Identifier
    destination_id: Identifier
    item_kind: ItemKind
    quantity: int = Field(ge=1, le=10)
    status: Literal["in_transit", "delivered", "cancelled"] = "in_transit"
    x: Coordinate
    y: Coordinate
    origin_x: Coordinate
    origin_y: Coordinate
    target_x: Coordinate
    target_y: Coordinate
    departed_at_ms: int = Field(ge=0)
    arrival_at_ms: int = Field(ge=0)
    picked_up: bool = False
    held_ms: int = Field(default=0, ge=0)
    step_index: int = Field(ge=0)


class DialogueTurn(ValueModel):
    id: Identifier
    conversation_id: Identifier
    index: int = Field(ge=0)
    speaker_id: Identifier
    text: Text
    reply_to_id: Identifier | None = None
    listener_ids: list[Identifier]
    simulation_time_ms: int = Field(ge=0)


class Conversation(ValueModel):
    id: Identifier
    participants: list[Identifier] = Field(min_length=2, max_length=2)
    turns: list[DialogueTurn] = Field(default_factory=list)
    next_speaker_id: Identifier
    open: bool = True


class DetectionClaim(ValueModel):
    id: Identifier
    npc_id: Identifier
    claim: Text
    evidence_ids: list[Identifier] = Field(min_length=1)
    explicit: bool = True


class OutcomeRecord(ValueModel):
    cause: Literal["success", "ordinary_failure", "manipulation_detected"]
    reason: Text
    simulation_time_ms: int = Field(ge=0)
    batch_id: Identifier
    evidence_ids: list[Identifier] = Field(default_factory=list)


class Goodwill(ValueModel):
    value: Score
    win_threshold: Score
    loss_threshold: Score
    pending: bool
    reason: Text

    @model_validator(mode="after")
    def ordered_thresholds(self) -> "Goodwill":
        if self.loss_threshold >= self.win_threshold:
            raise ValueError("失败阈值必须低于胜利阈值。")
        return self


class GoodwillSnapshot(Goodwill):
    explanation: dict[str, Any] | None = Field(default=None, exclude_if=lambda value: value is None)


class AIStatus(ValueModel):
    mode: Literal["unconfigured", "live", "fixture"]
    status: Literal["waiting", "ready", "unavailable"]
    message: Text


class RuntimeStatus(ValueModel):
    cadence: Literal["foreground", "background", "success", "stopped"] = "foreground"
    decision_interval_ms: int = Field(default=2000, ge=0)
    waiting: bool = False
    queued_calls: int = Field(default=0, ge=0)
    active_calls: int = Field(default=0, ge=0)
    last_semantic_update_ms: int = Field(default=0, ge=0)
    lag_ms: int = Field(default=0, ge=0)
    message: Text = "人物按前台节奏等待自己的合法决定。"


class EvaluationGate(ValueModel):
    """Private technical retry budget, never part of NPC or judge evidence."""

    fact_version: int = Field(ge=0)
    policy_revision: int = Field(ge=1)
    epoch: int = Field(ge=1)
    attempts: int = Field(ge=1, le=2)
    status: Literal["active", "retry", "closed"]
    next_attempt_ms: int = Field(default=0, ge=0)
    retry_not_before_unix_ms: int = Field(default=0, ge=0)
    draft_call_id: str | None = None
    failure_code: str | None = None
    recovery_kind: Literal["grade", "verification", "both"] | None = None


class EventState(ValueModel):
    schema_version: Literal[2] = 2
    provenance: ArchiveProvenance | None = None
    event_id: Identifier
    template_id: Identifier
    title: Text
    description: Text
    region: Text
    width: float = Field(ge=1, le=10000, allow_inf_nan=False)
    height: float = Field(ge=1, le=10000, allow_inf_nan=False)
    outcome: Literal["challenge", "success", "failure"] = "challenge"
    simulation_mode: Literal["foreground", "background", "stopped"] = "foreground"
    simulation_time_ms: int = Field(default=0, ge=0)
    epoch: int = Field(default=1, ge=1)
    revision: int = Field(default=1, ge=1)
    m: Goodwill
    npcs: list[NPCState]
    props: list[Prop]
    dialogue: list[str] = Field(default_factory=list)
    fact_version: int = Field(default=0, ge=0)
    scoring_npc_ids: list[Identifier] = Field(default_factory=list)
    evaluated_fact_version: int = Field(default=-1, ge=-1)
    facts: list[WorldFact] = Field(default_factory=list)
    supply_sources: list[SupplySource] = Field(default_factory=list)
    interventions: list[InterventionState] = Field(default_factory=list)
    deliveries: list[DeliveryState] = Field(default_factory=list)
    conversations: list[Conversation] = Field(default_factory=list)
    detection_claims: list[DetectionClaim] = Field(default_factory=list)
    settlement_policy: Literal["detection_first"] = "detection_first"
    judgment_reason: str | None = None
    judgment_explanation: dict[str, Any] | None = Field(
        default=None, exclude_if=lambda value: value is None
    )
    archive: OutcomeRecord | None = None
    success_record: OutcomeRecord | None = None
    last_semantic_update_ms: int = Field(default=0, ge=0)
    knowledge_initialized: bool = False
    content_config: dict[str, Any] = Field(default_factory=dict)
    preparation_metadata: dict[str, Any] = Field(default_factory=dict)
    environment_sources: list[EnvironmentSource] = Field(default_factory=list)
    life_config: LifeConfiguration | None = None
    life: LifeState | None = None
    traffic: TrafficState | None = None
    social: SocialState = Field(default_factory=SocialState)
    evaluation_gate: "EvaluationGate | None" = Field(
        default=None, exclude_if=lambda value: value is None
    )

    def supports(self, capability: str) -> bool:
        declared = self.content_config.get("capabilities")
        return not isinstance(declared, list) or capability in declared

    @model_validator(mode="after")
    def isolated_and_valid_world(self) -> "EventState":
        npc_ids = {npc.id for npc in self.npcs}
        prop_ids = {prop.id for prop in self.props}
        supply_ids = {source.id for source in self.supply_sources}
        fact_ids = {fact.id for fact in self.facts}
        memory_ids = {memory.id for npc in self.npcs for memory in npc.memories}
        environment_ids = {source.id for source in self.environment_sources}
        if len(npc_ids) != len(self.npcs) or len(prop_ids) != len(self.props):
            raise ValueError("人物与设施的身份必须唯一。")
        if len(supply_ids) != len(self.supply_sources) or len(fact_ids) != len(self.facts):
            raise ValueError("供给点与事实的身份必须唯一。")
        if npc_ids & prop_ids or supply_ids & (npc_ids | prop_ids):
            raise ValueError("人物、设施与供给点的身份不能重复。")
        if len(memory_ids) != sum(len(npc.memories) for npc in self.npcs):
            raise ValueError("人物记忆的身份必须唯一。")
        if len(environment_ids) != len(self.environment_sources) or environment_ids & (
            npc_ids | prop_ids | supply_ids | memory_ids
        ):
            raise ValueError("环境来源身份必须唯一，不能覆盖已有实体。")
        entity_ids = npc_ids | prop_ids | supply_ids | environment_ids
        if not all(
            identity.startswith(self.event_id + ":")
            for identity in entity_ids | fact_ids | memory_ids
        ):
            raise ValueError("人物、设施与记录必须使用本事件独立的身份空间。")
        if self.scoring_npc_ids and (
            set(self.scoring_npc_ids) != npc_ids or len(self.scoring_npc_ids) != len(npc_ids)
        ):
            raise ValueError("计分名单必须完整且唯一地锁定本事件人物。")
        sources = entity_ids | fact_ids | memory_ids
        if self.traffic is not None:
            definition = self.traffic.definition
            if set(definition.bindings) != npc_ids | prop_ids | supply_ids:
                raise ValueError("共享通路必须完整引用本事件的真实人物、设施和供给点。")
            if not all(
                item.id.startswith(self.event_id + ":") for item in definition.waypoints
            ) or not all(item.id.startswith(self.event_id + ":") for item in definition.passages):
                raise ValueError("共享路点和通道必须属于本事件。")
            if self.traffic.last_advanced_at_ms > self.simulation_time_ms:
                raise ValueError("通路不能提前推进未来世界。")
        facts_by_id = {fact.id: fact for fact in self.facts}
        for npc in self.npcs:
            if not set(npc.relations) <= npc_ids - {npc.id}:
                raise ValueError("关系只能引用本事件中的其他人物。")
            if not set(npc.known_fact_ids) <= fact_ids or any(
                npc.id not in facts_by_id[identity].witnesses for identity in npc.known_fact_ids
            ):
                raise ValueError("人物认知只能包含自己实际获得的事实。")
            for memory in npc.memories:
                if memory.source not in sources or not set(memory.evidence_ids) <= sources:
                    raise ValueError("记忆来源必须属于本事件已有记录。")
            if not set(npc.suspicion.evidence_ids) <= set(npc.known_fact_ids) | {
                memory.id for memory in npc.memories
            }:
                raise ValueError("怀疑只能引用人物自己的来源材料。")
        for prop in self.props:
            if (
                not set(prop.occupants) <= npc_ids
                or len(set(prop.occupants)) != len(prop.occupants)
                or len(prop.occupants) > prop.capacity
            ):
                raise ValueError("设施占用必须是事件内人物，且不能超过容量。")
        for source in self.supply_sources:
            if any(
                quantity > source.inventory.get(kind, 0)
                for kind, quantity in source.reserved.items()
            ):
                raise ValueError("供给预留不能超过真实库存。")
        for fact in self.facts:
            if (
                fact.source not in sources
                or not set(fact.evidence_ids) <= sources
                or not set(fact.npc_ids) <= npc_ids
                or not set(fact.witnesses) <= npc_ids
            ):
                raise ValueError("事实来源与见证人物必须属于本事件。")
        for conversation in self.conversations:
            if (
                len(set(conversation.participants)) != 2
                or not set(conversation.participants) <= npc_ids
                or conversation.next_speaker_id not in conversation.participants
            ):
                raise ValueError("交谈必须有本事件内两个不同人物。")
            for index, turn in enumerate(conversation.turns):
                previous = conversation.turns[index - 1] if index else None
                if (
                    turn.index != index
                    or turn.conversation_id != conversation.id
                    or turn.speaker_id not in conversation.participants
                    or not set(turn.listener_ids) <= npc_ids
                    or turn.reply_to_id != (previous.id if previous else None)
                ):
                    raise ValueError("发言必须引用实际发生的上一轮和听者。")
        for claim in self.detection_claims:
            detector = next((npc for npc in self.npcs if npc.id == claim.npc_id), None)
            if detector is None or not set(claim.evidence_ids) <= (
                set(detector.known_fact_ids) | {memory.id for memory in detector.memories}
            ):
                raise ValueError("识破候选只能引用当事人物实际获得的证据。")
        self.social.validate_references(
            event_id=self.event_id,
            npc_ids=npc_ids,
            facility_ids=prop_ids,
            source_ids=supply_ids,
            fact_sources={fact.id: fact.source for fact in self.facts},
            fact_kinds={fact.id: fact.kind for fact in self.facts},
        )
        items: list[LimitedNPC | Prop | SupplySource] = [
            *self.npcs,
            *self.props,
            *self.supply_sources,
        ]
        for item in items:
            if item.x > self.width or item.y > self.height:
                raise ValueError("人物与设施必须位于场景区域内。")
        if self.outcome == "failure" and self.simulation_mode != "stopped":
            raise ValueError("失败归档的事件必须停止推进。")
        return self


class EventSnapshot(ValueModel):
    archive_versioning: ArchiveVersioning
    history_provenance: ArchiveProvenance | None = None
    event_id: Identifier
    template_id: Identifier
    title: Text
    description: Text
    region: Text
    width: float = Field(ge=1, le=10000, allow_inf_nan=False)
    height: float = Field(ge=1, le=10000, allow_inf_nan=False)
    outcome: Literal["challenge", "success", "failure"]
    simulation_mode: Literal["foreground", "background", "stopped"]
    paused: bool
    simulation_time_ms: int
    epoch: int
    revision: int
    session_revision: int
    focus_event_id: Identifier | None
    m: GoodwillSnapshot
    npcs: list[NPCState | LimitedNPC]
    props: list[Prop]
    dialogue: list[str]
    dialogue_turns: list[DialogueTurn] = Field(default_factory=list)
    ai_status: AIStatus
    fact_version: int = 0
    interventions: list[dict[str, object]] = Field(default_factory=list)
    deliveries: list[dict[str, object]] = Field(default_factory=list)
    supply_sources: list[dict[str, object]] = Field(default_factory=list)
    facts: list[WorldFact] = Field(default_factory=list)
    outcome_reason: str | None = None
    archive: dict[str, object] | None = None
    runtime: RuntimeStatus = Field(default_factory=RuntimeStatus)
    preparation: dict[str, Any] | None = None
    life: dict[str, Any] | None = None
    traffic: TrafficState | None = None
    social: dict[str, Any] = Field(default_factory=dict)


class SessionState(ValueModel):
    paused: bool = False
    closed: bool = False
    revision: int = Field(default=0, ge=0)
    sequence: int = Field(default=0, ge=0)
    focus_event_id: Identifier | None = None
    preparation_epoch: int = Field(default=1, ge=1)


PreparationStage = Literal[
    "queued", "generating", "validating", "evaluating", "ready", "failed", "cancelled"
]


class PreparationStatus(ValueModel):
    request_id: Identifier
    template_id: Identifier
    status: PreparationStage
    message: Text
    event_id: Identifier | None = None


class PreparationRecord(ValueModel):
    request_id: Identifier
    template_id: Identifier
    job_id: Identifier
    reserved_event_id: Identifier
    epoch: int = Field(ge=1)
    status: PreparationStage = "queued"
    message: Text
    bound_event_id: Identifier | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

    def public(self) -> PreparationStatus:
        return PreparationStatus(
            request_id=self.request_id,
            template_id=self.template_id,
            status=self.status,
            message=self.message,
            event_id=self.bound_event_id if self.status == "ready" else None,
        )


class StreamNotification(ValueModel):
    type: Literal["snapshot"] = "snapshot"
    event_id: Identifier
    epoch: int
    sequence: int
    snapshot: EventSnapshot


class CreateEventCommand(ValueModel):
    template_id: Identifier
    request_id: Identifier


class FocusCommand(ValueModel):
    event_id: Identifier
    request_id: Identifier


class PauseCommand(ValueModel):
    paused: bool
    request_id: Identifier


class InterventionCommand(ValueModel):
    text: Text
    request_id: Identifier

    @model_validator(mode="after")
    def meaningful_text(self) -> "InterventionCommand":
        if not self.text.strip():
            raise ValueError("请输入干预意图。")
        return self


class InterventionResponse(ValueModel):
    request_id: Identifier
    status: Literal[
        "queued", "planning", "executing", "completed", "rejected", "cancelled", "unavailable"
    ] = "unavailable"
    message: Text
    alternatives: list[str] = Field(default_factory=list)
    completed_steps: int = 0
    total_steps: int = 0
    can_cancel: bool = False


class CancelInterventionCommand(ValueModel):
    request_id: Identifier


class ProposalStamp(ValueModel):
    event_id: Identifier
    epoch: int
    npc_id: Identifier
    knowledge_version: int
    fact_version: int
    expires_at_ms: int
