"""Reported usage and incomplete records must not become an invented invoice."""

from pathlib import Path

import pytest
from choice.pricing import PriceBook, estimate_cost, load_prices

PRICES = Path(__file__).resolve().parents[2] / "config/pricing.json"


def call(provider="llm", model="deepseek-v4.1-flash", **usage):
    return {"provider": provider, "model": model, "requests": 1, **usage}


def test_cached_usage_is_not_charged_twice_and_unknown_cache_is_a_range():
    prices = load_prices(PRICES)
    row = call(input_tokens=1_000_000, output_tokens=500_000, cached_input_tokens=250_000)
    result = estimate_cost([row], prices, real_usage=True)
    assert result["amount_min"] == result["amount_max"] == 0.8265
    assert result["actual_billed_amount"] is None
    del row["cached_input_tokens"]
    result = estimate_cost([row], prices, real_usage=True)
    assert (result["amount_min"], result["amount_max"]) == (0.606, 0.9)
    assert result["cache_unknown_calls"] == 1


def test_jev_free_output_does_not_require_a_reported_output_count():
    result = estimate_cost(
        [call("jev", "jev-1.13.0", input_tokens=1_000_000)], load_prices(PRICES), real_usage=True
    )
    assert result["amount_min"] == result["amount_max"] == 0.042


def test_unknown_usage_and_unpriced_models_are_partial_not_zero():
    rows = [
        call(input_tokens=1_000_000, output_tokens=None, unknown_usage_requests=1),
        call(model="new-unpriced-model", input_tokens=123, output_tokens=456),
        call(requests=0, unknown_usage_requests=0),
    ]
    result = estimate_cost(rows, load_prices(PRICES), real_usage=True)
    assert result["status"] == "partial_estimate"
    assert result["amount_min"] is None and result["amount_max"] is None
    assert result["known_subtotal_min"] == 0.006 and result["known_subtotal_max"] == 0.3
    assert result["unpriced_calls"] == result["unknown_usage_requests"] == 1
    assert result["incomplete_usage_calls"] == 1


def test_fixture_and_scripted_roles_never_become_billable():
    prices = load_prices(PRICES)
    row = call(input_tokens=1_000_000, output_tokens=500_000)
    fixture = estimate_cost([row], prices, real_usage=False)
    assert fixture["status"] == "not_billable_fixture" and fixture["amount_max"] is None
    row["usage_origin"] = "scripted_fixture"
    result = estimate_cost([row], prices, real_usage=True)
    assert result["excluded_fixture_calls"] == 1 and result["amount_max"] == 0


def test_nested_audit_usage_matches_durable_rows():
    flat = call(input_tokens=1234, output_tokens=567, unknown_usage_requests=0)
    nested = {
        "provider": flat["provider"],
        "model": flat["model"],
        "usage": {k: flat[k] for k in ("input_tokens", "output_tokens", "requests")},
        "accounting": {"unknown_usage_requests": 0},
    }
    prices = load_prices(PRICES)
    assert estimate_cost([nested], prices, real_usage=True) == estimate_cost(
        [flat], prices, real_usage=True
    )


@pytest.mark.parametrize("bad_rate", ["-1", "NaN", "Infinity"])
def test_invalid_price_fails_before_any_model_call(bad_rate):
    value = load_prices(PRICES).model_dump(mode="json")
    value["prices"][0]["input_per_million"] = bad_rate
    with pytest.raises(ValueError):
        PriceBook.model_validate(value)


def test_duplicate_provider_model_rate_is_rejected():
    value = load_prices(PRICES).model_dump(mode="json")
    value["prices"].append(value["prices"][0])
    with pytest.raises(ValueError):
        PriceBook.model_validate(value)


def test_interrupted_live_replay_keeps_missing_ledger_cost_unknown(tmp_path, monkeypatch):
    from choice import evaluation_cases

    from tools.estimate_cost import report_calls

    def interrupted(*args, **kwargs):
        raise RuntimeError("Replay ended before its ledger was returned")

    monkeypatch.setattr(evaluation_cases, "replay_case", interrupted)
    prices = load_prices(PRICES)
    report = evaluation_cases.run_evaluation(
        PRICES.parents[1] / "fixtures/evaluation/chinese_daily_cases.json",
        tmp_path,
        case_ids=["ZH04"],
        live=True,
        environ={
            "CHOICE_AI_MODE": "live",
            "CHOICE_LLM_API_KEY": "never-sent-fixture-key",
            "CHOICE_LLM_BASE_URL": "https://never-called.invalid/v1",
            "CHOICE_LLM_MODEL": "deepseek-v4.1-flash",
        },
        prices=prices,
    )
    cost = report["cost"]
    assert cost["status"] == "partial_estimate"
    assert cost["amount_min"] is None and cost["amount_max"] is None
    assert cost["missing_ledgers"] == 1
    calls, real, missing = report_calls(report)
    assert estimate_cost(calls, prices, real_usage=real, missing_ledgers=missing) == cost
