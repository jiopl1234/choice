"""Provider contracts tested across the official SDK's HTTP transport."""

import json
from typing import Any

import httpx2
import pytest
from choice.ai import FailureCode, JevDecisionProvider, ProviderConfig


@pytest.mark.asyncio
async def test_jev_sends_bounded_choice_and_reports_actual_usage() -> None:
    requests: list[dict[str, object]] = []

    async def respond(request: httpx2.Request) -> httpx2.Response:
        assert request.url.path == "/v1/systemone"
        assert request.headers["authorization"] == "Bearer jev-test-secret"
        body = json.loads(request.content)
        requests.append(body)
        return httpx2.Response(
            200,
            json={
                "model": "jev-1.13.0",
                "answers": {
                    "decision": {
                        "type": "choice",
                        "choice": "wait",
                        "confidence": 0.9,
                        "probabilities": {"wait": 0.9, "use_seat": 0.1},
                    }
                },
                "usage": {"input_tokens": 31, "output_tokens": 4},
            },
        )

    provider = JevDecisionProvider(
        ProviderConfig(
            api_key="jev-test-secret", base_url="https://jev.invalid", model="jev-1.13.0"
        ),
        transport=httpx2.MockTransport(respond),
    )
    try:
        result = await provider.choose(
            {"npc_id": "lin", "observations": ["seat occupied"]},
            "What should NPC lin do now?",
            ["wait", "use_seat"],
        )
    finally:
        await provider.aclose()

    assert result.ok and result.payload == "wait"
    assert result.usage.input_tokens == 31
    assert result.usage.output_tokens == 4
    assert result.usage.total_tokens == 35
    assert result.usage.requests == 1
    assert requests == [
        {
            "state": {"npc_id": "lin", "observations": ["seat occupied"]},
            "model": "jev-1.13.0",
            "questions": {
                "decision": {
                    "type": "choice",
                    "instructions": "What should NPC lin do now?",
                    "criteria": {"wait": None, "use_seat": None},
                }
            },
        }
    ]


@pytest.mark.asyncio
async def test_jev_unknown_choice_is_rejected_without_resampling() -> None:
    requests = 0

    async def respond(request: httpx2.Request) -> httpx2.Response:
        nonlocal requests
        requests += 1
        return httpx2.Response(
            200,
            json={
                "model": "jev-1.13.0",
                "answers": {
                    "decision": {
                        "type": "choice",
                        "choice": "steal",
                        "confidence": 0.9,
                        "probabilities": {"steal": 1.0},
                    }
                },
                "usage": {"input_tokens": 12, "output_tokens": 2},
            },
        )

    provider = JevDecisionProvider(
        ProviderConfig(
            api_key="jev-test-secret", base_url="https://jev.invalid", model="jev-1.13.0"
        ),
        transport=httpx2.MockTransport(respond),
    )
    try:
        result = await provider.choose({"npc_id": "lin"}, "What should NPC lin do?", ["wait"])
    finally:
        await provider.aclose()
    assert result.payload is None
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_RESPONSE
    assert result.usage.input_tokens == 12
    assert requests == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("status", "code", "attempts"),
    [
        (401, FailureCode.AUTHENTICATION, 1),
        (422, FailureCode.INVALID_REQUEST, 1),
        (429, FailureCode.RATE_LIMIT, 2),
        (529, FailureCode.OVERLOADED, 2),
    ],
)
async def test_jev_http_failures_are_safe_and_have_one_finite_retry_owner(
    status: int,
    code: FailureCode,
    attempts: int,
) -> None:
    requests = 0
    waits: list[float] = []

    async def respond(request: httpx2.Request) -> httpx2.Response:
        nonlocal requests
        requests += 1
        return httpx2.Response(
            status,
            headers={"retry-after": "0.25"},
            json={"error": {"message": "jev-test-secret private server detail"}},
        )

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    provider = JevDecisionProvider(
        ProviderConfig(
            api_key="jev-test-secret",
            base_url="https://jev.invalid",
            model="jev-1.13.0",
            max_attempts=2,
        ),
        transport=httpx2.MockTransport(respond),
        sleep=sleep,
    )
    try:
        result = await provider.choose({"npc_id": "lin"}, "What should NPC lin do?", ["wait"])
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == code
    assert result.failure.attempts == requests == result.usage.requests == attempts
    assert "jev-test-secret" not in repr(result)
    assert waits == ([0.25] if attempts == 2 else [])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("state", "question", "options"),
    [
        ({"npc_id": "lin"}, "What should NPC lin do?", []),
        ({"npc_id": "lin"}, "What should NPC lin do?", ["wait", "wait"]),
        ({"npc_id": "lin"}, "What should NPC lin do?", [str(i) for i in range(256)]),
        ({"npc_id": "lin"}, "", ["wait"]),
        (
            {"npc_id": "lin", "mistaken_credential": "jev-test-secret"},
            "What should NPC lin do?",
            ["wait"],
        ),
    ],
)
async def test_invalid_choice_request_never_reaches_the_external_transport(
    state: dict[str, Any],
    question: str,
    options: list[str],
) -> None:
    async def respond(request: httpx2.Request) -> httpx2.Response:
        raise AssertionError("Invalid input must not cross the provider boundary.")

    provider = JevDecisionProvider(
        ProviderConfig(
            api_key="jev-test-secret", base_url="https://jev.invalid", model="jev-1.13.0"
        ),
        transport=httpx2.MockTransport(respond),
    )
    try:
        result = await provider.choose(state, question, options)
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_REQUEST
    assert result.usage.requests == 0


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "code"),
    [
        ("timeout", FailureCode.TIMEOUT),
        ("connection", FailureCode.CONNECTION),
        ("malformed", FailureCode.INVALID_RESPONSE),
        ("out_of_range", FailureCode.INVALID_RESPONSE),
    ],
)
async def test_jev_transport_and_malformed_responses_are_structured(
    kind: str, code: FailureCode
) -> None:
    async def respond(request: httpx2.Request) -> httpx2.Response:
        if kind == "timeout":
            raise httpx2.ReadTimeout("private details", request=request)
        if kind == "connection":
            raise httpx2.ConnectError("private details", request=request)
        if kind == "malformed":
            return httpx2.Response(200, content=b"not-json")
        return httpx2.Response(
            200,
            json={
                "model": "jev-1.13.0",
                "usage": {"input_tokens": 10, "output_tokens": 2},
                "answers": {
                    "decision": {
                        "type": "choice",
                        "choice": "wait",
                        "confidence": 4.0,
                        "probabilities": {"wait": 1.0},
                    }
                },
            },
        )

    provider = JevDecisionProvider(
        ProviderConfig(
            api_key="jev-test-secret",
            base_url="https://jev.invalid",
            model="jev-1.13.0",
            max_attempts=1,
        ),
        transport=httpx2.MockTransport(respond),
    )
    try:
        result = await provider.choose({"npc_id": "lin"}, "What should NPC lin do?", ["wait"])
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == code
    assert result.usage.requests == 1
    assert "private details" not in repr(result)
