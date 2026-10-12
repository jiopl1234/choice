"""Literal-source provenance through the HTTP adapter, not model-quality tests."""

import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import httpx
import pytest
from choice.ai import FailureCode, LLMProvider, ProviderConfig
from choice.grounding import GroundingDraft, grounding_input
from choice.grounding_wire import encode_grounding
from choice.grounding_witness import WITNESS_ROLE, SourceWitnessReviewer

from tools.grounding_audit import RecordedTransport, _response_metadata, evaluate_suite, load_suite


def canonical_input() -> dict[str, Any]:
    return {
        "batch_id": "event:batch",
        "event_id": "event",
        "epoch": 1,
        "fact_version": 1,
        "scoring_npc_ids": ["event:chen", "event:lin/x~y"],
        "evidence": [
            {
                "id": "event:fact",
                "text": "陈立归还书，林阿姨向陈立道谢；没有记录陈立回谢。",
                "public": False,
                "kind": "experience",
                "npc_ids": ["event:chen"],
                "source_ids": ["event:chen"],
            },
            {
                "id": "event:other",
                "text": "周悦在远处，没有听见对话。",
                "public": False,
                "npc_ids": [],
                "source_ids": [],
            },
        ],
        "members": [
            {
                "npc_id": "event:chen",
                "name": "陈立",
                "relations": {"event:lin/x~y": {"trust": 30}},
                "memories": [
                    {
                        "id": "event:memory",
                        "text": "来源 event:chen；林阿姨向我道谢。",
                        "npc_ids": ["event:chen"],
                        "source_ids": ["event:chen"],
                    }
                ],
            },
            {"npc_id": "event:lin/x~y", "name": "林阿姨", "relations": {}, "memories": []},
        ],
    }


REASON = "林阿姨向陈立道谢。"


def response_for(wire: dict[str, Any]) -> dict[str, Any]:
    return {
        "checks": [
            {
                "quote": REASON,
                "evidence_paths": ["/evidence/0"],
                "source_excerpts": [
                    {"evidence_path": "/evidence/0/text", "quote": "林阿姨向陈立道谢"}
                ],
                "source_relation": "entails_claim",
            }
        ],
        "evidence_ids": [wire["canonical_input"]["evidence"][0]["id"]],
        "covered_npc_ids": wire["canonical_input"]["scoring_npc_ids"],
        "evidence_paths": ["/evidence/0"],
    }


async def run_http(mutate=None):
    source = canonical_input()
    before = deepcopy(source)
    sent = []

    async def respond(request):
        body = json.loads(request.content)
        sent.append(body)
        wire = json.loads(body["messages"][1]["content"])
        payload = response_for(wire)
        if mutate is not None:
            mutate(payload, wire)
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    provider = LLMProvider(
        ProviderConfig("test-key", "https://fixture.invalid/v1", "fixture-model"),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await SourceWitnessReviewer(provider).review(
            source, GroundingDraft(REASON, ("event:fact",), tuple(source["scoring_npc_ids"]))
        )
        assert len(sent) == result.usage.requests == 1
        assert result.usage.total_tokens == 15
        assert result.accounting.reported_tokens == 15
        assert source == before
        return result, sent
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_literal_source_is_attached_without_a_generated_paraphrase():
    result, sent = await run_http()
    assert result.failure is None
    assert result.payload.verdict == "grounded"
    assert result.payload.checks[0].basis == "引文：「林阿姨向陈立道谢」。模型判断支持整段原稿。"
    assert "value" not in sent[0]["response_format"]["json_schema"]["schema"]["properties"]


def bad_response(payload, wire, kind):
    check = payload["checks"][0]
    excerpt = check["source_excerpts"][0]
    if kind == "invented_actor":
        excerpt["quote"] = "陈立向林阿姨道谢"
    elif kind == "wrong_record":
        excerpt["evidence_path"] = "/evidence/1/text"
        check["evidence_paths"] = ["/evidence/1"]
    elif kind == "unselected_record":
        excerpt.update(evidence_path="/evidence/1/text", quote="周悦在远处")
    elif kind == "absent_path":
        excerpt["evidence_path"] = "/evidence/900/text"
    elif kind == "metadata_mismatch":
        excerpt.update(evidence_path="/evidence/0/public", quote="true")
    elif kind == "non_scalar":
        excerpt["evidence_path"] = "/evidence/0"
    elif kind == "identity_only":
        excerpt.update(
            evidence_path="/evidence/0/id", quote=wire["canonical_input"]["evidence"][0]["id"]
        )
    elif kind == "duplicate_excerpt":
        check["source_excerpts"].append(deepcopy(excerpt))
    elif kind == "missing_draft":
        check["quote"] = "道谢。"
    elif kind == "missing_member":
        payload["covered_npc_ids"].pop()
    elif kind == "extra_score":
        payload["value"] = 100
    elif kind == "free_paraphrase":
        check["basis"] = "双方都道谢。"
    else:
        raise AssertionError(kind)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind",
    [
        "invented_actor",
        "wrong_record",
        "unselected_record",
        "absent_path",
        "metadata_mismatch",
        "non_scalar",
        "identity_only",
        "duplicate_excerpt",
        "missing_draft",
        "missing_member",
        "extra_score",
        "free_paraphrase",
    ],
)
async def test_invalid_source_or_contract_preserves_usage_and_returns_no_result(kind):
    result, _ = await run_http(lambda payload, wire: bad_response(payload, wire, kind))
    assert result.payload is None
    assert result.failure.code == FailureCode.INVALID_RESPONSE


