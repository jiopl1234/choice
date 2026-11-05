"""Stateless structured completions from an explicitly configured endpoint."""

import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from typing import Any

import httpx
from jsonschema import SchemaError, ValidationError

from choice.grounding_wire import (
    GroundingWire,
    encode_grounding,
    review_output_estimate,
    uses_grounding_wire,
)
from choice.judge_wire import (
    CANONICAL_MAX_BYTES,
    JudgeWire,
    encode_goodwill,
    uses_goodwill_wire,
    wire_prompt,
)

from ._calls import Calls, Sleep, failed, http_failure
from ._validation import (
    ContextLimitError,
    check_schema,
    decode_json,
    snapshot_json,
    validate_output,
)
from .config import ProviderConfig
from .types import (
    FailureCode,
    ModelCallCancelled,
    ModelFailure,
    ModelResult,
    ModelUsage,
    ProviderLimitsSnapshot,
    State,
)

_FINISH_REASONS = frozenset({"stop", "length", "content_filter", "tool_calls", "function_call"})


def _incomplete_detail(finish: object, output_tokens: int | None, output_limit: int) -> str:
    """Locally composed truncation facts: an enumerated finish reason and counts only."""
    label = (
        "missing"
        if finish is None
        else finish
        if isinstance(finish, str) and finish in _FINISH_REASONS
        else "other"
    )
    reported = "unknown" if output_tokens is None else str(output_tokens)
    return (
        f"incomplete_completion finish_reason={label} "
        f"output_tokens={reported} output_limit={output_limit}"
    )


