"""HTTP failures keep a bounded, secret-free provider diagnostic beside the generic message."""

import httpx
import httpx2
import pytest
from choice.ai import JevDecisionProvider, LLMProvider, ProviderConfig
from choice.ai._calls import provider_detail
from choice.ai.types import FailureCode

SECRET = "test-secret-key-value"
SCHEMA = {
    "type": "object",
    "properties": {"text": {"type": "string"}},
    "required": ["text"],
    "additionalProperties": False,
}


async def _call(kind: str, respond):
    config = ProviderConfig(
        api_key=SECRET, base_url="https://provider.invalid", model="test-model", max_attempts=1
    )
    if kind == "jev":
        provider = JevDecisionProvider(config, transport=httpx2.MockTransport(respond))
        try:
            return await provider.choose({"npc_id": "lin"}, "Choose.", ["wait"])
        finally:
            await provider.aclose()
    llm = LLMProvider(config, transport=httpx.MockTransport(respond))
    try:
        return await llm.complete("npc_dialogue", {"npc_id": "lin"}, "Speak.", SCHEMA)
    finally:
        await llm.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["jev", "llm"])
async def test_access_rejection_detail_keeps_request_id_and_redacted_body(kind) -> None:
    response_type = httpx2.Response if kind == "jev" else httpx.Response

    async def respond(request):
        return response_type(
            451,
            headers={"x-typesafe-request-id": "req-451-abc"},
            json={"error": {"type": "account_hold", "message": f"key {SECRET} is on hold"}},
        )

    result = await _call(kind, respond)

    assert result.failure is not None
    assert result.failure.code == FailureCode.PROVIDER_ERROR
    assert result.failure.status_code == 451
    assert result.failure.message == "The provider request failed."
    assert result.failure.detail == (
        "request_id=req-451-abc "
        'body={"error":{"type":"account_hold","message":"key <redacted> is on hold"}}'
    )
    assert SECRET not in repr(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["jev", "llm"])
async def test_access_rejection_is_logged_once_with_detail_and_without_secret(kind, caplog) -> None:
    response_type = httpx2.Response if kind == "jev" else httpx.Response

    async def respond(request):
        return response_type(451, content=f"region blocked for {SECRET}".encode())

    config = ProviderConfig(
        api_key=SECRET, base_url="https://provider.invalid", model="test-model", max_attempts=1
    )
    provider = (
        JevDecisionProvider(config, transport=httpx2.MockTransport(respond))
        if kind == "jev"
        else LLMProvider(config, transport=httpx.MockTransport(respond))
    )
    with caplog.at_level("WARNING", logger="choice.ai._calls"):
        try:
            for index in range(3):
                if kind == "jev":
                    await provider.choose({"npc_id": str(index)}, "Choose.", ["wait"])
                else:
                    await provider.complete(
                        "npc_dialogue", {"npc_id": str(index)}, "Speak.", SCHEMA
                    )
        finally:
            await provider.aclose()

    records = [record for record in caplog.records if "access rejected" in record.getMessage()]
    assert len(records) == 1
    message = records[0].getMessage()
    assert message.startswith(f"{kind} access rejected with HTTP 451")
    assert "body=region blocked for <redacted>" in message
    assert SECRET not in message


@pytest.mark.asyncio
@pytest.mark.parametrize("kind", ["jev", "llm"])
async def test_rate_limit_detail_is_kept_without_changing_retry_semantics(kind) -> None:
    response_type = httpx2.Response if kind == "jev" else httpx.Response

    async def respond(request):
        return response_type(429, headers={"retry-after": "0.1"}, content=b"quota: daily tokens")

    result = await _call(kind, respond)

    assert result.failure is not None
    assert result.failure.code == FailureCode.RATE_LIMIT and result.failure.retryable
    assert result.failure.retry_after_seconds == 0.1
    assert result.failure.detail == "body=quota: daily tokens"


def test_provider_detail_is_bounded_whitespace_collapsed_and_optional() -> None:
    assert provider_detail({}, None) is None
    assert provider_detail({}, b"") is None
    assert provider_detail({"x-request-id": "r1"}, None) == "request_id=r1"
    assert provider_detail({}, "  spaced\n\tout  text ") == "body=spaced out text"

    long = provider_detail({}, b"a" * 10_000, secret="")
    assert long is not None and long.endswith("…") and len(long) == 401

    unserializable = provider_detail({"x-request-id": "r2"}, {"when": object()})
    assert unserializable is not None and unserializable.startswith("request_id=r2 body=")

    redacted = provider_detail({"x-request-id": SECRET}, {"key": SECRET}, secret=SECRET)
    assert redacted is not None and SECRET not in redacted and redacted.count("<redacted>") == 2


def test_long_credential_is_redacted_before_source_truncation() -> None:
    secret = "credential-" + "s" * 5000
    detail = provider_detail({}, secret.encode(), secret=secret)
    assert detail == "body=<redacted>"
