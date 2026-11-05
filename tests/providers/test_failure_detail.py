"""HTTP failures keep a bounded, secret-free provider diagnostic beside the generic message."""

import json

import httpx
import httpx2
import pytest
from choice.ai import JevDecisionProvider, LLMProvider, ProviderConfig
from choice.ai._calls import provider_detail
from choice.ai.types import FailureCode, ModelFailure, ModelResult, ModelUsage
from choice.evaluation_cases import portable_usage
from choice.storage import WorldStore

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


async def _complete_once(choice: dict[str, object], usage: dict[str, int] | None):
    async def respond(request):
        envelope: dict[str, object] = {"choices": [choice]}
        if usage is not None:
            envelope["usage"] = usage
        return httpx.Response(200, json=envelope)

    config = ProviderConfig(
        api_key=SECRET,
        base_url="https://provider.invalid",
        model="test-model",
        max_attempts=1,
        default_output_tokens=4096,
    )
    llm = LLMProvider(config, transport=httpx.MockTransport(respond))
    try:
        return await llm.complete("npc_dialogue", {"npc_id": "lin"}, "Speak.", SCHEMA)
    finally:
        await llm.aclose()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("choice", "usage", "expected"),
    [
        (
            {"finish_reason": "length", "message": {"content": ""}},
            {"prompt_tokens": 7234, "completion_tokens": 4096, "total_tokens": 11330},
            "incomplete_completion finish_reason=length output_tokens=4096 output_limit=4096",
        ),
        (
            # A remote, unrecognised finish reason is classified, never echoed.
            {"finish_reason": f"{SECRET} private", "message": {"content": '{"text":"x"}'}},
            {"prompt_tokens": 5, "completion_tokens": 7, "total_tokens": 12},
            "incomplete_completion finish_reason=other output_tokens=7 output_limit=4096",
        ),
        (
            {"message": {"content": '{"text":"x"}'}},
            None,
            "incomplete_completion finish_reason=missing output_tokens=unknown output_limit=4096",
        ),
        (
            {"finish_reason": "stop", "message": {"content": None}},
            {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
            "incomplete_completion finish_reason=stop output_tokens=3 output_limit=4096",
        ),
    ],
)
async def test_incomplete_completion_states_finish_reason_and_token_counts(
    choice, usage, expected
) -> None:
    result = await _complete_once(choice, usage)

    assert result.failure is not None
    assert result.failure.code == FailureCode.INVALID_RESPONSE and not result.failure.retryable
    # The generic message is unchanged; only the technical detail names the cause.
    assert result.failure.message == "The provider output did not match the response schema."
    assert result.failure.detail == expected
    assert SECRET not in repr(result)


@pytest.mark.asyncio
async def test_complete_but_invalid_output_has_no_truncation_detail() -> None:
    result = await _complete_once(
        {"finish_reason": "stop", "message": {"content": '{"wrong":true}'}},
        {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8},
    )
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_RESPONSE
    assert result.failure.detail is None


def test_usage_ledger_keeps_local_response_diagnostics_but_not_remote_error_bodies(
    tmp_path,
) -> None:
    truncated = "incomplete_completion finish_reason=length output_tokens=4096 output_limit=4096"
    store = WorldStore(tmp_path / "world.db")
    try:
        store.record_usage(
            "truncated",
            "event",
            "goodwill_grounding",
            ModelResult(
                None,
                "llm",
                "test-model",
                ModelUsage(7234, 4096, 11330, 1),
                ModelFailure(FailureCode.INVALID_RESPONSE, "invalid", detail=truncated),
            ),
        )
        store.record_usage(
            "rejected",
            "event",
            "npc_dialogue",
            ModelResult(
                None,
                "llm",
                "test-model",
                ModelUsage(requests=1),
                ModelFailure(
                    FailureCode.PROVIDER_ERROR, "failed", status_code=451, detail="body=remote text"
                ),
            ),
        )
        store.record_usage("ok", "event", "npc_dialogue", ModelResult({}, "llm", "test-model"))
        calls = {call["call_id"]: call for call in store.usage()}
    finally:
        store.close()

    assert calls["truncated"]["failure"] == "invalid_response"
    assert calls["truncated"]["failure_detail"] == truncated
    # Remote HTTP error bodies stay in logs and in-memory results only.
    assert "failure_detail" not in calls["rejected"] and "failure_detail" not in calls["ok"]
    assert "remote text" not in json.dumps(calls)
    # Portable quality reports never carry diagnostics, but keep the typed failure.
    portable = portable_usage({"calls": list(calls.values())})
    assert all("failure_detail" not in call for call in portable["calls"])
    assert {call["failure"] for call in portable["calls"]} == {
        "invalid_response",
        "provider_error",
        None,
    }
