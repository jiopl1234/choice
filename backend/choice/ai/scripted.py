"""Explicit test/development scripts. These are never live model decisions."""

from collections import deque
from collections.abc import Mapping, Sequence
from typing import Any

from jsonschema import Draft202012Validator, SchemaError, ValidationError

from ._calls import failed
from ._validation import check_schema, snapshot_json
from .types import FailureCode, ModelFailure, ModelResult, State


class ScriptedDecisionProvider:
    def __init__(self, outputs: Sequence[str | ModelFailure] = ()) -> None:
        self._outputs = deque(outputs)

    async def choose(self, state: State, question: str, options: Sequence[str]) -> ModelResult[str]:
        if not self._outputs:
            return failed(
                "fixture",
                "scripted-v1",
                ModelFailure(
                    FailureCode.INVALID_RESPONSE, "The development decision script is exhausted."
                ),
            )
        output = self._outputs.popleft()
        if isinstance(output, ModelFailure):
            return failed("fixture", "scripted-v1", output)
        if output not in options:
            return failed(
                "fixture",
                "scripted-v1",
                ModelFailure(
                    FailureCode.INVALID_RESPONSE,
                    "The scripted choice is outside the allowed options.",
                ),
            )
        return ModelResult(output, "fixture", "scripted-v1")

    async def aclose(self) -> None:
        pass


class ScriptedLLMProvider:
    def __init__(self, outputs: Sequence[dict[str, Any] | ModelFailure] = ()) -> None:
        self._outputs = deque(outputs)

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        try:
            schema = snapshot_json(dict(schema))
            check_schema(schema)
        except (ValueError, TypeError, KeyError, SchemaError, RecursionError, OverflowError):
            return failed(
                "fixture",
                "scripted-v1",
                ModelFailure(FailureCode.INVALID_REQUEST, "Invalid strict response schema."),
            )
        if not self._outputs:
            return failed(
                "fixture",
                "scripted-v1",
                ModelFailure(
                    FailureCode.INVALID_RESPONSE, "The development completion script is exhausted."
                ),
            )
        output = self._outputs.popleft()
        if isinstance(output, ModelFailure):
            return failed("fixture", "scripted-v1", output)
        try:
            output = snapshot_json(output)
            Draft202012Validator(schema).validate(output)
        except (ValueError, TypeError, ValidationError, RecursionError, OverflowError):
            return failed(
                "fixture",
                "scripted-v1",
                ModelFailure(
                    FailureCode.INVALID_RESPONSE, "The scripted output does not match the schema."
                ),
            )
        return ModelResult(dict(output), "fixture", "scripted-v1")

    async def aclose(self) -> None:
        pass
