"""Price reported usage without confusing public-rate estimates with a bill."""

import json
from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator


class ModelPrice(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    provider: Literal["jev", "llm"]
    models: tuple[str, ...] = Field(min_length=1)
    input_per_million: Decimal = Field(ge=0)
    cached_input_per_million: Decimal = Field(ge=0)
    output_per_million: Decimal = Field(ge=0)
    source: HttpUrl
    note: str = Field(min_length=1)

    @model_validator(mode="after")
    def valid_cache_rate(self) -> "ModelPrice":
        if self.cached_input_per_million > self.input_per_million:
            raise ValueError("Cached input cannot exceed the uncached rate.")
        if any(not name.strip() for name in self.models):
            raise ValueError("A price needs explicit model identifiers.")
        return self


class PriceBook(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    version: Literal[1] = 1
    currency: Literal["USD"] = "USD"
    verified_on: date
    basis: Literal["public_reference", "account_rates"] = "public_reference"
    prices: tuple[ModelPrice, ...] = Field(min_length=1)

    @model_validator(mode="after")
    def unique_models(self) -> "PriceBook":
        identities = [(price.provider, model) for price in self.prices for model in price.models]
        if len(set(identities)) != len(identities):
            raise ValueError("Each provider/model pair must have exactly one price.")
        return self


def load_prices(path: Path) -> PriceBook:
    return PriceBook.model_validate(json.loads(path.read_text(encoding="utf-8")))


def estimate_cost(
    calls: Sequence[Mapping[str, Any]],
    prices: PriceBook,
    *,
    real_usage: bool,
    missing_ledgers: int = 0,
) -> dict[str, Any]:
    """Accept durable usage rows or audit calls, counting each supplied call once.

    Missing cache counts produce a range, missing usage produces partial subtotals.
    Reserved/estimated tokens are never used. Callers must supply unduplicated records
    and count runs whose call ledger could not be recovered.
    """
    if type(missing_ledgers) is not int or missing_ledgers < 0:
        raise ValueError("Missing ledger count must be a nonnegative integer.")
    result: dict[str, Any] = {
        "status": "not_billable_fixture" if not real_usage else "estimated",
        "currency": prices.currency,
        "basis": prices.basis,
        "prices": prices.model_dump(mode="json"),
        "amount_min": None,
        "amount_max": None,
        "known_subtotal_min": None,
        "known_subtotal_max": None,
        "actual_billed_amount": None,
        "unpriced_calls": 0,
        "incomplete_usage_calls": 0,
        "unknown_usage_requests": 0,
        "cache_unknown_calls": 0,
        "excluded_fixture_calls": 0,
        "missing_ledgers": missing_ledgers,
    }
    if not real_usage:
        return result
    lookup: dict[tuple[str, str], ModelPrice] = {
        (p.provider, model): p for p in prices.prices for model in p.models
    }
    minimum = maximum = Decimal(0)
    for call in calls:
        if call.get("usage_origin") in ("scripted_fixture", "test_transport_fixture"):
            result["excluded_fixture_calls"] += 1
            continue
        usage = call.get("usage", call)
        accounting = call.get("accounting", call)
        if usage.get("requests") == 0:
            continue
        unknown = accounting.get("unknown_usage_requests", 0)
        result["unknown_usage_requests"] += unknown
        provider, model = call.get("provider"), call.get("model")
        rate = (
            lookup.get((provider, model))
            if isinstance(provider, str) and isinstance(model, str)
            else None
        )
        if rate is None:
            result["unpriced_calls"] += 1
            continue
        incomplete = bool(unknown)
        for field, low, high in (
            ("input_tokens", rate.cached_input_per_million, rate.input_per_million),
            ("output_tokens", rate.output_per_million, rate.output_per_million),
        ):
            if high == 0:
                continue
            count = usage.get(field)
            if type(count) is not int or count < 0:
                incomplete = True
                continue
            cached = usage.get("cached_input_tokens") if field == "input_tokens" else 0
            if low != high and type(cached) is int and 0 <= cached <= count:
                amount = (Decimal(count - cached) * high + Decimal(cached) * low) / 1_000_000
                minimum += amount
                maximum += amount
            else:
                minimum += Decimal(count) * low / 1_000_000
                maximum += Decimal(count) * high / 1_000_000
                if low != high and count:
                    result["cache_unknown_calls"] += 1
        if incomplete:
            result["incomplete_usage_calls"] += 1
    result["known_subtotal_min"] = float(minimum)
    result["known_subtotal_max"] = float(maximum)
    if result["unpriced_calls"] or result["incomplete_usage_calls"] or missing_ledgers:
        result["status"] = "partial_estimate"
    else:
        result["amount_min"], result["amount_max"] = float(minimum), float(maximum)
    return result
