"""Bounded choices through the official TypeSafe asynchronous SDK."""

import json
import math
from collections.abc import Sequence

import httpx2
from typesafe_sdk import (
    AsyncTypeSafeClient,
    Choice,
    RetryPolicy,
    TypeSafeAPIConnectionError,
    TypeSafeAPIError,
    TypeSafeAPIResponseValidationError,
    TypeSafeAPITimeoutError,
)

from ._calls import Calls, Sleep, failed, http_failure
from ._validation import ContextLimitError, snapshot_json
from .config import ProviderConfig
from .types import FailureCode, ModelFailure, ModelResult, ModelUsage, ProviderLimitsSnapshot, State


class JevDecisionProvider:
    def __init__(
        self,
        config: ProviderConfig,
        *,
        transport: httpx2.AsyncBaseTransport | None = None,
        sleep: Sleep | None = None,
    ) -> None:
        self.config = config
        self._calls = Calls(config) if sleep is None else Calls(config, sleep=sleep)
        self._client = (
            AsyncTypeSafeClient(
                api_key=config.api_key,
                base_url=config.base_url,
                model=config.model,
                timeout=config.timeout_seconds,
                retry=RetryPolicy(max_retries=0),
                transport=transport,
            )
            if config.configured
            else None
        )

    async def choose(self, state: State, question: str, options: Sequence[str]) -> ModelResult[str]:
        if self._client is None:
            return failed(
                "jev",
                self.config.model,
                ModelFailure(FailureCode.UNCONFIGURED, "Jev provider is not configured."),
            )
        try:
            if (
                not question.strip()
                or not 1 <= len(options) <= 255
                or any(not isinstance(option, str) or not option.strip() for option in options)
                or len(set(options)) != len(options)
            ):
                raise ValueError("A named question and 1–255 unique choices are required.")
            request = snapshot_json(
                {
                    "state": dict(state) if not isinstance(state, str) else state,
                    "question": question,
                    "options": list(options),
                },
                secret=self.config.api_key,
                max_bytes=self.config.max_context_bytes,
            )
            # Matches the installed SDK's SystemOne request wire format.
            body = {
                "model": self.config.model,
                "state": request["state"],
                "questions": {
                    "decision": {
                        "type": "choice",
                        "instructions": request["question"],
                        "criteria": dict.fromkeys(request["options"]),
                    }
                },
            }
            snapshot_json(body, max_bytes=self.config.max_context_bytes)
        except ContextLimitError:
            return failed(
                "jev",
                self.config.model,
                ModelFailure(
                    FailureCode.CONTEXT_LIMIT, "The complete model context exceeds its limit."
                ),
            )
        except (ValueError, TypeError, OverflowError, RecursionError):
            return failed(
                "jev",
                self.config.model,
                ModelFailure(
                    FailureCode.INVALID_REQUEST, "Invalid state, question or bounded choices."
                ),
            )
        state, question, options = request["state"], request["question"], request["options"]
        return await self._calls.run(
            lambda: self._choose_once(state, question, options),
            provider="jev",
            model=self.config.model,
            estimated_tokens=len(json.dumps(body, ensure_ascii=False).encode("utf-8"))
            + min(self.config.default_output_tokens, self.config.max_output_tokens),
        )

    async def _choose_once(
        self, state: State, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert self._client is not None
        try:
            response = await self._client.system_one(
                state=dict(state) if not isinstance(state, str) else state,
                questions={
                    "decision": Choice(
                        instructions=question, criteria={option: None for option in options}
                    )
                },
            )
        except TypeSafeAPIResponseValidationError:
            return failed(
                "jev",
                self.config.model,
                ModelFailure(
                    FailureCode.INVALID_RESPONSE, "The provider returned an invalid response."
                ),
            )
        except TypeSafeAPIError as error:
            return failed(
                "jev",
                self.config.model,
                http_failure(error.status, error.headers, error.body, secret=self.config.api_key),
            )
        except TypeSafeAPITimeoutError:
            return failed(
                "jev",
                self.config.model,
                ModelFailure(FailureCode.TIMEOUT, "The provider request timed out."),
            )
        except TypeSafeAPIConnectionError:
            return failed(
                "jev",
                self.config.model,
                ModelFailure(FailureCode.CONNECTION, "The provider connection failed.", True),
            )
        usage = response.usage
        total = (
            usage.input_tokens + usage.output_tokens
            if usage.input_tokens is not None and usage.output_tokens is not None
            else None
        )
        model_usage = ModelUsage(usage.input_tokens, usage.output_tokens, total, 1)
        answer = response.choices.get("decision")
        counts_valid = all(
            count is None or count >= 0 for count in (usage.input_tokens, usage.output_tokens)
        )
        if not counts_valid:
            model_usage = ModelUsage(requests=1)
        valid_answer = (
            answer is not None
            and answer.choice in options
            and math.isfinite(answer.confidence)
            and 0 <= answer.confidence <= 1
            and set(answer.probabilities) == set(options)
            and all(
                math.isfinite(value) and 0 <= value <= 1 for value in answer.probabilities.values()
            )
            and abs(sum(answer.probabilities.values()) - 1) <= 0.05
        )
        if (
            not valid_answer
            or not counts_valid
            or not response.model.strip()
            or self.config.api_key in response.model
        ):
            return ModelResult(
                payload=None,
                provider="jev",
                model=self.config.model,
                usage=model_usage,
                failure=ModelFailure(
                    FailureCode.INVALID_RESPONSE,
                    "The provider returned an invalid choice.",
                    attempts=1,
                ),
            )
        assert answer is not None
        return ModelResult(
            payload=answer.choice, provider="jev", model=response.model, usage=model_usage
        )

    def limits_snapshot(self) -> ProviderLimitsSnapshot:
        return self._calls.quota.snapshot()

    async def aclose(self) -> None:
        if self._client is not None:
            await self._client.aclose()
