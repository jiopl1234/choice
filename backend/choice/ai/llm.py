"""Stateless structured completions from an explicitly configured endpoint."""

import json
from collections.abc import Mapping
from typing import Any

import httpx
from jsonschema import Draft202012Validator, SchemaError, ValidationError

from ._calls import Calls, Sleep, failed, http_failure
from ._validation import check_schema, decode_json, snapshot_json
from .config import ProviderConfig
from .types import FailureCode, ModelFailure, ModelResult, ModelUsage, State


class LLMProvider:
    def __init__(
        self,
        config: ProviderConfig,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        sleep: Sleep | None = None,
    ) -> None:
        self.config = config
        self._calls = Calls(config) if sleep is None else Calls(config, sleep=sleep)
        self._client = (
            httpx.AsyncClient(
                base_url=config.base_url.rstrip("/") + "/",
                timeout=config.timeout_seconds,
                headers={"Authorization": f"Bearer {config.api_key}"},
                transport=transport,
            )
            if config.configured
            else None
        )

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        if self._client is None:
            return failed(
                "llm",
                self.config.model,
                ModelFailure(FailureCode.UNCONFIGURED, "LLM provider is not configured."),
            )
        try:
            if not role.strip() or not instructions.strip():
                raise ValueError("A role and instructions are required.")
            request = snapshot_json(
                {
                    "role": role,
                    "state": dict(state) if not isinstance(state, str) else state,
                    "instructions": instructions,
                    "schema": dict(schema),
                },
                secret=self.config.api_key,
            )
            schema = request["schema"]
            check_schema(schema)
        except (ValueError, TypeError, KeyError, SchemaError, RecursionError, OverflowError):
            return failed(
                "llm",
                self.config.model,
                ModelFailure(
                    FailureCode.INVALID_REQUEST,
                    "Invalid role, state, instructions or strict response schema.",
                ),
            )
        role, state, instructions = request["role"], request["state"], request["instructions"]
        body = {
            "model": self.config.model,
            "messages": [
                {
                    "role": "system",
                    "content": json.dumps(
                        {"role": role, "instructions": instructions}, ensure_ascii=False
                    ),
                },
                {
                    "role": "user",
                    "content": state
                    if isinstance(state, str)
                    else json.dumps(dict(state), ensure_ascii=False),
                },
            ],
            "response_format": {
                "type": "json_schema",
                "json_schema": {
                    "name": "choice_response",
                    "strict": True,
                    "schema": dict(schema),
                },
            },
        }
        return await self._calls.run(
            lambda: self._complete_once(body, schema), provider="llm", model=self.config.model
        )

    async def _complete_once(
        self, body: dict[str, Any], schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        assert self._client is not None
        try:
            response = await self._client.post("chat/completions", json=body)
        except httpx.TimeoutException:
            return failed(
                "llm",
                self.config.model,
                ModelFailure(FailureCode.TIMEOUT, "The provider request timed out.", True),
            )
        except httpx.RequestError:
            return failed(
                "llm",
                self.config.model,
                ModelFailure(FailureCode.CONNECTION, "The provider connection failed.", True),
            )
        if not response.is_success:
            return failed(
                "llm", self.config.model, http_failure(response.status_code, response.headers)
            )
        model_usage = ModelUsage(requests=1)
        try:
            if len(response.content) > 2_000_000:
                raise ValueError("Response exceeds the size limit.")
            decoded = decode_json(response.content)
            if not isinstance(decoded, dict):
                raise ValueError("Expected a response object.")
            usage = decoded.get("usage")
            usage = {} if usage is None else usage
            if not isinstance(usage, dict):
                raise ValueError("Invalid token usage.")
            counts = [
                usage.get(key) for key in ("prompt_tokens", "completion_tokens", "total_tokens")
            ]
            if any(count is not None and (type(count) is not int or count < 0) for count in counts):
                raise ValueError("Invalid token usage.")
            input_tokens, output_tokens, total_tokens = counts
            if total_tokens is None and input_tokens is not None and output_tokens is not None:
                total_tokens = input_tokens + output_tokens
            model_usage = ModelUsage(input_tokens, output_tokens, total_tokens, 1)
            model = decoded.get("model", self.config.model)
            if not isinstance(model, str) or not model.strip() or self.config.api_key in model:
                raise ValueError("Invalid model identifier.")
            choices = decoded["choices"]
            if not isinstance(choices, list) or len(choices) != 1:
                raise ValueError("Expected one completion.")
            choice = choices[0]
            message = choice["message"]
            if not isinstance(message, dict):
                raise ValueError("Invalid completion message.")
            if message.get("refusal") or choice.get("finish_reason") == "content_filter":
                return failed(
                    "llm",
                    model,
                    ModelFailure(FailureCode.REFUSED, "The provider declined the completion."),
                    model_usage,
                )
            if choice.get("finish_reason") != "stop" or not isinstance(message.get("content"), str):
                raise ValueError("The completion was not complete.")
            payload = decode_json(message["content"])
            if not isinstance(payload, dict):
                raise ValueError("Expected an object.")
            payload = snapshot_json(payload, secret=self.config.api_key, max_bytes=2_000_000)
            Draft202012Validator(schema).validate(payload)
        except (ValueError, TypeError, KeyError, IndexError, ValidationError, RecursionError):
            return failed(
                "llm",
                self.config.model,
                ModelFailure(
                    FailureCode.INVALID_RESPONSE,
                    "The provider output did not match the response schema.",
                ),
                model_usage,
            )
        return ModelResult(payload, "llm", model, model_usage)

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
