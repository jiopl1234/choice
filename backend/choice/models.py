"""Validated state and the public observation contract."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator

Identifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[\w.:-]+$")]
Text = Annotated[str, Field(min_length=1, max_length=4000)]
Score = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]
Coordinate = Annotated[float, Field(ge=0, le=10000, allow_inf_nan=False)]


class ValueModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class Memory(ValueModel):
    id: Identifier
    kind: Literal["experience", "hearsay", "inference"]
    text: Text
    source: Identifier
    simulation_time_ms: int = Field(ge=0)


class Relation(ValueModel):
    trust: Score
    description: Text


class Suspicion(ValueModel):
    level: Score = 0.0
    evidence_ids: list[Identifier] = Field(default_factory=list)


class Observable(ValueModel):
    mood: Text
    detail: Text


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


class Prop(ValueModel):
    id: Identifier
    kind: Identifier
    name: Text
    x: Coordinate
    y: Coordinate
    capacity: int = Field(ge=1, le=1000)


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


class AIStatus(ValueModel):
    mode: Literal["unconfigured", "live", "fixture"]
    status: Literal["waiting", "ready", "unavailable"]
    message: Text


class EventState(ValueModel):
    schema_version: Literal[1] = 1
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

    @model_validator(mode="after")
    def isolated_and_valid_world(self) -> "EventState":
        npc_ids = {npc.id for npc in self.npcs}
        prop_ids = {prop.id for prop in self.props}
        if len(npc_ids) != len(self.npcs) or len(prop_ids) != len(self.props):
            raise ValueError("人物与设施的身份必须唯一。")
        if npc_ids & prop_ids:
            raise ValueError("人物与设施的身份不能重复。")
        for npc in self.npcs:
            if not set(npc.relations) <= npc_ids - {npc.id}:
                raise ValueError("关系只能引用本事件中的其他人物。")
        items: list[LimitedNPC | Prop] = [*self.npcs, *self.props]
        for item in items:
            if item.x > self.width or item.y > self.height:
                raise ValueError("人物与设施必须位于场景区域内。")
        if self.outcome == "failure" and self.simulation_mode != "stopped":
            raise ValueError("失败归档的事件必须停止推进。")
        return self


class EventSnapshot(ValueModel):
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
    m: Goodwill
    npcs: list[NPCState | LimitedNPC]
    props: list[Prop]
    dialogue: list[str]
    ai_status: AIStatus


class SessionState(ValueModel):
    paused: bool = False
    closed: bool = False
    revision: int = Field(default=0, ge=0)
    sequence: int = Field(default=0, ge=0)
    focus_event_id: Identifier | None = None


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
    status: Literal["unavailable"] = "unavailable"
    message: Text
