"""An optional grounding effort changes only its outbound request, never the model."""

import json
from typing import Any

import httpx
import pytest
from choice.ai import AIConfig, LLMProvider


@pytest.mark.asyncio
@pytest.mark.parametrize("effort", [None, "none", "low", "high", "max"])
async def test_grounding_effort_is_explicit_and_isolated_from_other_roles(
    effort: str | None,
) -> None:
    env = {
        "CHOICE_LLM_API_KEY": "fixture-secret",
        "CHOICE_LLM_BASE_URL": "https://fixture.invalid/v1",
        "CHOICE_LLM_MODEL": "configured-model",
    }
    if effort is not None:
        env["CHOICE_LLM_GROUNDING_REASONING_EFFORT"] = effort
    sent: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 2, "total_tokens": 22},
            },
        )

    provider = LLMProvider(AIConfig.from_env(env).llm, transport=httpx.MockTransport(respond))
    schema = {"type": "object", "properties": {}, "additionalProperties": False}
    try:
        for role in ("goodwill_grounding", "goodwill_judge", "npc_dialogue"):
            result = await provider.complete(role, {}, "Return the requested JSON object.", schema)
            assert result.ok and result.model == "configured-model"
            assert result.usage.requests == 1 and result.usage.total_tokens == 22
    finally:
        await provider.aclose()
    assert len(sent) == 3
    assert all(body["model"] == "configured-model" for body in sent)
    if effort is None:
        assert "reasoning_effort" not in sent[0]
    else:
        assert sent[0]["reasoning_effort"] == effort
    assert all("reasoning_effort" not in body for body in sent[1:])


@pytest.mark.parametrize("setting", ["GROUNDING", "SCORING"])
def test_invalid_effort_fails_locally_without_echoing_its_value(setting: str) -> None:
    raw = "invalid-private-configuration"
    with pytest.raises(ValueError) as error:
        AIConfig.from_env({f"CHOICE_LLM_{setting}_REASONING_EFFORT": raw})
    assert raw not in str(error.value)


@pytest.mark.asyncio
@pytest.mark.parametrize("effort", [None, "none", "low", "high", "max"])
async def test_scoring_effort_is_independent_and_only_sent_to_scoring_roles(
    effort: str | None,
) -> None:
    env = {
        "CHOICE_LLM_API_KEY": "fixture-secret",
        "CHOICE_LLM_BASE_URL": "https://fixture.invalid/v1",
        "CHOICE_LLM_MODEL": "configured-model",
        "CHOICE_LLM_GROUNDING_REASONING_EFFORT": "high",
    }
    if effort is not None:
        env["CHOICE_LLM_SCORING_REASONING_EFFORT"] = effort
    sent: dict[str, dict[str, Any]] = {}

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        sent[role] = body
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 2, "total_tokens": 22},
            },
        )

    config = AIConfig.from_env(env)
    provider = LLMProvider(config.llm, transport=httpx.MockTransport(respond))
    schema = {"type": "object", "properties": {}, "additionalProperties": False}
    expected = {
        "goodwill_judge": effort,
        "goodwill_judge:source_bound": effort,
        "goodwill_judge:source_balance": effort,
        "goodwill_grounding": "high",
        "goodwill_grounding:polarity_batch_probe": "high",
        "detection_verifier": None,
        "npc_dialogue": None,
        "administrator": None,
        "event_generator": None,
    }
    try:
        for role in expected:
            result = await provider.complete(role, {}, "Return the requested JSON object.", schema)
            assert result.ok and result.model == "configured-model"
            assert result.usage.requests == 1 and result.usage.total_tokens == 22
    finally:
        await provider.aclose()
    assert set(sent) == set(expected)
    for role, configured in expected.items():
        body = sent[role]
        assert body["model"] == "configured-model"
        if configured is None:
            assert "reasoning_effort" not in body
        else:
            assert body["reasoning_effort"] == configured
