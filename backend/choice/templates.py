"""Configurable ordinary scenes; templates are validated before a session starts."""

from collections.abc import Mapping
from pathlib import Path
from typing import Any, Literal
from uuid import uuid4

from pydantic import Field, ValidationError, model_validator

from choice.content_configuration import (
    CAPABILITY_MODULES,
    Capability,
    ContentVersion,
    GenerationPolicy,
    ModuleConfiguration,
    SceneTime,
    baseline_capabilities,
    baseline_modules,
)
from choice.life import LifeSystem
from choice.life_types import LifeConfiguration
from choice.models import (
    EnvironmentSource,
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
from choice.social import SocialSystem
from choice.social_types import SocialPolicy, SocialState
from choice.traffic_types import TrafficDefinition, TrafficState


class EventTemplate(ValueModel):
    template_id: Identifier
    template_version: ContentVersion = "1.0"
    content_schema_version: Literal[1] = 1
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
    time_of_day: SceneTime = Field(default_factory=SceneTime)
    topics: list[Text] = Field(default_factory=lambda: ["普通生活"], min_length=1, max_length=8)
    capabilities: list[Capability] = Field(
        default_factory=baseline_capabilities, min_length=1, max_length=16
    )
    modules: list[ModuleConfiguration] = Field(default_factory=baseline_modules, max_length=16)
    generation: GenerationPolicy | None = None
    life: LifeConfiguration | None = None
    traffic: TrafficDefinition | None = None
    social: SocialPolicy | None = None

    @model_validator(mode="before")
    @classmethod
    def legacy_capability_defaults(cls, value: Any) -> Any:
        # Older hand-authored definitions had these mechanisms implicitly.
        # Once either declaration is supplied, its strict dependencies apply.
        if isinstance(value, Mapping):
            data = dict(value)
            if "capabilities" not in data:
                data["capabilities"] = ["move", "use", "speak", "respond"]
                if data.get("supply_sources"):
                    data["capabilities"].append("delivery")
            if "modules" not in data:
                declared = data["capabilities"]
                data["modules"] = [
                    module.model_dump()
                    for module in baseline_modules(
                        delivery=isinstance(declared, list) and "delivery" in declared
                    )
                ]
            return data
        return value

    @model_validator(mode="after")
    def valid_initial_world(self) -> "EventTemplate":
        if not self.loss_threshold < self.initial_m < self.win_threshold:
            raise ValueError("初始 M 必须严格位于失败与胜利阈值之间。")
        enabled = {module.name for module in self.modules}
        if len(enabled) != len(self.modules):
            raise ValueError("可选模块不能重复。")
        if len(set(self.capabilities)) != len(self.capabilities):
            raise ValueError("能力不能重复。")
        for module in self.modules:
            if not set(module.dependencies) <= enabled:
                raise ValueError(f"模块 {module.name} 缺少已启用的依赖。")
        for capability in self.capabilities:
            if CAPABILITY_MODULES[capability] not in enabled:
                raise ValueError(f"能力 {capability} 缺少对应模块依赖。")
        if "delivery" in self.capabilities and not self.supply_sources:
            raise ValueError("配送能力必须声明真实供给点和库存。")
        if (self.life is not None and self.life.weather is not None) != ("weather" in enabled):
            raise ValueError("天气模块必须与已有来源的生活天气配置同时声明。")
        if (self.life is not None and self.life.needs is not None) != ("needs" in enabled):
            raise ValueError("需要模块必须与人物已有需要和实际恢复过程同时声明。")
        if (self.life is not None and self.life.ecology is not None) != ("ecology" in enabled):
            raise ValueError("生态模块必须与已有设施的单一植物和真实照料过程同时声明。")
        if (self.traffic is not None) != ("traffic" in enabled):
            raise ValueError("有限通路模块必须与完整路网配置同时声明。")
        if (self.social is not None) != ("social" in enabled):
            raise ValueError("社会模块必须与已有来源、活动和资源权限同时声明。")
        if self.traffic is not None:
            self.traffic.validate_entities(
                {
                    **{item.id: (item.x, item.y) for item in self.npcs},
                    **{item.id: (item.x, item.y) for item in self.props},
                    **{item.id: (item.x, item.y) for item in self.supply_sources},
                },
                self.width,
                self.height,
            )
        known_sources = (
            {npc.id for npc in self.npcs}
            | {prop.id for prop in self.props}
            | {source.id for source in self.supply_sources}
        )
        memories = [memory for npc in self.npcs for memory in npc.memories]
        if len({memory.id for memory in memories}) != len(memories):
            raise ValueError("模板中的记忆身份必须唯一。")
        known_sources |= {memory.id for memory in memories}
        entity_ids = (
            {npc.id for npc in self.npcs}
            | {prop.id for prop in self.props}
            | {source.id for source in self.supply_sources}
        )
        if entity_ids & {memory.id for memory in memories}:
            raise ValueError("记忆与人物、设施的身份不能重复。")
        for memory in memories:
            if memory.source not in known_sources:
                raise ValueError("记忆来源必须引用本事件内已有的人物、设施或记录。")
        for npc in self.npcs:
            if npc.intent is not None or npc.known_fact_ids or npc.knowledge_version:
                raise ValueError("初始人物不能包含运行时提议或认知版本。")
            if not set(npc.suspicion.evidence_ids) <= {memory.id for memory in npc.memories}:
                raise ValueError("怀疑证据必须来自该人物自己的记忆。")
            own_records = {memory.id for memory in npc.memories}
            available = entity_ids | own_records
            for memory in npc.memories:
                if memory.source not in available or not set(memory.evidence_ids) <= available:
                    raise ValueError("初始记忆不能引用别人的私有记录或事件外来源。")
                if memory.simulation_time_ms != 0:
                    raise ValueError("初始记忆的模拟时间必须为零；过去经历由文字说明。")
                if len(set(memory.evidence_ids)) != len(memory.evidence_ids):
                    raise ValueError("记忆依据不能重复。")
                if memory.kind == "inference" and not memory.evidence_ids:
                    raise ValueError("推断记忆必须声明已有来源依据。")
            references = {
                memory.id: ({memory.source} | set(memory.evidence_ids)) & own_records
                for memory in npc.memories
            }
            while references:
                independent = {key for key, dependencies in references.items() if not dependencies}
                if not independent:
                    raise ValueError("初始记忆来源不能形成循环或引用自己。")
                references = {
                    key: dependencies - independent
                    for key, dependencies in references.items()
                    if key not in independent
                }
        if any(prop.version for prop in self.props) or any(
            any(source.reserved.values()) for source in self.supply_sources
        ):
            raise ValueError("初始设施不能携带运行时版本或供给预留。")
        # Use the same state invariants at the definition and durable-commit boundaries.
        # Real event identities are UUID hex strings; preflight must reserve the
        # same namespace length or a valid-looking seed can fail on entry.
        self.instantiate(event_id="0" * 32)
        return self

    def instantiate(self, event_id: str | None = None) -> EventState:
        identity = event_id or uuid4().hex
        identities = {
            seed_id: f"{identity}:{seed_id}"
            for seed_id in (
                {npc.id for npc in self.npcs}
                | {prop.id for prop in self.props}
                | {source.id for source in self.supply_sources}
                | {memory.id for npc in self.npcs for memory in npc.memories}
            )
        }
        npcs: list[NPCState] = []
        for seed in self.npcs:
            memories = [
                Memory.model_validate(
                    {
                        **memory.model_dump(),
                        "id": f"{identity}:{memory.id}",
                        "source": identities.get(memory.source, f"{identity}:{memory.source}"),
                        "evidence_ids": [identities[key] for key in memory.evidence_ids],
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
        life_config = self.life.namespace(identity) if self.life is not None else None
        event = EventState(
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
            scoring_npc_ids=[identities[npc.id] for npc in self.npcs],
            life_config=life_config,
            social=SocialState(policy=self.social.bind(identity))
            if self.social is not None
            else SocialState(),
            traffic=TrafficState(definition=self.traffic.namespaced(identity))
            if self.traffic is not None
            else None,
            environment_sources=[
                EnvironmentSource(id=source.id, name=source.name, kind=source.kind)
                for source in life_config.weather.sources
            ]
            if life_config is not None and life_config.weather is not None
            else [],
        )
        if life_config is not None:
            LifeSystem(life_config).validate_world(event)
        if event.social.policy is not None:
            SocialSystem(event.social.policy).validate_policy(event)
        return event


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
