"""Cancellation is observed at the actual external transport boundary."""

import asyncio
from typing import Any

import httpx
import httpx2
import pytest
from choice.ai import JevDecisionProvider, LLMProvider, ProviderConfig


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["jev", "llm"])
async def test_caller_cancellation_propagates_and_releases_provider_capacity(kind: str) -> None:
    started = asyncio.Event()
    requests = 0

    async def reply(request: Any) -> Any:
        nonlocal requests
        requests += 1
        if requests == 1:
            started.set()
            await asyncio.Event().wait()
        if kind == "jev":
            return httpx2.Response(
                200,
                json={
                    "model": "test-model",
                    "usage": {},
                    "answers": {
                        "decision": {
                            "type": "choice",
                            "choice": "wait",
                            "confidence": 1.0,
                            "probabilities": {"wait": 1.0},
                        }
                    },
                },
            )
        return httpx.Response(
            200,
            json={
                "model": "test-model",
                "usage": {},
                "choices": [{"finish_reason": "stop", "message": {"content": '{"text":"hello"}'}}],
            },
        )

    config = ProviderConfig(
        api_key="test-provider-secret",
        base_url="https://provider.invalid/v1",
        model="test-model",
        max_concurrency=1,
    )
    provider: Any
    if kind == "jev":
        provider = JevDecisionProvider(config, transport=httpx2.MockTransport(reply))

        async def call() -> Any:
            return await provider.choose({"npc_id": "lin"}, "What should NPC lin do?", ["wait"])
    else:
        provider = LLMProvider(config, transport=httpx.MockTransport(reply))

        async def call() -> Any:
            return await provider.complete(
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

    task = asyncio.create_task(call())
    try:
        await asyncio.wait_for(started.wait(), 1)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        result = await asyncio.wait_for(call(), 1)
    finally:
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await provider.aclose()
    assert result.ok and requests == 2
