"""Source binding checks; these fixtures make no claim about model accuracy."""

import json
from copy import deepcopy
from pathlib import Path

import httpx
import pytest
from choice.ai import FailureCode, LLMProvider, ProviderConfig
from choice.grounding import GroundingDraft, grounding_input
from choice.grounding_bound import BOUND_ROLE, BoundSourceReviewer
from choice.grounding_wire import encode_grounding

from tools.grounding_audit import RecordedTransport, _response_metadata, evaluate_suite, load_suite

REASON = "林阿姨向陈立道谢。"


def canonical_input():
    return {
        "batch_id": "event:batch",
        "event_id": "event",
        "epoch": 1,
        "fact_version": 1,
        "scoring_npc_ids": ["event:chen", "event:lin/x~y"],
        "evidence": [
            {
                "id": "event:fact",
                "text": "陈立归还书，林阿姨向陈立道谢；" + "前文。" * 150 + "没有记载陈立回谢。",
                "public": False,
                "kind": "experience",
                "npc_ids": ["event:chen"],
                "source_ids": ["event:chen"],
            }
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


def response_for(wire):
    return {
        "checks": [
            {
                "quote": wire["draft"]["reason"],
                "evidence_paths": ["/evidence/0"],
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
        if mutate:
            mutate(payload, wire, source)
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
        result = await BoundSourceReviewer(provider).review(
            source, GroundingDraft(REASON, ("event:fact",), tuple(source["scoring_npc_ids"]))
        )
        assert len(sent) == result.usage.requests == 1
        assert result.accounting.reported_tokens == 15
        return result, sent, before
    finally:
        await provider.aclose()


@pytest.mark.asyncio
async def test_binding_retains_whole_original_record_including_long_suffix_and_private_metadata():
    result, sent, source = await run_http()
    assert result.failure is None
    verdict = result.payload
    assert verdict.verdict == "grounded"
    assert verdict.check_source_indexes == [[0]]
    assert len(verdict.bound_sources) == 1
    bound = verdict.bound_sources[0]
    assert bound.evidence_path == "/evidence/0"
    assert json.loads(bound.canonical_json) == source["evidence"][0]
    assert "没有记载陈立回谢" in bound.canonical_json
    assert verdict.checks[0].basis == "绑定原始来源 #1；模型判断支持整段原稿。"
    schema = sent[0]["response_format"]["json_schema"]["schema"]
    assert "bound_sources" not in schema["properties"]
    assert "value" not in schema["properties"]
    assert "不另写总体结论" in sent[0]["messages"][0]["content"]


@pytest.mark.asyncio
async def test_source_binding_uses_request_snapshot_even_if_caller_mutates_during_request():
    def mutate(payload, wire, source):
        source["evidence"][0]["text"] = "双方都道谢。"

    result, _, before = await run_http(mutate)
    assert result.failure is None
    assert json.loads(result.payload.bound_sources[0].canonical_json) == before["evidence"][0]


@pytest.mark.asyncio
async def test_field_paths_bind_full_member_context_and_deduplicate_without_losing_selected_paths():
    def mutate(payload, wire, source):
        alias = wire["canonical_input"]["members"][1]["npc_id"]
        payload["checks"][0]["evidence_paths"] = [
            f"/members/0/relations/{alias}/trust",
            "/members/0/memories/0/text",
            "/evidence/0/public",
        ]

    result, _, source = await run_http(mutate)
    assert result.failure is None
    verdict = result.payload
    assert verdict.check_source_indexes == [[0, 1]]
    assert len(verdict.bound_sources) == 2
    assert json.loads(verdict.bound_sources[0].canonical_json) == source["members"][0]
    assert "来源 event:chen；林阿姨向我道谢" in verdict.bound_sources[0].canonical_json
    assert verdict.checks[0].evidence_paths[0] == "/members/0/relations/event:lin~1x~0y/trust"
    assert json.loads(verdict.bound_sources[1].canonical_json)["public"] is False


def invalidate(payload, wire, source, kind):
    check = payload["checks"][0]
    if kind == "missing_draft":
        check["quote"] = "道谢。"
    elif kind == "changed_draft":
        check["quote"] = "陈立向林阿姨道谢。"
    elif kind == "missing_member":
        payload["covered_npc_ids"].pop()
    elif kind == "duplicate_member":
        payload["covered_npc_ids"].append(payload["covered_npc_ids"][0])
    elif kind == "duplicate_path":
        check["evidence_paths"] *= 2
    elif kind == "absent_field":
        check["evidence_paths"] = ["/evidence/0/absent"]
    elif kind == "missing_record":
        check["evidence_paths"] = ["/evidence/9"]
    elif kind == "root_list":
        check["evidence_paths"] = ["/evidence"]
    elif kind == "padded_index":
        check["evidence_paths"] = ["/members/00"]
    elif kind == "top_root_list":
        payload["evidence_paths"] = ["/members"]
    elif kind == "free_basis":
        check["basis"] = "双方都道谢。"
    elif kind == "fabricated_binding":
        payload["bound_sources"] = [{"evidence_path": "/evidence/0", "canonical_json": "假来源"}]
    elif kind == "score":
        payload["value"] = 100
    elif kind == "foreign_id":
        payload["evidence_ids"] = ["other-event:fact"]
    else:
        raise AssertionError(kind)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "kind",
    [
        "missing_draft",
        "changed_draft",
        "missing_member",
        "duplicate_member",
        "duplicate_path",
        "absent_field",
        "missing_record",
        "root_list",
        "padded_index",
        "top_root_list",
        "free_basis",
        "fabricated_binding",
        "score",
        "foreign_id",
    ],
)
async def test_invalid_contract_or_provider_fabricated_content_is_rejected_once_with_usage(kind):
    result, _, _ = await run_http(lambda p, w, s: invalidate(p, w, s, kind))
    assert result.payload is None
    assert result.failure.code == FailureCode.INVALID_RESPONSE


@pytest.mark.asyncio
async def test_true_source_binding_does_not_make_a_wrong_model_relationship_true():
    def mutate(payload, wire, source):
        # The source only establishes this name, not the thanking action.
        payload["checks"][0]["evidence_paths"] = ["/members/1/name"]

    result, _, _ = await run_http(mutate)
    assert result.failure is None
    assert result.payload.verdict == "grounded"
    assert "来源真实不保证语义判断正确" in result.payload.reason


@pytest.mark.parametrize("kind", [None, "root_list", "missing_member", "free_basis"])
def test_metadata_retains_only_finite_contract_flags(kind):
    source = canonical_input()
    state = grounding_input(
        source, GroundingDraft(REASON, ("event:fact",), tuple(source["scoring_npc_ids"]))
    )
    wire = json.loads(encode_grounding(state).wire_json)
    payload = response_for(wire)
    if kind:
        invalidate(payload, wire, source, kind)
    metadata = _response_metadata(
        httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}]
            },
        ),
        state,
        BOUND_ROLE,
    )
    assert metadata["grounding_schema_valid"] is None
    assert metadata["bound_source_schema_valid"] is (kind != "free_basis")
    assert metadata["bound_source_contract_valid"] is (
        None if kind == "free_basis" else kind is None
    )
    assert "林阿姨" not in json.dumps(metadata, ensure_ascii=False)


@pytest.mark.asyncio
async def test_audit_retains_model_selection_separately_from_server_bound_records(tmp_path):
    calls = []

    async def respond(request):
        wire = json.loads(json.loads(request.content)["messages"][1]["content"])
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(response_for(wire))},
                    }
                ],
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
        reviewer_type=BoundSourceReviewer,
    )
    assert report["status"] == "completed"
    assert report["semantic_quality_status"] == "not_run"
    assert report["usage"]["reported_token_subtotal"] == 165
    assert report["reviewer_type"] == "choice.grounding_bound.BoundSourceReviewer"
    for row, call in zip(report["cases"], calls, strict=True):
        assert row["result"]["failure"] is None
        assert "bound_sources" not in call["result"]["payload"]
        assert row["result"]["payload"]["bound_sources"]
        assert call["transport_response"]["bound_source_contract_valid"] is True
