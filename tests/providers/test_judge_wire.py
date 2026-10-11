"""Lossless judge transport, with authored replies and no model network access."""

import asyncio
import json
from collections.abc import Mapping, Sequence
from copy import deepcopy
from dataclasses import replace
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from typing import Any

import httpx
import pytest
from choice.ai import AIConfig, AIProviders, FailureCode, LLMProvider, ProviderConfig
from choice.ai.types import ModelFailure, ModelResult, State
from choice.app import create_app
from choice.evaluation_cases import ReplayBoundary, load_cases
from choice.judge_wire import CODEC_VERSION, encode_goodwill
from choice.judging import (
    DETECTION_INSTRUCTIONS,
    GOODWILL_INSTRUCTIONS,
    GOODWILL_ROLE,
    EvaluationBatch,
    Evidence,
    Judge,
    JudgeNPCView,
    RelationView,
    _DetectionPayload,
    _GoodwillPayload,
    evaluation_input,
)
from fastapi.testclient import TestClient

EVALUATION_CORPUS = (
    Path(__file__).resolve().parents[2] / "fixtures/evaluation/chinese_daily_cases.json"
)


def batch(batch_suffix: str = "first") -> EvaluationBatch:
    event_id = "d11d1122334455667788990011223344"
    npc_ids = tuple(f"{event_id}:npc:resident-{index:02d}" for index in range(20))
    facts = tuple(
        Evidence(
            f"{event_id}:fact:community-conversation-{index:032d}",
            "conversation",
            "林阿姨邀请邻居喝茶，邻居表示愿意；尚无实际赴约记录。",
            (npc_ids[index % 20], npc_ids[(index + 1) % 20]),
            index * 1000,
            True,
            ("template:ordinary_day:public-notice",),
        )
        for index in range(40)
    )
    members = tuple(
        JudgeNPCView(
            npc_id,
            f"居民{index:02d}林阿姨",
            ("自愿来往，保留合理拒绝的权利",),
            tuple(
                Evidence(
                    f"{event_id}:memory:resident-{index:02d}-{ordinal:032d}",
                    "hearsay" if ordinal % 2 else "experience",
                    f"来源 {facts[ordinal].id}；我听到了邀请，但没有看到是否赴约。🙂",
                    (npc_id,),
                    ordinal * 1000,
                    False,
                    (facts[ordinal].id, "source-only:public-notice"),
                )
                for ordinal in range(6)
            ),
            {npc_ids[(index + 1) % 20]: RelationView(0.5, "关系尚未建立")},
            {"rest": 0.3},
        )
        for index, npc_id in enumerate(npc_ids)
    )
    return EvaluationBatch(f"{event_id}:{batch_suffix}", event_id, 3, 17, npc_ids, facts, members)


def config(**limits: Any) -> ProviderConfig:
    selected = {"max_attempts": 1, "max_tokens_per_window": 500_000, **limits}
    return ProviderConfig(
        "wire-test-secret",
        "https://llm.invalid/v1",
        "wire-test-model",
        **selected,
    )


def response(payload: dict[str, Any]) -> httpx.Response:
    return httpx.Response(
        200,
        json={
            "model": "wire-test-model",
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
            "usage": {"prompt_tokens": 12345, "completion_tokens": 34, "total_tokens": 12379},
        },
    )


def reply(state: dict[str, Any]) -> dict[str, Any]:
    return {
        "value": 51,
        "reason": "接受邀请不等于实际赴约；目前关系仍不确定。",
        "evidence_ids": [state["evidence"][0]["id"], state["members"][1]["memories"][0]["id"]],
        "covered_npc_ids": state["scoring_npc_ids"],
    }


