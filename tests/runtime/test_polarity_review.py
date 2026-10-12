"""A read-only reviewer binds every answer to the full original scoring snapshot."""

import json
from typing import Any

import httpx
import pytest
from choice.ai import LLMProvider, ProviderConfig
from choice.ai.types import FailureCode
from choice.judge_wire import encode_goodwill
from choice.polarity_review import POLARITY_ROLE, PolarityReviewer


def material() -> tuple[dict[str, Any], list[dict[str, Any]]]:
    roster = ["event:lin", "event:chen"]
    canonical = {
        "batch_id": "event:batch",
        "event_id": "event",
        "epoch": 1,
        "fact_version": 4,
        "scoring_npc_ids": roster,
        "members": [
            {"npc_id": n, "name": name, "goals": [], "needs": {}, "relations": {}, "memories": []}
            for n, name in zip(roster, ["林阿姨", "陈立"], strict=True)
        ],
        "evidence": [
            {
                "id": "event:record",
                "kind": "experience",
                "text": "我按约帮陈立照看了花，后来他失约没有替我收桌。",
                "npc_ids": [roster[0]],
                "source_ids": [roster[0]],
                "public": False,
                "simulation_time_ms": 0,
            }
        ],
    }
    claims = [
        {
            "id": polarity,
            "dimension": "cooperation",
            "polarity": polarity,
            "npc_ids": roster,
            "selected_sources": [{"kind": "evidence", "id": "event:record"}],
        }
        for polarity in ("positive", "negative")
    ]
    return canonical, claims


@pytest.mark.parametrize("fault", [None, "missing_question", "invented_source", "extra_fact"])
async def test_review_preserves_complete_context_and_rejects_unbound_answers(
    fault: str | None,
) -> None:
    canonical, claims = material()
    original = json.loads(json.dumps(canonical))
    sent = []

    def fixture(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body)
        state = json.loads(body["messages"][1]["content"])
        assert encode_goodwill(original).restore_state(state["canonical_input"]) == original
        assert [q["id"] for q in state["questions"]] == ["positive", "negative"]
        assert (
            state["questions"][0]["focused_sources"][0]["occurrences"][0]["record"]["text"]
            == original["evidence"][0]["text"]
        )
        payload: dict[str, Any] = {
            "checks": {
                q["id"]: {
                    "status": "supported",
                    "basis_kind": "direct_relationship_action",
                    "basis_refs": q["claim"]["selected_source_refs"],
                }
                for q in state["questions"]
            }
        }
        if fault == "missing_question":
            del payload["checks"]["negative"]
        elif fault == "invented_source":
            payload["checks"]["positive"]["basis_refs"] = ["wrong-batch"]
        elif fault == "extra_fact":
            payload["checks"]["positive"]["reason"] = "大家已经和解。"
        canonical["evidence"][0]["text"] = "后来的新状态。"
        claims.clear()
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100},
            },
        )

    provider = LLMProvider(
        ProviderConfig("fixture-key", "https://fixture.invalid/v1", "fixture"),
        transport=httpx.MockTransport(fixture),
    )
    try:
        result = await PolarityReviewer(provider).evaluate(canonical, claims)
    finally:
        await provider.aclose()
    assert len(sent) == result.usage.requests == 1
    assert result.accounting.reported_tokens == 100
    assert json.loads(sent[0]["messages"][0]["content"])["role"] == POLARITY_ROLE
    if fault:
        assert result.payload is None and result.failure is not None
        assert result.failure.code == FailureCode.INVALID_RESPONSE
        return
    assert result.ok and result.payload is not None
    view = result.payload.view()
    assert view["fact_version"] == 4 and set(view["checks"]) == {"positive", "negative"}
    assert view["all_supported"] is True
    for check in view["checks"].values():
        assert check["basis_sources"][0]["occurrences"][0] == {
            "path": "/evidence/0",
            "record": original["evidence"][0],
        }
    assert "value" not in view and "M" not in view
    view["checks"].clear()
    assert len(result.payload.view()["checks"]) == 2


