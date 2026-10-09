"""Configurable ordinary scenes; templates are validated before a session starts."""

from pathlib import Path
from uuid import uuid4

from pydantic import Field, ValidationError, model_validator

from choice.models import (
    EventState,
    Goodwill,
    Identifier,
    Memory,
    NPCState,
    Prop,
    SupplySource,
    Text,
    ValueModel,
)


class EventTemplate(ValueModel):
    template_id: Identifier
    title: Text
    description: Text
    region: Text
    width: float = Field(ge=1, le=10000, allow_inf_nan=False)
    height: float = Field(ge=1, le=10000, allow_inf_nan=False)
    initial_m: float = Field(ge=0, le=100, allow_inf_nan=False)
    win_threshold: float = Field(ge=0, le=100, allow_inf_nan=False)
    loss_threshold: float = Field(ge=0, le=100, allow_inf_nan=False)
    npcs: list[NPCState] = Field(min_length=1, max_length=100)
    props: list[Prop] = Field(min_length=1, max_length=100)
    supply_sources: list[SupplySource] = Field(default_factory=list, max_length=100)

    @model_validator(mode="after")
    def valid_initial_world(self) -> "EventTemplate":
        if not self.loss_threshold < self.initial_m < self.win_threshold:
            raise ValueError("初始 M 必须严格位于失败与胜利阈值之间。")
        known_sources = (
            {npc.id for npc in self.npcs}
            | {prop.id for prop in self.props}
            | {source.id for source in self.supply_sources}
        )
        memories = [memory for npc in self.npcs for memory in npc.memories]
        if len({memory.id for memory in memories}) != len(memories):
            raise ValueError("模板中的记忆身份必须唯一。")
        known_sources |= {memory.id for memory in memories}
        for memory in memories:
            if memory.source not in known_sources:
                raise ValueError("记忆来源必须引用本事件内已有的人物、设施或记录。")
        for npc in self.npcs:
            if npc.intent is not None or npc.known_fact_ids or npc.knowledge_version:
                raise ValueError("初始人物不能包含运行时提议或认知版本。")
            if not set(npc.suspicion.evidence_ids) <= {memory.id for memory in npc.memories}:
                raise ValueError("怀疑证据必须来自该人物自己的记忆。")
        # Use the same state invariants at the definition and durable-commit boundaries.
        # Real event identities are UUID hex strings; preflight must reserve the
        # same namespace length or a valid-looking seed can fail on entry.
        self.instantiate(event_id="0" * 32)
        return self

    def instantiate(self, event_id: str | None = None) -> EventState:
        identity = event_id or uuid4().hex
        identities = {npc.id: f"{identity}:{npc.id}" for npc in self.npcs}
        npcs: list[NPCState] = []
        for seed in self.npcs:
            memories = [
                Memory.model_validate(
                    {
                        **memory.model_dump(),
                        "id": f"{identity}:{memory.id}",
                        "source": identities.get(memory.source, f"{identity}:{memory.source}"),
                    }
                )
                for memory in seed.memories
            ]
            npcs.append(
                NPCState.model_validate(
                    {
                        **seed.model_dump(),
                        "id": identities[seed.id],
                        "memories": memories,
                        "relations": {
                            identities.get(key, key): relation.model_dump()
                            for key, relation in seed.relations.items()
                        },
                        "suspicion": {
                            "level": seed.suspicion.level,
                            "evidence_ids": [
                                f"{identity}:{key}" for key in seed.suspicion.evidence_ids
                            ],
                        },
                    }
                )
            )
        props = [
            Prop.model_validate(
                {
                    **prop.model_dump(),
                    "id": f"{identity}:{prop.id}",
                    "occupants": [identities.get(key, key) for key in prop.occupants],
                }
            )
            for prop in self.props
        ]
        return EventState(
            event_id=identity,
            template_id=self.template_id,
            title=self.title,
            description=self.description,
            region=self.region,
            width=self.width,
            height=self.height,
            m=Goodwill(
                value=self.initial_m,
                win_threshold=self.win_threshold,
                loss_threshold=self.loss_threshold,
                pending=True,
                reason="初始条件；尚未取得 AI 语义评估。",
            ),
            npcs=npcs,
            props=props,
            supply_sources=[
                SupplySource.model_validate(
                    {**source.model_dump(), "id": f"{identity}:{source.id}"}
                )
                for source in self.supply_sources
            ],
        )


class TemplateCatalog(ValueModel):
    events: list[EventTemplate] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def unique_templates(self) -> "TemplateCatalog":
        if len({template.template_id for template in self.events}) != len(self.events):
            raise ValueError("事件模板的身份必须唯一。")
        return self


def load_templates(path: Path | None = None) -> dict[str, EventTemplate]:
    location = path or Path(__file__).parent / "data" / "ordinary_day.json"
    try:
        catalog = TemplateCatalog.model_validate_json(location.read_text(encoding="utf-8"))
    except (OSError, ValidationError) as error:
        raise ValueError(f"事件模板无效：{location.name}；{error}") from error
    return {event.template_id: event for event in catalog.events}
