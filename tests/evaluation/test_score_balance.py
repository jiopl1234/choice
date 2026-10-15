"""An explicit evidence balance remains a model opinion, never a score formula."""

import json
from typing import Any

import httpx
import pytest
from choice.ai import LLMProvider, ProviderConfig
from choice.ai.types import FailureCode

from tools.score_balance import BALANCE_ROLE, BalancedSourceBoundScorer


def scene() -> dict[str, Any]:
    roster = ["event:lin", "event:chen"]
    return {
        "batch_id": "event:batch",
        "event_id": "event",
        "epoch": 1,
        "fact_version": 3,
        "scoring_npc_ids": roster,
        "members": [
            {"npc_id": npc, "name": name, "goals": [], "memories": [], "relations": {}, "needs": {}}
            for npc, name in zip(roster, ["林阿姨", "陈立"], strict=True)
        ],
        "evidence": [
            {
                "id": "event:memory",
                "kind": "experience",
                "text": "我先前帮陈立照看过花，后来他答应替班却没有来。我还没有向他提出这件事。",
                "npc_ids": [roster[0]],
                "simulation_time_ms": 0,
                "public": False,
                "source_ids": [roster[0]],
            }
        ],
    }


@pytest.mark.parametrize("fault", [None, "missing_positive", "wrong_source", "free_summary"])
@pytest.mark.parametrize("source_kind", ["evidence", "member_context"])
async def test_balance_model_boundary_preserves_sources_and_rejects_unsupported_shape(
    fault: str | None,
    source_kind: str,
) -> None:
    sent = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body)
        state = json.loads(body["messages"][1]["content"])["canonical_input"]
        source = (
            state["evidence"][0]["id"]
            if source_kind == "evidence"
            else "member:" + state["members"][0]["npc_id"]
        )
        payload = {
            "value": 54.125,
            "assessments": [
                {
                    "dimension": dim,
                    "evaluation": "mixed",
                    "npc_ids": state["scoring_npc_ids"],
                    "positive_source_refs": [source],
                    "negative_source_refs": [source],
                    "context_source_refs": [],
                }
                for dim in ("friendliness", "trust", "cooperation")
            ],
            "covered_npc_ids": state["scoring_npc_ids"],
        }
        if fault == "missing_positive":
            payload["assessments"][0]["positive_source_refs"] = []
        elif fault == "wrong_source":
            payload["assessments"][0]["negative_source_refs"] = ["member:unavailable"]
        elif fault == "free_summary":
            payload["assessments"][0]["reason"] = "双方互相承诺。"
        return httpx.Response(
            200,
            json={
                "model": "balance-fixture",
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 30, "total_tokens": 110},
            },
        )

    provider = LLMProvider(
        ProviderConfig("fixture-key", "https://fixture.invalid/v1", "balance-fixture"),
        transport=httpx.MockTransport(respond),
    )
    original = scene()
    if source_kind == "member_context":
        original["members"][0]["relations"] = {
            "event:chen": {"description": original["evidence"][0]["text"], "trust": 40.0}
        }
        original["evidence"] = []
    try:
        result = await BalancedSourceBoundScorer(provider).evaluate(original)
    finally:
        await provider.aclose()
    assert len(sent) == result.usage.requests == 1
    assert result.accounting.reported_tokens == 110
    assert json.loads(sent[0]["messages"][0]["content"])["role"] == BALANCE_ROLE
    wire = json.loads(sent[0]["messages"][1]["content"])["canonical_input"]
    if source_kind == "evidence":
        assert wire["evidence"][0]["text"] == original["evidence"][0]["text"]
    else:
        assert list(wire["members"][0]["relations"].values()) == list(
            original["members"][0]["relations"].values()
        )
    if fault:
        assert result.payload is None
        assert result.failure is not None
        assert result.failure.code == FailureCode.INVALID_RESPONSE
        assert result.failure.attempts == 1
        return
    assert result.ok and result.payload is not None
    assert result.payload.value == 54.125
    full = result.payload.view("full")
    original["members"][0]["relations"].clear()
    original["evidence"].clear()
    assert result.payload.view("full") == full
    assert full["version"] == "source-bound-balance-prototype-1"
    assert full["support_labels_are_ai_opinions"] is True
    if source_kind == "evidence":
        assert full["sources"][0]["record"]["text"].startswith("我先前帮陈立")
        assert full["sources"][0]["record"]["public"] is False
        expected = {"kind": source_kind, "id": "event:memory", "paths": ["/evidence/0"]}
    else:
        assert full["member_contexts"][0]["relations"]["event:chen"]["trust"] == 40.0
        assert full["sources"] == []
        expected = {"kind": source_kind, "id": "event:lin", "paths": ["/members/0"]}
    for item in full["assessments"]:
        assert item["positive_sources"] == item["negative_sources"] == [expected]
        assert item["context_sources"] == []
        assert item["evidence_ids"] == (["event:memory"] if source_kind == "evidence" else [])
    assert result.payload.view("limited") == {"value": 54.125}
