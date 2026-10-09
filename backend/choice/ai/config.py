"""Explicit provider configuration. Secrets never belong in model state."""

import math
import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal, cast
from urllib.parse import urlsplit

AIMode = Literal["unconfigured", "live", "fixture"]


@dataclass(frozen=True)
class ProviderConfig:
    api_key: str = field(default="", repr=False)
    base_url: str = ""
    model: str = ""
    timeout_seconds: float = 30.0
    max_concurrency: int = 4
    max_attempts: int = 3

    def __post_init__(self) -> None:
        if not math.isfinite(self.timeout_seconds) or not 0 < self.timeout_seconds <= 300:
            raise ValueError("Provider timeout must be positive, finite and at most 300 seconds.")
        if type(self.max_concurrency) is not int or not 1 <= self.max_concurrency <= 64:
            raise ValueError("Provider concurrency must be between 1 and 64.")
        if type(self.max_attempts) is not int or not 1 <= self.max_attempts <= 5:
            raise ValueError("Provider attempts must be between 1 and 5.")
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

    def __post_init__(self) -> None:
        if self.mode not in ("unconfigured", "live", "fixture"):
            raise ValueError("CHOICE_AI_MODE must be unconfigured, live or fixture.")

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
        try:
            timeout = float(value("CHOICE_AI_TIMEOUT_SECONDS", "30"))
            concurrency = int(value("CHOICE_AI_MAX_CONCURRENCY", "4"))
            attempts = int(value("CHOICE_AI_MAX_ATTEMPTS", "3"))
        except ValueError:
            raise ValueError(
                "Invalid numeric AI timeout, concurrency or attempts configuration."
            ) from None
        jev = ProviderConfig(
            value("CHOICE_JEV_API_KEY"),
            value("CHOICE_JEV_BASE_URL", "https://api.typesafe.ai"),
            value("CHOICE_JEV_MODEL", "jev-1.13.0"),
            timeout,
            concurrency,
            attempts,
        )
        llm = ProviderConfig(
            value("CHOICE_LLM_API_KEY"),
            value("CHOICE_LLM_BASE_URL"),
            value("CHOICE_LLM_MODEL"),
            timeout,
            concurrency,
            attempts,
        )
        return cls(cast(AIMode, mode), jev, llm)
