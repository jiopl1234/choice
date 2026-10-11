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


def test_invalid_grounding_effort_fails_locally_without_echoing_its_value() -> None:
    raw = "invalid-private-configuration"
    with pytest.raises(ValueError) as error:
        AIConfig.from_env({"CHOICE_LLM_GROUNDING_REASONING_EFFORT": raw})
    assert raw not in str(error.value)