@pytest.mark.parametrize(
    "fault", ["duplicate_id", "missing_person", "wrong_source", "no_questions"]
)
async def test_invalid_review_requests_never_reach_the_model(fault: str) -> None:
    canonical, claims = material()
    if fault == "duplicate_id":
        claims[1]["id"] = claims[0]["id"]
    elif fault == "missing_person":
        canonical["members"].pop()
    elif fault == "wrong_source":
        claims[0]["selected_sources"][0]["id"] = "another-event:record"
    else:
        claims.clear()

    def forbidden(request: httpx.Request) -> httpx.Response:
        pytest.fail("Invalid source claims must not send a model request.")

    provider = LLMProvider(
        ProviderConfig("fixture-key", "https://fixture.invalid/v1", "fixture"),
        transport=httpx.MockTransport(forbidden),
    )
    try:
        result = await PolarityReviewer(provider).evaluate(canonical, claims)
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_REQUEST
    assert result.usage.requests == 0


async def test_source_kind_survives_a_canonical_id_that_looks_like_a_member_reference() -> None:
    canonical, claims = material()
    canonical["evidence"][0]["id"] = "member:event:lin"
    claims[0]["selected_sources"] = [{"kind": "evidence", "id": "member:event:lin"}]
    claims[1]["selected_sources"] = [{"kind": "member_context", "id": "event:lin"}]

    def fixture(request: httpx.Request) -> httpx.Response:
        state = json.loads(json.loads(request.content)["messages"][1]["content"])
        payload = {
            "checks": {
                q["id"]: {
                    "status": "uncertain",
                    "basis_kind": "insufficient_or_ambiguous",
                    "basis_refs": q["claim"]["selected_source_refs"],
                }
                for q in state["questions"]
            }
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}]
            },
        )

    provider = LLMProvider(
        ProviderConfig("fixture-key", "https://fixture.invalid/v1", "fixture"),
        transport=httpx.MockTransport(fixture),
    )
    try:
        result = await PolarityReviewer(provider).evaluate(canonical, claims)
    finally:
        await provider.aclose()
    assert result.ok and result.payload is not None
    view = result.payload.view()
    assert view["all_supported"] is False
    evidence = view["checks"]["positive"]["basis_sources"][0]
    member = view["checks"]["negative"]["basis_sources"][0]
    assert evidence["kind"] == "evidence" and evidence["id"] == "member:event:lin"
    assert evidence["occurrences"][0]["path"] == "/evidence/0"
    assert member["kind"] == "member_context" and member["id"] == "event:lin"
    assert member["occurrences"][0]["path"] == "/members/0"


async def test_review_navigation_names_only_the_claimed_people_in_their_order() -> None:
    canonical, claims = material()
    canonical["scoring_npc_ids"].append("event:jiang")
    canonical["members"].append(
        {
            "npc_id": "event:jiang",
            "name": "江宁",
            "goals": [],
            "needs": {},
            "relations": {},
            "memories": [],
        }
    )
    claims[0]["npc_ids"] = ["event:chen", "event:lin"]
    claims[1]["npc_ids"] = ["event:jiang"]
    original = json.loads(json.dumps(canonical))
    seen = []

    def fixture(request: httpx.Request) -> httpx.Response:
        state = json.loads(json.loads(request.content)["messages"][1]["content"])
        seen.append(state)
        payload = {
            "checks": {
                q["id"]: {
                    "status": "uncertain",
                    "basis_kind": "insufficient_or_ambiguous",
                    "basis_refs": [],
                }
                for q in state["questions"]
            }
        }
        canonical["members"][0]["name"] = "后来改过的名字"
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}]
            },
        )

    provider = LLMProvider(
        ProviderConfig("fixture-key", "https://fixture.invalid/v1", "fixture"),
        transport=httpx.MockTransport(fixture),
    )
    try:
        result = await PolarityReviewer(provider).evaluate(canonical, claims)
    finally:
        await provider.aclose()
    assert result.ok and result.payload is not None and len(seen) == 1
    state = seen[0]
    codec = encode_goodwill(original)
    assert codec.restore_state(state["canonical_input"]) == original
    groups = [
        [(codec.alias_to_id[p["npc_id"]], p["name"]) for p in q["relationship_members"]]
        for q in state["questions"]
    ]
    assert groups == [[("event:chen", "陈立"), ("event:lin", "林阿姨")], [("event:jiang", "江宁")]]
    assert json.loads(result.payload.canonical_json) == original
