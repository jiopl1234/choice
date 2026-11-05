"""Provider ownership and explicit unconfigured behavior."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

import httpx
import httpx2

from ._calls import failed
from .config import GROUNDING_MAX_SOURCES, AIConfig, AIMode, GoodwillProfile
from .jev import JevDecisionProvider
from .llm import LLMProvider
from .scripted import ScriptedDecisionProvider, ScriptedLLMProvider
from .types import (
    CompletionProvider,
    DecisionProvider,
    FailureCode,
    ModelFailure,
    ModelResult,
    ProviderLimitsSnapshot,
    State,
)


class UnconfiguredDecisionProvider:
    async def choose(self, state: State, question: str, options: Sequence[str]) -> ModelResult[str]:
        return failed(
            "jev", "", ModelFailure(FailureCode.UNCONFIGURED, "Jev provider is not configured.")
        )

    async def aclose(self) -> None:
        pass


class UnconfiguredLLMProvider:
    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        return failed(
            "llm", "", ModelFailure(FailureCode.UNCONFIGURED, "LLM provider is not configured.")
        )

    async def aclose(self) -> None:
        pass


@dataclass
class AIProviders:
    decision: DecisionProvider
    llm: CompletionProvider
    mode: AIMode
    goodwill_profile: GoodwillProfile = "grounded_text"
    grounding_max_sources: int = GROUNDING_MAX_SOURCES

    def __post_init__(self) -> None:
        if self.goodwill_profile not in ("grounded_text", "source_bound", "source_reviewed"):
            raise ValueError("Unsupported goodwill profile.")

    def limits_snapshot(self) -> dict[str, ProviderLimitsSnapshot]:
        """Actual adapter counters; custom/fixture providers make no usage claims."""
        summaries: dict[str, ProviderLimitsSnapshot] = {}
        if isinstance(self.decision, JevDecisionProvider):
            summaries["jev"] = self.decision.limits_snapshot()
        if isinstance(self.llm, LLMProvider):
            summaries["llm"] = self.llm.limits_snapshot()
        return summaries

    async def aclose(self) -> None:
        try:
            await self.decision.aclose()
        finally:
            await self.llm.aclose()


def create_providers(
    config: AIConfig | None = None,
    *,
    jev_transport: httpx2.AsyncBaseTransport | None = None,
    llm_transport: httpx.AsyncBaseTransport | None = None,
) -> AIProviders:
    config = AIConfig.from_env() if config is None else config
    decision: DecisionProvider = UnconfiguredDecisionProvider()
    llm: CompletionProvider = UnconfiguredLLMProvider()
    if config.ai_mode == "live":
        if config.jev.configured:
            decision = JevDecisionProvider(config.jev, transport=jev_transport)
        if config.llm.configured:
            llm = LLMProvider(config.llm, transport=llm_transport)
    elif config.mode == "fixture":
        decision, llm = ScriptedDecisionProvider(), ScriptedLLMProvider()
    return AIProviders(
        decision,
        llm,
        config.ai_mode,
        config.goodwill_profile,
        grounding_max_sources=config.llm.grounding_max_sources,
    )
