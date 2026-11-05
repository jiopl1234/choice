"""OpenAI-compatible JSON completion boundary."""

import asyncio
import json
from typing import Any

import httpx
import pytest
from choice.ai import FailureCode, LLMProvider, ProviderConfig

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
    "additionalProperties": False,
}


@pytest.mark.asyncio
async def test_completion_sends_strict_schema_and_keeps_roles_in_separate_requests() -> None:
    bodies: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/chat/completions"
        assert request.headers["authorization"] == "Bearer llm-test-secret"
        bodies.append(json.loads(request.content))
        return httpx.Response(
            200,
            json={
                "model": "configured-model-v1",
                "choices": [{"finish_reason": "stop", "message": {"content": '{"text":"你好"}'}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 7, "total_tokens": 27},
            },
        )

    provider = LLMProvider(
        ProviderConfig(
            api_key="llm-test-secret",
            base_url="https://llm.invalid/v1",
            model="configured-model-v1",
        ),
        transport=httpx.MockTransport(respond),
    )
    try:
        lin = await provider.complete(
            "dialogue:lin", {"memory": "Lin private"}, "Speak Chinese.", SCHEMA
        )
        mei = await provider.complete(
            "dialogue:mei", {"memory": "Mei private"}, "Speak Chinese.", SCHEMA
        )
    finally:
        await provider.aclose()
    assert lin.ok and lin.payload == {"text": "你好"}
    assert mei.ok and mei.usage.total_tokens == 27
    assert lin.usage.input_tokens == 20 and lin.usage.output_tokens == 7
    assert bodies[0]["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "choice_response", "strict": True, "schema": SCHEMA},
    }
    assert len(bodies[0]["messages"]) == len(bodies[1]["messages"]) == 2
    assert "Lin private" in json.dumps(bodies[0]) and "Mei private" not in json.dumps(bodies[0])
    assert "Mei private" in json.dumps(bodies[1]) and "Lin private" not in json.dumps(bodies[1])
    assert "llm-test-secret" not in json.dumps(bodies)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "content",
    [
        "not json",
        '{"text":17}',
        '{"text":"hello","unexpected":true}',
        "[]",
        '{"text":"first","text":"second"}',
        '{"text":NaN}',
    ],
)
async def test_invalid_json_or_schema_output_is_rejected_without_a_second_generation(
    content: str,
) -> None:
    requests = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(
            200,
            json={
                "model": "configured-model-v1",
                "choices": [{"finish_reason": "stop", "message": {"content": content}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 6, "total_tokens": 16},
            },
        )

    provider = LLMProvider(
        ProviderConfig(
            api_key="llm-test-secret",
            base_url="https://llm.invalid/v1",
            model="configured-model-v1",
        ),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await provider.complete("dialogue:lin", {"npc_id": "lin"}, "Speak.", SCHEMA)
    finally:
        await provider.aclose()
    assert not result.ok and result.payload is None
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_RESPONSE
    assert result.usage.total_tokens == 16 and result.usage.requests == 1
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
async def test_completion_http_failures_are_structured_and_respect_retry_after(
    status: int,
    code: FailureCode,
    attempts: int,
) -> None:
    requests = 0
    waits: list[float] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(
            status,
            headers={"retry-after-ms": "200"},
            json={"error": {"message": "llm-test-secret"}},
        )

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    provider = LLMProvider(
        ProviderConfig(
            api_key="llm-test-secret",
            base_url="https://llm.invalid/v1",
            model="configured-model-v1",
            max_attempts=2,
        ),
        transport=httpx.MockTransport(respond),
        sleep=sleep,
    )
    try:
        result = await provider.complete("dialogue:lin", {}, "Speak.", SCHEMA)
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == code
    assert result.usage.requests == result.failure.attempts == requests == attempts
    assert "llm-test-secret" not in repr(result)
    assert waits == ([0.2] if attempts == 2 else [])


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("kind", "code"), [("timeout", FailureCode.TIMEOUT), ("connection", FailureCode.CONNECTION)]
)
async def test_completion_transport_errors_are_structured(kind: str, code: FailureCode) -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        if kind == "timeout":
            raise httpx.ReadTimeout("private details", request=request)
        raise httpx.ConnectError("private details", request=request)

    provider = LLMProvider(
        ProviderConfig(
            api_key="llm-test-secret",
            base_url="https://llm.invalid/v1",
            model="configured-model-v1",
            max_attempts=1,
        ),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await provider.complete("npc:lin", {}, "Speak.", SCHEMA)
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == code
    assert "private details" not in repr(result)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("state", "schema"),
    [
        ({"credential": "llm-test-secret"}, SCHEMA),
        (
            {},
            {
                "type": "object",
                "properties": {"text": {"type": "nonexistent"}},
                "additionalProperties": False,
            },
        ),
        (
            {},
            {
                "type": "object",
                "properties": {"text": {"$ref": "https://remote.invalid/schema"}},
                "required": ["text"],
                "additionalProperties": False,
            },
        ),
    ],
)
async def test_invalid_schema_or_credential_content_is_rejected_before_request(
    state: dict[str, Any],
    schema: dict[str, Any],
) -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        raise AssertionError("Invalid input must not cross the provider boundary.")

    provider = LLMProvider(
        ProviderConfig(
            api_key="llm-test-secret",
            base_url="https://llm.invalid/v1",
            model="configured-model-v1",
        ),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await provider.complete("npc:lin", state, "Speak.", schema)
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_REQUEST
    assert result.usage.requests == 0


@pytest.mark.asyncio
async def test_concurrent_completions_have_a_bounded_number_of_inflight_requests() -> None:
    release = asyncio.Event()
    two_entered = asyncio.Event()
    active = peak = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal active, peak
        active += 1
        peak = max(peak, active)
        if active == 2:
            two_entered.set()
        try:
            await release.wait()
            return httpx.Response(
                200,
                json={
                    "model": "configured-model-v1",
                    "usage": {},
                    "choices": [
                        {"finish_reason": "stop", "message": {"content": '{"text":"你好"}'}}
                    ],
                },
            )
        finally:
            active -= 1

    provider = LLMProvider(
        ProviderConfig(
            api_key="llm-test-secret",
            base_url="https://llm.invalid/v1",
            model="configured-model-v1",
            max_concurrency=2,
        ),
        transport=httpx.MockTransport(respond),
    )
    tasks = [
        asyncio.create_task(provider.complete(f"npc:{npc}", {"npc_id": npc}, "Speak.", SCHEMA))
        for npc in ("lin", "mei", "kai")
    ]
    try:
        await asyncio.wait_for(two_entered.wait(), 1)
        await asyncio.sleep(0)
        release.set()
        results = await asyncio.gather(*tasks)
    finally:
        release.set()
        await asyncio.gather(*tasks, return_exceptions=True)
        await provider.aclose()
    assert all(result.ok for result in results)
    assert peak == 2


@pytest.mark.asyncio
async def test_request_deadline_cancels_a_stuck_transport_and_reports_timeout() -> None:
    cancelled = asyncio.Event()

    async def respond(request: httpx.Request) -> httpx.Response:
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()
        raise AssertionError("unreachable")

    provider = LLMProvider(
        ProviderConfig(
            api_key="llm-test-secret",
            base_url="https://llm.invalid/v1",
            model="configured-model-v1",
            timeout_seconds=0.02,
        ),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await asyncio.wait_for(provider.complete("npc:lin", {}, "Speak.", SCHEMA), 0.5)
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.TIMEOUT
    assert result.usage.requests == 1
    assert cancelled.is_set()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("envelope", "code"),
    [
        (
            {
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": '{"text":"hello"}', "refusal": "declined"},
                    }
                ]
            },
            FailureCode.REFUSED,
        ),
        (
            {"choices": [{"finish_reason": "length", "message": {"content": '{"text":"hello"}'}}]},
            FailureCode.INVALID_RESPONSE,
        ),
        ([], FailureCode.INVALID_RESPONSE),
        ({"choices": []}, FailureCode.INVALID_RESPONSE),
        (
            {
                "choices": [
                    {"finish_reason": "stop", "message": {"content": '{"text":"llm-test-secret"}'}}
                ]
            },
            FailureCode.INVALID_RESPONSE,
        ),
        (
            {
                "choices": [{"finish_reason": "stop", "message": {"content": '{"text":"hello"}'}}],
                "usage": {"prompt_tokens": -1},
            },
            FailureCode.INVALID_RESPONSE,
        ),
    ],
)
async def test_refusal_or_incomplete_envelope_cannot_become_valid_content(
    envelope: Any,
    code: FailureCode,
) -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=envelope)

    provider = LLMProvider(
        ProviderConfig(
            api_key="llm-test-secret",
            base_url="https://llm.invalid/v1",
            model="configured-model-v1",
        ),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await provider.complete("npc:lin", {}, "Speak.", SCHEMA)
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == code
    assert result.payload is None and result.usage.requests == 1
    assert "llm-test-secret" not in repr(result)


@pytest.mark.asyncio
async def test_retry_after_beyond_deadline_does_not_trigger_an_early_retry() -> None:
    requests = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(429, headers={"retry-after": "100"}, json={"error": "wait"})

    provider = LLMProvider(
        ProviderConfig(
            api_key="llm-test-secret",
            base_url="https://llm.invalid/v1",
            model="configured-model-v1",
            timeout_seconds=0.05,
        ),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await provider.complete("npc:lin", {}, "Speak.", SCHEMA)
    finally:
        await provider.aclose()
    assert requests == 1
    assert result.failure is not None and result.failure.code == FailureCode.RATE_LIMIT
    assert result.failure.retry_after_seconds == 100


def test_json_nesting_bound_is_explicit_rather_than_the_platform_c_stack() -> None:
    # CPython 3.12 parses about 10000 nested arrays on Linux but only 3000 on
    # Windows; the adapter must reach the same verdict on both.
    from choice.ai._validation import JSON_MAX_DEPTH, check_json_depth, decode_json

    accepted = "[" * JSON_MAX_DEPTH + "]" * JSON_MAX_DEPTH
    assert decode_json(accepted) is not None
    check_json_depth(json.loads(accepted))
    for depth in (JSON_MAX_DEPTH + 1, 4000, 20_000):
        nested = "[" * depth + "0" + "]" * depth
        with pytest.raises(ValueError, match="nesting"):
            decode_json(nested)
    with pytest.raises(ValueError, match="nesting"):
        check_json_depth({"a": [{"b": [[]]}]}, limit=4)
    check_json_depth({"a": [{"b": []}]}, limit=4)


@pytest.mark.asyncio
async def test_deeply_nested_visible_content_is_an_invalid_response_on_every_platform() -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        content = '{"text":' + "[" * 4000 + "]" * 4000 + "}"
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": content}}],
                "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
            },
        )

    provider = LLMProvider(
        ProviderConfig(
            api_key="llm-test-secret",
            base_url="https://llm.invalid/v1",
            model="configured-model-v1",
            max_attempts=1,
        ),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await provider.complete("npc_dialogue", {"npc_id": "lin"}, "Speak.", SCHEMA)
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_RESPONSE
    assert result.usage.total_tokens == 5