@dataclass(frozen=True)
class PreparedCompletion:
    """A bounded canonical snapshot and its exact request object, before any send."""

    body: dict[str, Any]
    canonical_schema: Mapping[str, Any]
    transport_schema: Mapping[str, Any]
    wire: JudgeWire | GroundingWire | None
    output_limit: int
    canonical_instructions: str

    def audit_manifest(self) -> dict[str, Any]:
        """Reconstruct the exact request object without endpoint, credentials or send claims."""
        if self.wire is None:
            raise ValueError("The request has no wire profile.")

        def digest(value: object) -> str:
            return hashlib.sha256(
                json.dumps(
                    value, ensure_ascii=False, allow_nan=False, separators=(",", ":")
                ).encode("utf-8")
            ).hexdigest()

        instructions = json.loads(self.body["messages"][0]["content"])["instructions"]
        return {
            **self.wire.audit_manifest(),
            "request_parameters": {
                key: value for key, value in self.body.items() if key != "messages"
            },
            "body_key_order": list(self.body),
            "instructions": instructions,
            "canonical_prompt_sha256": hashlib.sha256(
                self.canonical_instructions.encode("utf-8")
            ).hexdigest(),
            "wire_prompt_sha256": hashlib.sha256(instructions.encode("utf-8")).hexdigest(),
            "canonical_schema_sha256": digest(self.canonical_schema),
            "transport_schema_sha256": digest(self.transport_schema),
            "wire_body_sha256": digest(self.body),
            "body_hash_representation": "compact_utf8_json_request_object",
        }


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

    def prepare_completion(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> PreparedCompletion:
        """Prepare locally for transport/audit; no reservation, attempt or network activity."""
        if not role.strip() or not instructions.strip():
            raise ValueError("A role and instructions are required.")
        use_judge_wire = uses_goodwill_wire(role, state)
        use_grounding_wire = uses_grounding_wire(role, state)
        review_role = role == "goodwill_grounding" and use_grounding_wire
        request = snapshot_json(
            {
                "role": role,
                "state": dict(state) if not isinstance(state, str) else state,
                "instructions": instructions,
                "schema": dict(schema),
            },
            secret=self.config.api_key,
            # Both codecs check the full canonical input before rewriting. The
            # final complete HTTP body still obeys the configured context ceiling.
            max_bytes=CANONICAL_MAX_BYTES
            if use_judge_wire or use_grounding_wire
            else self.config.max_context_bytes,
        )
        canonical_schema = request["schema"]
        canonical_instructions = request["instructions"]
        check_schema(canonical_schema)
        # The review cites sources clause by clause, so its output grows with the draft.
        review_output = review_output_estimate(request["state"]) if review_role else 0
        wire: JudgeWire | GroundingWire | None = None
        if use_judge_wire:
            wire = encode_goodwill(request["state"])
            request["instructions"] = wire_prompt(request["instructions"])
        elif use_grounding_wire:
            wire = encode_grounding(request["state"])
        schema = (
            wire.response_schema(canonical_schema)
            if isinstance(wire, GroundingWire)
            else canonical_schema
        )
        if isinstance(wire, GroundingWire):
            check_schema(schema)
            request["instructions"] = wire.prompt(request["instructions"], schema)
        if wire is not None:
            request["state"] = wire.wire_json
        role, state, instructions = request["role"], request["state"], request["instructions"]
        role_kind = role.split(":", 1)[0]
        output_tokens = (
            self.config.max_output_tokens
            if role_kind == "event_generator"
            or role in {"goodwill_judge:source_balance", "goodwill_grounding:polarity_batch_probe"}
            else max(2048, self.config.default_output_tokens)
            if role_kind == "goodwill_judge"
            else max(self.config.default_output_tokens, review_output)
        )
        output_limit = min(output_tokens, self.config.max_output_tokens)
        body = {
            "model": self.config.model,
            self.config.output_token_parameter: output_limit,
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
        if role_kind == "goodwill_grounding" and self.config.grounding_reasoning_effort is not None:
            body["reasoning_effort"] = self.config.grounding_reasoning_effort
        if role_kind == "goodwill_judge" and self.config.scoring_reasoning_effort is not None:
            body["reasoning_effort"] = self.config.scoring_reasoning_effort
        return PreparedCompletion(
            body, canonical_schema, schema, wire, output_limit, canonical_instructions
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
            prepared = self.prepare_completion(role, state, instructions, schema)
            body = prepared.body
            snapshot_json(body, secret=self.config.api_key, max_bytes=self.config.max_context_bytes)
        except ContextLimitError:
            return failed(
                "llm",
                self.config.model,
                ModelFailure(
                    FailureCode.CONTEXT_LIMIT, "The complete model context exceeds its limit."
                ),
            )
        except (ValueError, TypeError, KeyError, SchemaError, RecursionError, OverflowError):
            return failed(
                "llm",
                self.config.model,
                ModelFailure(FailureCode.INVALID_REQUEST, "Invalid complete model context."),
            )
        # Only draft aliases explain free-text output. Grounding's independent
        # transport map must never replace that namespace (even on cancellation).
        wire = prepared.wire
        legend = tuple(wire.alias_to_id.items()) if isinstance(wire, JudgeWire) else ()
        role_kind = role.split(":", 1)[0]
        try:
            result = await self._calls.run(
                lambda: self._complete_once(
                    body, prepared.transport_schema, wire, prepared.canonical_schema
                ),
                provider="llm",
                model=self.config.model,
                role=role,
                estimated_tokens=len(json.dumps(body, ensure_ascii=False).encode("utf-8"))
                + prepared.output_limit,
                attempt_limit=1 if role_kind in {"goodwill_judge", "goodwill_grounding"} else None,
            )
        except ModelCallCancelled as cancelled:
            raise ModelCallCancelled(
                replace(cancelled.result, output_reference_legend=legend), role=cancelled.role
            ) from None
        return replace(result, output_reference_legend=legend)

    async def _complete_once(
        self,
        body: dict[str, Any],
        schema: Mapping[str, Any],
        wire: JudgeWire | GroundingWire | None = None,
        canonical_schema: Mapping[str, Any] | None = None,
    ) -> ModelResult[dict[str, Any]]:
        assert self._client is not None
        try:
            response = await self._client.post("chat/completions", json=body)
        except httpx.TimeoutException:
            return failed(
                "llm",
                self.config.model,
                ModelFailure(FailureCode.TIMEOUT, "The provider request timed out."),
            )
        except httpx.RequestError:
            return failed(
                "llm",
                self.config.model,
                ModelFailure(FailureCode.CONNECTION, "The provider connection failed.", True),
            )
        if not response.is_success:
            return failed(
                "llm",
                self.config.model,
                http_failure(
                    response.status_code,
                    response.headers,
                    response.content,
                    secret=self.config.api_key,
                ),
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
            if total_tokens is not None and total_tokens < (input_tokens or 0) + (
                output_tokens or 0
            ):
                raise ValueError("Inconsistent token usage.")
            model_usage = ModelUsage(input_tokens, output_tokens, total_tokens, 1)
            if (
                output_tokens is not None
                and output_tokens > body[self.config.output_token_parameter]
            ):
                raise ValueError("The provider exceeded the requested output limit.")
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
            finish = choice.get("finish_reason")
            if finish != "stop" or not isinstance(message.get("content"), str):
                return failed(
                    "llm",
                    self.config.model,
                    ModelFailure(
                        FailureCode.INVALID_RESPONSE,
                        "The provider output did not match the response schema.",
                        detail=_incomplete_detail(
                            finish, output_tokens, body[self.config.output_token_parameter]
                        ),
                    ),
                    model_usage,
                )
            payload = decode_json(message["content"])
            if not isinstance(payload, dict):
                raise ValueError("Expected an object.")
            payload = snapshot_json(payload, secret=self.config.api_key, max_bytes=2_000_000)
            validate_output(schema, payload)
            if wire is not None:
                payload = wire.restore_response(payload)
                validate_output(
                    canonical_schema if canonical_schema is not None else schema, payload
                )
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

    def limits_snapshot(self) -> ProviderLimitsSnapshot:
        return self._calls.quota.snapshot()

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