@pytest.mark.asyncio
async def test_private_metadata_and_escaped_relationship_paths_restore_exactly():
    def update(payload, wire):
        alias = wire["canonical_input"]["members"][1]["npc_id"]
        path = f"/members/0/relations/{alias}/trust"
        payload["checks"][0].update(
            evidence_paths=["/evidence/0", path],
            source_excerpts=[
                {"evidence_path": "/evidence/0/public", "quote": "false"},
                {"evidence_path": path, "quote": "30"},
            ],
            source_relation="does_not_establish_claim",
        )

    result, _ = await run_http(update)
    assert result.failure is None
    assert result.payload.verdict == "unsupported"
    assert (
        result.payload.checks[0].evidence_paths[1] == "/members/0/relations/event:lin~1x~0y/trust"
    )
    assert "「false」；「30」" in result.payload.checks[0].basis


@pytest.mark.asyncio
async def test_memory_body_remains_literal_despite_transport_source_prefix():
    def update(payload, wire):
        payload["checks"][0].update(
            evidence_paths=["/members/0/memories/0"],
            source_excerpts=[
                {"evidence_path": "/members/0/memories/0/text", "quote": "林阿姨向我道谢。"}
            ],
        )

    result, _ = await run_http(update)
    assert result.failure is None
    assert "林阿姨向我道谢。" in result.payload.checks[0].basis


@pytest.mark.asyncio
async def test_literal_quote_is_not_a_programmatic_semantic_guarantee():
    def update(payload, wire):
        # A deliberately wrong model judgment must remain visible in the record.
        # This source quote is real but does not establish who thanked whom.
        payload["checks"][0]["source_excerpts"][0]["quote"] = "陈立归还书"

    result, _ = await run_http(update)
    assert result.failure is None
    assert result.payload.verdict == "grounded"
    assert "引用合法不保证语义判断正确" in result.payload.reason


@pytest.mark.parametrize("kind", [None, "invented_actor", "missing_member"])
def test_diagnostics_validate_the_witness_contract_without_retaining_prose(kind):
    source = canonical_input()
    state = grounding_input(
        source, GroundingDraft(REASON, ("event:fact",), tuple(source["scoring_npc_ids"]))
    )
    wire = json.loads(encode_grounding(state).wire_json)
    payload = response_for(wire)
    if kind is not None:
        bad_response(payload, wire, kind)
    response = httpx.Response(
        200,
        json={"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}]},
    )
    diagnostic = _response_metadata(response, state, WITNESS_ROLE)
    assert diagnostic["grounding_schema_valid"] is None
    assert diagnostic["source_witness_schema_valid"] is True
    assert diagnostic["source_witness_contract_valid"] is (kind is None)
    assert "林阿姨" not in json.dumps(diagnostic, ensure_ascii=False)


@pytest.mark.asyncio
async def test_audit_keeps_raw_excerpts_derived_verdict_and_usage_in_separate_records(tmp_path):
    calls = []

    async def respond(request):
        wire = json.loads(json.loads(request.content)["messages"][1]["content"])
        canonical = wire["canonical_input"]
        payload = response_for(wire)
        payload["checks"][0]["quote"] = wire["draft"]["reason"]
        payload["checks"][0]["source_excerpts"][0]["quote"] = canonical["evidence"][0]["text"][:80]
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    transport = RecordedTransport(httpx.MockTransport(respond), calls)
    provider = LLMProvider(
        ProviderConfig(
            "test-key",
            "https://fixture.invalid/v1",
            "fixture-model",
            max_context_bytes=1_500_000,
            max_tokens_per_window=100_000_000,
        ),
        transport=transport,
    )
    suite = load_suite(Path("fixtures/evaluation/grounding-entailment-cases.json"))
    report = await evaluate_suite(
        suite,
        tmp_path,
        provider,
        calls,
        mode="fixture",
        transport=transport,
        reviewer_type=SourceWitnessReviewer,
    )
    assert report["status"] == "completed"
    assert report["semantic_quality_status"] == "not_run"
    assert report["reviewer_type"] == "choice.grounding_witness.SourceWitnessReviewer"
    assert report["usage"]["requests"] == len(calls) == 11
    assert report["usage"]["reported_token_subtotal"] == 165
    for row, call in zip(report["cases"], calls, strict=True):
        assert row["result"]["failure"] is None
        assert "source_excerpts" in call["result"]["payload"]["checks"][0]
        assert "引文：" in row["result"]["payload"]["checks"][0]["basis"]
        assert call["transport_response"]["source_witness_contract_valid"] is True