@pytest.mark.asyncio
async def test_http_boundary_shortens_complete_twenty_member_batch_and_restores_reply() -> None:
    original = batch()
    canonical = evaluation_input(original)
    bodies: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        wire = json.loads(body["messages"][1]["content"])
        assert wire["evidence"][0]["id"] != original.evidence[0].id
        assert len(wire["members"]) == len(wire["scoring_npc_ids"]) == 20
        assert len(wire["evidence"]) == 40
        assert sum(len(member["memories"]) for member in wire["members"]) == 120
        memory = wire["members"][1]["memories"][0]
        assert memory["text"].startswith(f"来源 {memory['source_ids'][0]}；")
        assert memory["npc_ids"] == [wire["members"][1]["npc_id"]]
        assert encode_goodwill(canonical).restore_state(wire) == canonical
        return response(reply(wire))

    provider = LLMProvider(
        config(max_context_bytes=160_000), transport=httpx.MockTransport(respond)
    )
    try:
        result = await Judge(provider).evaluate(original)
    finally:
        await provider.aclose()
    assert result.ok and result.payload is not None
    assert result.payload.evidence_ids == (
        original.evidence[0].id,
        original.members[1].memories[0].id,
    )
    assert result.payload.covered_npc_ids == original.scoring_npc_ids
    assert result.payload.batch_id == original.batch_id
    assert result.usage.total_tokens == result.accounting.reported_tokens == 12379
    assert result.accounting.estimated_tokens != result.usage.total_tokens
    assert evaluation_input(original) == canonical
    original_body = json.loads(json.dumps(bodies[0]))
    original_body["messages"][1]["content"] = json.dumps(canonical, ensure_ascii=False)
    assert len(json.dumps(bodies[0]).encode()) < len(json.dumps(original_body).encode())


def test_codec_preserves_same_text_different_owners_all_sources_order_and_unicode() -> None:
    canonical = evaluation_input(batch())
    # Only the known generated prefix is rewritten; arbitrary narrative IDs stay verbatim.
    canonical["members"][0]["memories"][1]["text"] = (
        f"原话包含 {canonical['members'][1]['npc_id']}，不要改写其文字。🙂\n第二行"
    )
    wire = encode_goodwill(canonical)
    assert wire.restore_state() == canonical
    encoded = json.loads(wire.wire_json)
    first = encoded["members"][0]["memories"][0]
    second = encoded["members"][1]["memories"][0]
    assert first["text"] == second["text"]
    assert first["id"] != second["id"] and first["npc_ids"] != second["npc_ids"]
    assert first["source_ids"] == second["source_ids"]
    assert (
        encoded["members"][0]["memories"][1]["text"]
        == canonical["members"][0]["memories"][1]["text"]
    )
    manifest = wire.audit_manifest()
    assert manifest["codec_version"] == CODEC_VERSION
    assert manifest == encode_goodwill(canonical).audit_manifest()
    assert manifest["batch_id"] == canonical["batch_id"]
    assert manifest["canonical_sha256"] != manifest["wire_sha256"]
    assert manifest["alias_to_id"] == dict(wire.alias_to_id)
    with pytest.raises(TypeError):
        wire.alias_to_id["other"] = "injected"  # type: ignore[index]


