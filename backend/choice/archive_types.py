"""Stored provenance is independent of the currently installed providers."""

from typing import Literal

from pydantic import Field

from choice.values import Identifier, Text, ValueModel


class ArchiveDependency(ValueModel):
    name: Text
    version: str | None = None
    status: Literal["available", "missing", "unknown"] = "available"


class ModelPolicy(ValueModel):
    decision: Literal["created_with_current", "use_current_models", "unknown"] = "unknown"
    configured_labels: dict[str, str | None] = Field(default_factory=dict)
    reported_labels: dict[str, str] = Field(default_factory=dict)
    configured_reasoning_efforts: dict[str, Literal["none", "low", "high", "max"] | None] = Field(
        default_factory=dict
    )
    resolved_revision: str | None = None
    verification: Literal["unverified_alias", "fixture", "unconfigured", "unknown"] = "unknown"


class PolicyRevision(ValueModel):
    revision: int = Field(ge=1)
    policy: ModelPolicy
    implementation_digest: str
    prompt_versions: dict[str, str]
    evaluation_version: str
    request_id: Identifier | None = None
    simulation_time_ms: int = Field(ge=0)
    event_epoch: int = Field(ge=1)


class ArchiveProvenance(ValueModel):
    original_format_version: Literal[1, 2]
    history_status: Literal["recorded", "legacy_unknown"]
    runtime_version: str | None = None
    original_content_digest: str
    template_version: str | None = None
    resource_versions: list[ArchiveDependency] = Field(default_factory=list)
    historical_prompt_versions: dict[str, str] = Field(default_factory=dict)
    historical_evaluation_version: str | None = None
    historical_model_labels: list[dict[str, str | None]] = Field(default_factory=list)
    policies: list[PolicyRevision] = Field(default_factory=list)
    continuation_required: bool = False
    blocked_reason: str | None = None


class ArchiveVersioning(ValueModel):
    format_version: Literal[2] = 2
    history_status: Literal["recorded", "legacy_unknown"]
    continuation_status: Literal["ready", "decision_required", "missing_dependencies", "archived"]
    message: Text
    dependencies: list[ArchiveDependency]
    model_policy: ModelPolicy
    policy_revision: int = Field(default=0, ge=0)


class VersionPolicyCommand(ValueModel):
    request_id: Identifier
    decision: Literal["use_current_models"]
