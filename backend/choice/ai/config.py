"""Explicit provider configuration. Secrets never belong in model state."""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, cast
from urllib.parse import urlsplit

AIMode = Literal["unconfigured", "live", "fixture"]
GoodwillProfile = Literal["grounded_text", "source_bound", "source_reviewed"]
OutputTokenParameter = Literal["max_tokens", "max_completion_tokens"]
ReasoningEffort = Literal["none", "low", "high", "max"]
# Sources (evidence and memory records) one fact-grounding review may receive.
# Above every frozen grounding audit input (at most 208), so those stay complete.
GROUNDING_MAX_SOURCES = 256


@dataclass(frozen=True)
class ProviderConfig:
    api_key: str = field(default="", repr=False)
    base_url: str = ""
    model: str = ""
    timeout_seconds: float = 30.0
    max_concurrency: int = 4
    max_attempts: int = 3
    max_context_bytes: int = 64_000
    max_output_tokens: int = 8192
    default_output_tokens: int = 1024
    max_queue_size: int = 32
    quota_window_seconds: float = 60.0
    max_requests_per_window: int = 120
    max_tokens_per_window: int = 120_000
    output_token_parameter: OutputTokenParameter = "max_tokens"
    grounding_reasoning_effort: ReasoningEffort | None = None
    scoring_reasoning_effort: ReasoningEffort | None = None
    grounding_max_sources: int = GROUNDING_MAX_SOURCES

    def __post_init__(self) -> None:
        if not math.isfinite(self.timeout_seconds) or not 0 < self.timeout_seconds <= 300:
            raise ValueError("Provider timeout must be positive, finite and at most 300 seconds.")
        if type(self.max_concurrency) is not int or not 1 <= self.max_concurrency <= 64:
            raise ValueError("Provider concurrency must be between 1 and 64.")
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 5:
            raise ValueError("Provider attempts must be between 1 and 5.")
        if type(self.max_context_bytes) is not int or not 1 <= self.max_context_bytes <= 2_000_000:
            raise ValueError("Provider context limit must be between 1 and 2000000 bytes.")
        for count in (self.max_output_tokens, self.default_output_tokens):
            if type(count) is not int or not 1 <= count <= 100_000:
                raise ValueError("Provider output token limits must be between 1 and 100000.")
        if type(self.max_queue_size) is not int or not 0 <= self.max_queue_size <= 1024:
            raise ValueError("Provider queue size must be between 0 and 1024.")
        if (
            not math.isfinite(self.quota_window_seconds)
            or not 0 < self.quota_window_seconds <= 3600
        ):
            raise ValueError("Provider quota window must be positive and at most 3600 seconds.")
        if (
            type(self.max_requests_per_window) is not int
            or not 1 <= self.max_requests_per_window <= 100_000
        ):
            raise ValueError("Provider request limit must be between 1 and 100000.")
        if (
            type(self.max_tokens_per_window) is not int
            or not 1 <= self.max_tokens_per_window <= 100_000_000
        ):
            raise ValueError("Provider token limit must be between 1 and 100000000.")
        if self.output_token_parameter not in ("max_tokens", "max_completion_tokens"):
            raise ValueError("LLM output parameter must be max_tokens or max_completion_tokens.")
        if self.grounding_reasoning_effort not in (None, "none", "low", "high", "max"):
            raise ValueError("Grounding reasoning effort must be none, low, high or max.")
        if self.scoring_reasoning_effort not in (None, "none", "low", "high", "max"):
            raise ValueError("Scoring reasoning effort must be none, low, high or max.")
        if (
            type(self.grounding_max_sources) is not int
            or not 1 <= self.grounding_max_sources <= 1_000_000
        ):
            raise ValueError("Grounding source limit must be between 1 and 1000000.")
        if self.api_key and (
            not self.api_key.isascii() or not self.api_key.isprintable() or " " in self.api_key
        ):
            raise ValueError("Provider API key must be printable ASCII without whitespace.")
        if self.api_key and (self.api_key in self.base_url or self.api_key in self.model):
            raise ValueError("Provider credentials cannot be part of its URL or model identifier.")
        if self.base_url:
            url = urlsplit(self.base_url)
            if (
                url.scheme not in ("http", "https")
                or not url.netloc
                or url.username
                or url.password
                or url.query
                or url.fragment
            ):
                raise ValueError(
                    "Provider base URL must be HTTP(S), without credentials, query or fragment."
                )

    @property
    def configured(self) -> bool:
        return bool(self.api_key.strip() and self.base_url.strip() and self.model.strip())