@pytest.mark.asyncio
async def test_encoded_body_limit_allows_full_batch_whose_canonical_exceeds_it() -> None:
    original = batch()
    canonical = evaluation_input(original)
    wire = encode_goodwill(canonical)
    context_limit = len(wire.wire_json.encode()) + 12000
    assert len(json.dumps(canonical, ensure_ascii=False).encode()) > context_limit
    observed: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        observed.append(body)
        assert len(json.dumps(body, ensure_ascii=False).encode()) <= context_limit
        assert wire.restore_state(json.loads(body["messages"][1]["content"])) == canonical
        return response(reply(json.loads(body["messages"][1]["content"])))

    provider = LLMProvider(
        config(max_context_bytes=context_limit), transport=httpx.MockTransport(respond)
    )
    try:
        result = await Judge(provider).evaluate(original)
    finally:
        await provider.aclose()
    assert result.ok and len(observed) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "invalid", ["unknown", "source_only", "original_id", "duplicate", "missing_member"]
)
async def test_invalid_wire_references_cannot_bypass_existing_judge_checks(invalid: str) -> None:
    original = batch()

    async def respond(request: httpx.Request) -> httpx.Response:
        state = json.loads(json.loads(request.content)["messages"][1]["content"])
        output = reply(state)
        if invalid == "unknown":
            output["evidence_ids"] = ["another-request.e1"]
        elif invalid == "source_only":
            output["evidence_ids"] = [state["members"][0]["memories"][0]["source_ids"][1]]
        elif invalid == "original_id":
            output["evidence_ids"] = [original.evidence[0].id]
        elif invalid == "duplicate":
            output["evidence_ids"].append(output["evidence_ids"][0])
        else:
            output["covered_npc_ids"] = output["covered_npc_ids"][:-1]
        return response(output)

    provider = LLMProvider(
        config(max_context_bytes=160_000), transport=httpx.MockTransport(respond)
    )
    try:
        result = await Judge(provider).evaluate(original)
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_RESPONSE
    assert result.payload is None and result.usage.total_tokens == 12379


@pytest.mark.asyncio
async def test_two_concurrent_batches_use_their_own_response_maps() -> None:
    seen: list[dict[str, Any]] = []
    both_entered = asyncio.Event()

    async def respond(request: httpx.Request) -> httpx.Response:
        state = json.loads(json.loads(request.content)["messages"][1]["content"])
        seen.append(state)
        if len(seen) == 2:
            both_entered.set()
        await asyncio.wait_for(both_entered.wait(), 1)
        return response(reply(state))

    first, second = batch("first"), batch("second")
    # Also change the canonical evidence ID to expose accidental map reuse.
    changed = replace(second.evidence[0], id=f"{second.event_id}:different-evidence")
    second = replace(second, evidence=(changed, *second.evidence[1:]))
    provider = LLMProvider(
        config(max_context_bytes=160_000), transport=httpx.MockTransport(respond)
    )
    try:
        results = await asyncio.gather(
            Judge(provider).evaluate(first), Judge(provider).evaluate(second)
        )
    finally:
        await provider.aclose()
    assert all(result.ok for result in results)
    assert results[0].payload is not None and results[1].payload is not None
    assert results[0].payload.evidence_ids[0] == first.evidence[0].id
    assert results[1].payload.evidence_ids[0] == changed.id


@pytest.mark.asyncio
async def test_non_judge_and_detection_contexts_remain_canonical() -> None:
    canonical = evaluation_input(batch())
    seen: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        state = json.loads(body["messages"][1]["content"])
        seen.append(state)
        assert state == canonical
        return response({"verified": False, "reason": "没有操控证据。", "evidence_ids": []})

    provider = LLMProvider(
        config(max_context_bytes=160_000), transport=httpx.MockTransport(respond)
    )
    try:
        for role in ("detection_verifier", "npc_reflection:lin", "event_generator"):
            result = await provider.complete(
                role, canonical, DETECTION_INSTRUCTIONS, _DetectionPayload.model_json_schema()
            )
            assert result.ok
    finally:
        await provider.aclose()
    assert len(seen) == 3


@pytest.mark.asyncio
async def test_secret_is_checked_before_its_id_can_be_encoded() -> None:
    state = deepcopy(evaluation_input(batch()))
    state["members"][0]["memories"][0]["source_ids"].append("wire-test-secret")
    calls = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return response({})

    provider = LLMProvider(
        config(max_context_bytes=160_000), transport=httpx.MockTransport(respond)
    )
    try:
        result = await provider.complete(
            GOODWILL_ROLE, state, GOODWILL_INSTRUCTIONS, _GoodwillPayload.model_json_schema()
        )
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_REQUEST
    assert result.usage.requests == calls == 0


