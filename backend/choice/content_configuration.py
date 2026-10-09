"""Versioned content declarations for mechanisms the runtime actually supports."""

from collections.abc import Mapping
from typing import Annotated, Literal

from pydantic import Field, field_validator, model_validator

from choice.values import Text, ValueModel

type Capability = Literal[
    "move",
    "use",
    "speak",
    "respond",
    "delivery",
    "transition_weather",
    "publish_invitation",
    "open_resource_discussion",
    "social_choice",
    "timed_seat",
    "rest",
    "water_plant",
]
type ModuleName = Literal[
    "movement",
    "facilities",
    "conversation",
    "delivery",
    "weather",
    "traffic",
    "social",
    "needs",
    "ecology",
]
type GeneratedField = Literal[
    "title",
    "description",
    "npc.name",
    "npc.activity",
    "npc.observable",
    "npc.goals",
    "npc.traits",
    "npc.memories",
    "npc.relations",
    "association_tags",
]
type ContentVersion = Annotated[str, Field(pattern=r"^\d+(?:\.\d+){0,2}$", max_length=32)]

MODULE_DEPENDENCIES: Mapping[ModuleName, frozenset[ModuleName]] = {
    "movement": frozenset(),
    "facilities": frozenset({"movement"}),
    "conversation": frozenset({"movement"}),
    "delivery": frozenset({"movement", "facilities"}),
    "weather": frozenset({"movement", "facilities"}),
    "traffic": frozenset({"movement", "facilities"}),
    "social": frozenset({"movement", "facilities", "conversation", "delivery"}),
    "needs": frozenset({"movement", "facilities", "conversation"}),
    "ecology": frozenset({"movement", "facilities", "delivery"}),
}
CAPABILITY_MODULES: Mapping[Capability, ModuleName] = {
    "move": "movement",
    "use": "facilities",
    "speak": "conversation",
    "respond": "conversation",
    "delivery": "delivery",
    "transition_weather": "weather",
    "publish_invitation": "social",
    "open_resource_discussion": "social",
    "social_choice": "social",
    "timed_seat": "social",
    "rest": "needs",
    "water_plant": "ecology",
}
GENERATED_FIELDS: tuple[GeneratedField, ...] = (
    "title",
    "description",
    "npc.name",
    "npc.activity",
    "npc.observable",
    "npc.goals",
    "npc.traits",
    "npc.memories",
    "npc.relations",
    "association_tags",
)


class SceneTime(ValueModel):
    """Calendar context; elapsed simulation time still starts at zero."""

    season: Literal["春", "夏", "秋", "冬"] = "秋"
    day: int = Field(default=1, ge=1, le=366)
    hour: int = Field(default=15, ge=0, le=23)
    minute: int = Field(default=0, ge=0, le=59)


class ModuleConfiguration(ValueModel):
    name: ModuleName
    version: Literal["1"] = "1"
    dependencies: list[ModuleName] = Field(default_factory=list, max_length=4)

    @model_validator(mode="after")
    def valid_dependencies(self) -> "ModuleConfiguration":
        actual = set(self.dependencies)
        if len(actual) != len(self.dependencies) or actual != MODULE_DEPENDENCIES[self.name]:
            raise ValueError(f"模块 {self.name} 必须完整声明当前版本的依赖。")
        return self


class GenerationPolicy(ValueModel):
    """Only these existing content fields may be changed by the generator."""

    schema_version: Literal[1] = 1
    fields: list[GeneratedField] = Field(
        default_factory=lambda: list(GENERATED_FIELDS), min_length=1, max_length=10
    )
    max_memories_per_npc: int = Field(default=4, ge=1, le=12)
    max_goals_per_npc: int = Field(default=4, ge=1, le=8)
    max_traits_per_npc: int = Field(default=4, ge=1, le=8)
    guidance: Text = "请围绕模板的普通生活议题，描写中文人物与有来源的日常经历。"

    @field_validator("fields")
    @classmethod
    def unique_fields(cls, values: list[GeneratedField]) -> list[GeneratedField]:
        if len(set(values)) != len(values):
            raise ValueError("可生成字段不能重复。")
        return values


def baseline_modules(*, delivery: bool = False) -> list[ModuleConfiguration]:
    names: list[ModuleName] = ["movement", "facilities", "conversation"]
    if delivery:
        names.append("delivery")
    return [
        ModuleConfiguration(name=name, dependencies=sorted(MODULE_DEPENDENCIES[name]))
        for name in names
    ]


def baseline_capabilities(*, delivery: bool = False) -> list[Capability]:
    values: list[Capability] = ["move", "use", "speak", "respond"]
    if delivery:
        values.append("delivery")
    return values