@dataclass(frozen=True)
class AIConfig:
    mode: AIMode = "unconfigured"
    jev: ProviderConfig = field(default_factory=ProviderConfig)
    llm: ProviderConfig = field(default_factory=ProviderConfig)
    goodwill_profile: GoodwillProfile = "grounded_text"

    def __post_init__(self) -> None:
        if self.mode not in ("unconfigured", "live", "fixture"):
            raise ValueError("CHOICE_AI_MODE must be unconfigured, live or fixture.")
        if self.goodwill_profile not in ("grounded_text", "source_bound", "source_reviewed"):
            raise ValueError(
                "CHOICE_GOODWILL_PROFILE must be grounded_text, source_bound or source_reviewed."
            )

    @property
    def ai_mode(self) -> AIMode:
        if self.mode == "live" and not (self.jev.configured and self.llm.configured):
            return "unconfigured"
        return self.mode

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> "AIConfig":
        env = os.environ if environ is None else environ

        def value(name: str, default: str = "") -> str:
            return env.get(name, "").strip() or default

        mode = value("CHOICE_AI_MODE", "unconfigured")
        if mode not in ("unconfigured", "live", "fixture"):
            raise ValueError("CHOICE_AI_MODE must be unconfigured, live or fixture.")

        def setting(prefix: str, name: str, default: str) -> str:
            return value(f"CHOICE_{prefix}_{name}", value(f"CHOICE_AI_{name}", default))

        def integer(prefix: str, name: str, default: int) -> int:
            try:
                return int(setting(prefix, name, str(default)))
            except ValueError:
                raise ValueError(f"Invalid numeric AI {name} configuration.") from None

        def number(prefix: str, name: str, default: float) -> float:
            try:
                return float(setting(prefix, name, str(default)))
            except ValueError:
                raise ValueError(f"Invalid numeric AI {name} configuration.") from None

        def llm_integer(name: str, default: int) -> int:
            # LLM-only settings have no shared CHOICE_AI_ fallback.
            try:
                return int(value(f"CHOICE_LLM_{name}", str(default)))
            except ValueError:
                raise ValueError(f"Invalid numeric AI {name} configuration.") from None

        def provider(prefix: str, base_url: str = "", model: str = "") -> ProviderConfig:
            return ProviderConfig(
                api_key=value(f"CHOICE_{prefix}_API_KEY"),
                base_url=value(f"CHOICE_{prefix}_BASE_URL", base_url),
                model=value(f"CHOICE_{prefix}_MODEL", model),
                timeout_seconds=number(prefix, "TIMEOUT_SECONDS", 30),
                max_concurrency=integer(prefix, "MAX_CONCURRENCY", 4),
                max_attempts=integer(prefix, "MAX_ATTEMPTS", 3),
                max_queue_size=integer(prefix, "MAX_QUEUE_SIZE", 32),
                quota_window_seconds=number(prefix, "QUOTA_WINDOW_SECONDS", 60),
                max_requests_per_window=integer(prefix, "MAX_REQUESTS_PER_WINDOW", 120),
                max_tokens_per_window=integer(prefix, "MAX_TOKENS_PER_WINDOW", 120_000),
                max_context_bytes=integer(prefix, "MAX_CONTEXT_BYTES", 64_000),
                max_output_tokens=integer(prefix, "MAX_OUTPUT_TOKENS", 8192),
                default_output_tokens=integer(prefix, "DEFAULT_OUTPUT_TOKENS", 1024),
                output_token_parameter=cast(
                    OutputTokenParameter, setting(prefix, "OUTPUT_TOKEN_PARAMETER", "max_tokens")
                ),
                grounding_reasoning_effort=cast(
                    ReasoningEffort | None,
                    value("CHOICE_LLM_GROUNDING_REASONING_EFFORT") or None
                    if prefix == "LLM"
                    else None,
                ),
                scoring_reasoning_effort=cast(
                    ReasoningEffort | None,
                    value("CHOICE_LLM_SCORING_REASONING_EFFORT") or None
                    if prefix == "LLM"
                    else None,
                ),
                grounding_max_sources=llm_integer("GROUNDING_MAX_SOURCES", GROUNDING_MAX_SOURCES)
                if prefix == "LLM"
                else GROUNDING_MAX_SOURCES,
            )

        jev = provider("JEV", "https://api.typesafe.ai", "jev-1.13.0")
        llm = provider("LLM")
        return cls(
            cast(AIMode, mode),
            jev,
            llm,
            cast(GoodwillProfile, value("CHOICE_GOODWILL_PROFILE", "grounded_text")),
        )
