"""Schema isolation verified through the actual completion HTTP boundary."""

import json
import urllib.request
from typing import Any

import httpx
import pytest
from choice.ai import FailureCode, LLMProvider, ProviderConfig, ScriptedLLMProvider


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("schema", "payload"),
    [
        (
            {
                "type": "object",
                "properties": {"text": {"$dynamicRef": "https://remote.invalid/schema"}},
                "required": ["text"],
                "additionalProperties": False,
            },
            {"text": "hello"},
        ),
        (
            {
                "type": "object",
                "properties": {"nested": {"$ref": "#/$defs/nested"}},
                "required": ["nested"],
                "additionalProperties": False,
                "$defs": {
                    "text": {"type": "string"},
                    "nested": {
                        "$id": "https://schema.invalid/nested",
                        "type": "object",
                        "properties": {"text": {"$ref": "#/$defs/text"}},
                        "required": ["text"],
                        "additionalProperties": False,
                    },
                },
            },
            {"nested": {"text": "hello"}},
        ),
        (
            {
                "type": "object",
                "description": "ordinary text",
                "properties": {"text": {"$ref": "#/description"}},
                "required": ["text"],
                "additionalProperties": False,
            },
            {"text": "hello"},
        ),
        (
            {
                "type": "object",
                "default": {"type": "string"},
                "properties": {"text": {"$ref": "#/default"}},
                "required": ["text"],
                "additionalProperties": False,
            },
            {"text": "hello"},
        ),
    ],
    ids=[
        "dynamic_remote_ref",
        "nested_id_changes_scope",
        "ref_to_plain_text",
        "ref_to_annotation_object",
    ],
)
async def test_schema_resolution_bypasses_are_rejected_before_the_provider_request(
    schema: dict[str, Any],
    payload: dict[str, Any],
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    requests = 0
    schema_fetches = 0

    def forbid_schema_fetch(*args: Any, **kwargs: Any) -> Any:
        nonlocal schema_fetches
        schema_fetches += 1
        raise AssertionError("No schema retrieval may cross the external URL boundary.")

    monkeypatch.setattr(urllib.request.OpenerDirector, "open", forbid_schema_fetch)

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(
            200,
            json={
                "model": "configured-model-v1",
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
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
        result = await provider.complete("npc:lin", {}, "Return the object.", schema)
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_REQUEST
    assert result.payload is None and requests == result.usage.requests == 0
    assert schema_fetches == 0
    assert "remote.invalid" not in repr(result) and "schema.invalid" not in repr(result)
    assert "llm-test-secret" not in repr(result)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "schema",
    [
        {
            "type": "object",
            "properties": {"text": {"$ref": "#/$defs/a~1b"}},
            "required": ["text"],
            "additionalProperties": False,
            "$defs": {"a/b": {"type": "string"}},
        },
        {
            "$schema": "https://json-schema.org/draft/2020-12/schema",
            "type": "object",
            "properties": {"text": {"$ref": "#/$defs/text"}},
            "required": ["text"],
            "additionalProperties": False,
            "$defs": {"text": {"type": "string", "description": "A response"}},
        },
    ],
)
async def test_root_local_definition_references_still_validate_successfully(
    schema: dict[str, Any],
) -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "configured-model-v1",
                "choices": [{"finish_reason": "stop", "message": {"content": '{"text":"hello"}'}}],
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
        result = await provider.complete("npc:lin", {}, "Return the object.", schema)
    finally:
        await provider.aclose()
    assert result.ok and result.payload == {"text": "hello"}
    assert result.usage.total_tokens == 27


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "keyword", ["$id", "$dynamicRef", "$anchor", "$dynamicAnchor", "$recursiveRef"]
)
async def test_fixture_schema_uses_the_same_scope_restrictions_and_keeps_its_script(
    keyword: str,
) -> None:
    scripted = ScriptedLLMProvider([{"text": "hello"}])
    rejected = await scripted.complete(
        "npc:lin",
        {},
        "Return the object.",
        {
            "type": "object",
            "properties": {"text": {keyword: "https://remote.invalid/schema"}},
            "required": ["text"],
            "additionalProperties": False,
        },
    )
    accepted = await scripted.complete(
        "npc:lin",
        {},
        "Return the object.",
        {
            "type": "object",
            "properties": {"text": {"$ref": "#/$defs/text"}},
            "required": ["text"],
            "additionalProperties": False,
            "$defs": {"text": {"type": "string"}},
        },
    )
    assert rejected.failure is not None and rejected.failure.code == FailureCode.INVALID_REQUEST
    assert accepted.ok and accepted.payload == {"text": "hello"}


@pytest.mark.asyncio
async def test_nested_root_refs_keep_annotation_data_and_reserved_property_names_as_data() -> None:
    payload = {"nested": {"text": "hello", "$id": "a label"}}
    schema = {
        "type": "object",
        "properties": {"nested": {"$ref": "#/$defs/nested"}},
        "required": ["nested"],
        "additionalProperties": False,
        "$defs": {
            "text": {"type": "string"},
            "nested": {
                "type": "object",
                "properties": {"text": {"$ref": "#/$defs/text"}, "$id": {"type": "string"}},
                "required": ["text", "$id"],
                "additionalProperties": False,
                "default": {"$dynamicRef": "https://annotation.invalid/schema"},
            },
        },
    }

    async def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "model": "configured-model-v1",
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
                "usage": {},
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
        result = await provider.complete("npc:lin", {}, "Return the object.", schema)
    finally:
        await provider.aclose()
    assert result.ok and result.payload == payload
