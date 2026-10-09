"""No implicit paid or scripted calls from a missing configuration."""

import socket

import httpx2
import pytest
from choice.ai import (
    AIConfig,
    FailureCode,
    JevDecisionProvider,
    LLMProvider,
    ProviderConfig,
    ScriptedDecisionProvider,
    ScriptedLLMProvider,
    create_providers,
)


@pytest.mark.asyncio
async def test_missing_config_reports_unconfigured_instead_of_a_fake_decision() -> None:
    config = AIConfig.from_env({})
    providers = create_providers(config)
    try:
        result = await providers.decision.choose(
            {"npc_id": "lin"}, "What should NPC lin do?", ["wait"]
        )
        completion = await providers.llm.complete(
            "dialogue:lin",
            {},
            "Speak.",
            {
                "type": "object",
                "properties": {},
                "additionalProperties": False,
            },
        )
    finally:
        await providers.aclose()
    assert config.ai_mode == providers.mode == "unconfigured"
    assert result.payload is None and completion.payload is None
    assert result.failure is not None and result.failure.code == FailureCode.UNCONFIGURED
    assert result.usage.requests == completion.usage.requests == 0


@pytest.mark.asyncio
async def test_fixture_provider_is_explicit_and_never_invents_an_exhausted_script_response() -> (
    None
):
    scripted = ScriptedDecisionProvider(["wait"])
    first = await scripted.choose({"npc_id": "lin"}, "What should NPC lin do?", ["wait"])
    exhausted = await scripted.choose({"npc_id": "lin"}, "What should NPC lin do?", ["wait"])
    default = create_providers(
        AIConfig.from_env({"CHOICE_JEV_API_KEY": "secret-configuration-value"})
    )
    explicit = create_providers(AIConfig.from_env({"CHOICE_AI_MODE": "fixture"}))
    try:
        assert first.payload == "wait" and first.provider == "fixture"
        assert exhausted.payload is None and exhausted.failure is not None
        assert default.mode == "unconfigured"
        assert explicit.mode == "fixture" and isinstance(
            explicit.decision, ScriptedDecisionProvider
        )
    finally:
        await default.aclose()
        await explicit.aclose()


@pytest.mark.asyncio
async def test_partial_live_config_keeps_both_providers_unconfigured() -> None:
    async def respond(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError("An incomplete live configuration must not make a request.")

    providers = create_providers(
        AIConfig.from_env(
            {
                "CHOICE_AI_MODE": "live",
                "CHOICE_JEV_API_KEY": "jev-test-secret",
                "CHOICE_JEV_BASE_URL": "https://jev.invalid",
            }
        ),
        jev_transport=httpx2.MockTransport(respond),
    )
    try:
        result = await providers.decision.choose(
            {"npc_id": "lin"}, "What should NPC lin do?", ["wait"]
        )
    finally:
        await providers.aclose()
    assert providers.mode == "unconfigured"
    assert result.failure is not None and result.failure.code == FailureCode.UNCONFIGURED
    assert result.usage.requests == 0


@pytest.mark.asyncio
async def test_direct_adapters_with_missing_config_return_unconfigured() -> None:
    jev = JevDecisionProvider(ProviderConfig())
    llm = LLMProvider(ProviderConfig())
    try:
        decision = await jev.choose({}, "What should NPC lin do?", ["wait"])
        completion = await llm.complete("npc:lin", {}, "Speak.", {"type": "object"})
    finally:
        await jev.aclose()
        await llm.aclose()
    assert decision.failure is not None and decision.failure.code == FailureCode.UNCONFIGURED
    assert completion.failure is not None and completion.failure.code == FailureCode.UNCONFIGURED
    assert decision.usage.requests == completion.usage.requests == 0


def test_provider_tests_reject_external_dns_before_any_connection() -> None:
    with pytest.raises(AssertionError, match="External network is disabled"):
        socket.getaddrinfo("api.typesafe.ai", 443)


@pytest.mark.asyncio
async def test_scripted_completion_uses_the_same_schema_boundary_without_remote_resolution() -> (
    None
):
    scripted = ScriptedLLMProvider([{"text": "hello"}])
    result = await scripted.complete(
        "npc:lin",
        {},
        "Speak.",
        {
            "type": "object",
            "properties": {"text": {"$ref": "https://remote.invalid/schema"}},
            "required": ["text"],
            "additionalProperties": False,
        },
    )
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_REQUEST
    valid = await scripted.complete(
        "npc:lin",
        {},
        "Speak.",
        {
            "type": "object",
            "properties": {"text": {"type": "string"}},
            "required": ["text"],
            "additionalProperties": False,
        },
    )
    assert valid.ok and valid.payload == {"text": "hello"}