@pytest.mark.asyncio
async def test_legacy_goodwill_state_is_not_reported_as_wire_by_role_alone() -> None:
    corpus = await asyncio.to_thread(load_cases, EVALUATION_CORPUS)
    seen: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append(body)
        assert json.loads(body["messages"][1]["content"]) == {"npc_id": "lin"}
        assert json.loads(body["messages"][0]["content"])["instructions"] == "Write a message."
        return response({"text": "好"})

    boundary = ReplayBoundary(
        corpus.cases[0],
        live_config=config(),
        live_transport=httpx.MockTransport(respond),
    )
    schema = {
        "type": "object",
        "properties": {"text": {"type": "string"}},
        "required": ["text"],
        "additionalProperties": False,
    }
    try:
        result = await boundary.complete(
            GOODWILL_ROLE, {"npc_id": "lin"}, "Write a message.", schema
        )
    finally:
        await boundary.aclose()
    assert result.ok and len(seen) == 1
    assert "wire" not in boundary.calls[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("invalid_field", ["text", "relations"])
async def test_malformed_canonical_batch_returns_invalid_request_without_transport(
    invalid_field: str,
) -> None:
    state = evaluation_input(batch())
    if invalid_field == "text":
        state["members"][0]["memories"][0]["text"] = 17
    else:
        state["members"][0]["relations"] = []
    requests = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return response({})

    provider = LLMProvider(
        config(max_context_bytes=160_000), transport=httpx.MockTransport(respond)
    )
    try:
        result = await provider.complete(
            GOODWILL_ROLE, state, GOODWILL_INSTRUCTIONS, _GoodwillPayload.model_json_schema()
        )
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_REQUEST
    assert result.usage.requests == requests == 0


@pytest.mark.asyncio
async def test_response_alias_from_another_frozen_batch_is_rejected() -> None:
    captured: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        wire = json.loads(json.loads(request.content)["messages"][1]["content"])
        captured.append(wire)
        output = reply(wire)
        if len(captured) == 2:
            output["evidence_ids"] = [captured[0]["evidence"][0]["id"]]
        return response(output)

    provider = LLMProvider(
        config(max_context_bytes=160_000), transport=httpx.MockTransport(respond)
    )
    try:
        first = await Judge(provider).evaluate(batch("first"))
        second = await Judge(provider).evaluate(batch("second"))
    finally:
        await provider.aclose()
    assert first.ok
    assert second.failure is not None and second.failure.code == FailureCode.INVALID_RESPONSE
    assert captured[0]["evidence"][0]["id"] != captured[1]["evidence"][0]["id"]


@pytest.mark.asyncio
async def test_encoded_oversized_batch_sends_nothing_and_does_not_supply_alternative_score() -> (
    None
):
    original = batch()
    huge_fact = replace(original.evidence[0], text="独立证据" * 40_000)
    original = replace(original, evidence=(huge_fact, *original.evidence[1:]))
    calls = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return response({})

    provider = LLMProvider(
        config(max_context_bytes=160_000), transport=httpx.MockTransport(respond)
    )
    try:
        result = await Judge(provider).evaluate(original)
    finally:
        await provider.aclose()
    assert result.failure is not None and result.failure.code == FailureCode.CONTEXT_LIMIT
    assert result.payload is None and result.usage.requests == calls == 0
    assert original.evidence[0].text == huge_fact.text


@pytest.mark.asyncio
async def test_retry_reuses_frozen_wire_map_and_preserves_unknown_usage() -> None:
    bodies: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        if len(bodies) == 1:
            return httpx.Response(503)
        return response(reply(json.loads(body["messages"][1]["content"])))

    async def no_delay(seconds: float) -> None:
        await asyncio.sleep(0)

    provider = LLMProvider(
        config(max_attempts=2, max_context_bytes=160_000),
        transport=httpx.MockTransport(respond),
        sleep=no_delay,
    )
    original = batch()
    try:
        result = await Judge(provider).evaluate(original)
    finally:
        await provider.aclose()
    assert result.ok and result.payload is not None
    assert bodies[0] == bodies[1]
    assert result.payload.covered_npc_ids == original.scoring_npc_ids
    assert result.usage.requests == 2 and result.usage.total_tokens is None
    assert result.accounting.reported_tokens == 12379
    assert result.accounting.unknown_usage_requests == 1


class WaitingDecision:
    async def choose(self, state: State, question: str, options: Sequence[str]) -> ModelResult[str]:
        return ModelResult("wait", "fixture", "wire-wait")

    async def aclose(self) -> None:
        pass


@pytest.mark.parametrize("context_limit", [800, 160_000])
def test_public_runtime_preserves_m_on_limit_or_archives_original_ids(
    tmp_path: Path, context_limit: int
) -> None:
    judged = Event()
    roles: list[str] = []
    wire_inputs: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        state = json.loads(body["messages"][1]["content"])
        wire_inputs.append(state)
        output = reply(state)
        output["value"] = 20
        return response(output)

    class JudgeOnlyProvider(LLMProvider):
        async def complete(
            self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
        ) -> ModelResult[dict[str, Any]]:
            if role != GOODWILL_ROLE:
                return ModelResult(
                    None,
                    "fixture",
                    "wire-judge-only",
                    failure=ModelFailure(FailureCode.UNCONFIGURED, "No authored reflection."),
                )
            roles.append(role)
            result = await super().complete(role, state, instructions, schema)
            judged.set()
            return result

    provider = JudgeOnlyProvider(
        config(max_context_bytes=context_limit), transport=httpx.MockTransport(respond)
    )
    database = tmp_path / "world.sqlite3"
    token = "wire-public-session"
    headers = {"Authorization": f"Bearer {token}"}
    current_time = 0.0
    with TestClient(
        create_app(
            db_path=database,
            session_token=token,
            providers=AIProviders(WaitingDecision(), provider, "fixture"),
            clock=lambda: current_time,
            tick_interval_seconds=0.005,
        )
    ) as client:
        entered = client.post(
            "/v1/events",
            headers=headers,
            json={
                "template_id": "street-tea-break",
                "request_id": "wire-public-enter",
            },
        )
        assert entered.status_code == 201
        event = entered.json()
        current_time = 0.1
        assert judged.wait(2.5), "The real public session never attempted its judge."
        path = f"/v1/events/{event['event_id']}/snapshot?view=full"
        deadline = monotonic() + 2.5
        while True:
            final = client.get(path, headers=headers).json()
            if context_limit == 800 or final["outcome"] == "failure":
                break
            assert monotonic() < deadline, "The real wire reply was not archived."
            sleep(0.005)
        assert roles
        if context_limit == 800:
            assert wire_inputs == []
            assert final["m"]["value"] == event["m"]["value"]
            assert final["m"]["pending"] is True
            assert final["outcome"] == "challenge" and final["archive"] is None
        else:
            assert len(final["npcs"]) == len(wire_inputs[0]["members"]) == 20
            assert final["m"]["value"] == 20 and final["outcome"] == "failure"
            assert final["archive"]["batch_id"].startswith(event["event_id"] + ":")
            available = {fact["id"] for fact in final["facts"]} | {
                memory["id"] for npc in final["npcs"] for memory in npc["memories"]
            }
            assert set(final["archive"]["evidence_ids"]) <= available
            assert set(wire_inputs[0]["scoring_npc_ids"]).isdisjoint(
                npc["id"] for npc in final["npcs"]
            )
        assert client.post("/v1/session/shutdown", headers=headers).status_code == 200
    with TestClient(
        create_app(
            db_path=database,
            session_token=token,
            ai_config=AIConfig(mode="unconfigured"),
            clock=lambda: current_time,
        )
    ) as client:
        restored = client.get(path, headers=headers).json()
        for field in ("m", "archive", "outcome", "npcs", "facts"):
            assert restored[field] == final[field], field
