"""Shared immutable values for domain modules, without world-state dependencies."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field

Identifier = Annotated[str, Field(min_length=1, max_length=128, pattern=r"^[\w.:-]+$")]
Text = Annotated[str, Field(min_length=1, max_length=4000)]
Score = Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]
Coordinate = Annotated[float, Field(ge=0, le=10000, allow_inf_nan=False)]
type ItemKind = Literal["tea", "bench", "water", "watering_can"]


class ValueModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, frozen=True)


class FactProposal(ValueModel):
    """Ordered world evidence proposed by pure modules for the authority to validate."""

    id: Identifier
    kind: Annotated[str, Field(min_length=1, max_length=64)]
    text: Text
    source: Identifier
    actor_ids: list[Identifier] = Field(default_factory=list, max_length=128)
    x: Coordinate
    y: Coordinate
    listener_ids: list[Identifier] | None = Field(default=None, max_length=128)
    public: bool = True
    evidence_ids: list[Identifier] = Field(default_factory=list, max_length=256)
    time_ms: int | None = Field(default=None, ge=0)
