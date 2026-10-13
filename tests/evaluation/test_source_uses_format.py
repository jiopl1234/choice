"""Complete scoring boundary for the experimental single source-use list."""

import json
from copy import deepcopy

import httpx
import pytest
from choice.ai import LLMProvider, ProviderConfig
from choice.ai.types import FailureCode
from choice.source_balance import BalancedSourceBoundScorer
from test_score_balance import scene

from tools.source_uses_experiment import SourceUsesCompletion


@pytest.mark.parametrize(
    "fault",
    [None, "seven", "duplicate", "missing_positive", "wrong_source", "free_summary", "empty_uses"],
)
async def test_single_list_contract_keeps_original_score_and_sources(fault):
    sent = []
    original = scene()
    original["evidence"] = [dict(original["evidence"][0], id=f"event:record-{n}") for n in range(8)]
    unchanged = deepcopy(original)

    def respond(request):
        body = json.loads(request.content)
        sent.append(body)
        schema = body["response_format"]["json_schema"]["schema"]
        fields = schema["$defs"]["ScoreAssessment"]["properties"]
        assert "source_uses" in fields and "positive_source_refs" not in fields
        assert fields["source_uses"]["maxItems"] == 6
        state = json.loads(body["messages"][1]["content"])["canonical_input"]
        source = state["evidence"][0]["id"]
        uses = [{"source_ref": source, "uses": ["positive", "negative", "context"]}]
        if fault == "seven":
            uses = [
                {"source_ref": r["id"], "uses": ["positive", "negative"]}
                for r in state["evidence"][:7]
            ]
        elif fault == "duplicate":
            uses = [
                {"source_ref": source, "uses": ["positive"]},
                {"source_ref": source, "uses": ["negative"]},
            ]
        elif fault == "missing_positive":
            uses[0]["uses"] = ["negative"]
        elif fault == "wrong_source":
            uses[0]["source_ref"] = "unknown-record"
        elif fault == "empty_uses":
            uses[0]["uses"] = []
        payload = {
            "value": 54.125,
            "covered_npc_ids": state["scoring_npc_ids"],
            "assessments": [
                {
                    "dimension": dim,
                    "evaluation": "mixed",
                    "npc_ids": state["scoring_npc_ids"],
                    "source_uses": deepcopy(uses),
                }
                for dim in ("friendliness", "trust", "cooperation")
            ],
        }
        if fault == "free_summary":
            payload["assessments"][0]["reason"] = "invented free text"
        return httpx.Response(
            200,
            json={
                "model": "shape-fixture",
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 30, "total_tokens": 110},
            },
        )

    provider = LLMProvider(
        ProviderConfig("fixture-key", "https://fixture.invalid/v1", "shape-fixture"),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await BalancedSourceBoundScorer(SourceUsesCompletion(provider)).evaluate(original)
    finally:
        await provider.aclose()
    assert original == unchanged
    assert result.usage.requests == len(sent) == 1
    assert result.accounting.reported_tokens == 110
    if fault:
        assert not result.ok and result.failure.code == FailureCode.INVALID_RESPONSE
        return
    assert result.ok and result.payload.value == 54.125
    view = result.payload.view("full")
    for assessment in view["assessments"]:
        expected = [{"kind": "evidence", "id": "event:record-0", "paths": ["/evidence/0"]}]
        assert assessment["positive_sources"] == expected
        assert assessment["negative_sources"] == expected
        assert assessment["context_sources"] == expected
