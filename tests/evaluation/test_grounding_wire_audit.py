"""Prepared grounding representations are auditable without inventing sent requests."""

import asyncio
import hashlib
import json
from copy import deepcopy
from pathlib import Path
from typing import Any

import httpx
import pytest
from choice.ai import FailureCode, ProviderConfig
from choice.ai.types import ModelCallCancelled
from choice.evaluation_cases import ReplayBoundary, load_cases
from choice.grounding import (
    GROUNDING_INSTRUCTIONS,
    GROUNDING_ROLE,
    GroundingDraft,
    GroundingVerdict,
    grounding_input,
)
from choice.grounding_wire import encode_grounding

CORPUS = Path(__file__).resolve().parents[2] / "fixtures/evaluation/chinese_daily_cases.json"


def digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":")).encode(
            "utf-8"
        )
    ).hexdigest()


def canonical_input() -> dict[str, Any]:
    return {
        "batch_id": "event:batch",
        "event_id": "event",
        "epoch": 1,
        "fact_version": 2,
        "scoring_npc_ids": ["event:person-a", "event:person-b"],
        "evidence": [
            {
                "id": "event:fact",
                "text": "甲还书，乙道谢。",
                "npc_ids": ["event:person-a", "event:person-b"],
                "source_ids": ["past:notice"],
            }
        ],
        "members": [
            {"npc_id": identity, "name": name, "relations": {}, "memories": []}
            for identity, name in [("event:person-a", "甲"), ("event:person-b", "乙")]
        ],
    }


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome", ["success", "failure", "cancelled", "context_limit", "cancelled_before_send"]
)
async def test_grounding_wire_audit_keeps_original_and_actual_request_without_false_send_claims(
    outcome: str,
) -> None:
    corpus = await asyncio.to_thread(load_cases, CORPUS)
    canonical = canonical_input()
    draft = GroundingDraft(
        "甲还书，乙道谢。",
        ("event:fact",),
        tuple(canonical["scoring_npc_ids"]),
        (("old.n1", "event:person-b"),),
    )
    original = grounding_input(canonical, draft)
    untouched = deepcopy(original)
    bodies: list[dict[str, Any]] = []
    body_hashes: list[str] = []
    entered = asyncio.Event()
    hold = asyncio.Event()

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        body_hashes.append(hashlib.sha256(request.content).hexdigest())
        if len(bodies) == 1 and outcome == "cancelled_before_send":
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {"finish_reason": "stop", "message": {"content": '{"text":"ready"}'}}
                    ],
                    "usage": {"total_tokens": 3},
                },
            )
        entered.set()
        if outcome == "cancelled":
            await hold.wait()
        if outcome == "failure":
            return httpx.Response(429, headers={"Retry-After": "10"})
        state = json.loads(body["messages"][1]["content"])
        payload = {
            "verdict": "grounded",
            "reason": "动作方向与材料一致。",
            "evidence_ids": [state["canonical_input"]["evidence"][0]["id"]],
            "covered_npc_ids": state["canonical_input"]["scoring_npc_ids"],
            "evidence_paths": ["/evidence/0"],
            "checks": [
                {
                    "quote": state["draft"]["reason"],
                    "evidence_paths": ["/evidence/0"],
                    "basis": "固定 HTTP 替身：仅验证传输审计，不代表真实模型判断。",
                    "status": "supported",
                }
            ],
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
                "usage": {"total_tokens": 15},
            },
        )

    boundary = ReplayBoundary(
        corpus.cases[0],
        live_config=ProviderConfig(
            "grounding-audit-secret",
            "https://audit.invalid/v1",
            "audit-model",
            max_context_bytes=100 if outcome == "context_limit" else 100_000,
            max_requests_per_window=1 if outcome == "cancelled_before_send" else 100,
            quota_window_seconds=60,
            grounding_reasoning_effort="low",
        ),
        live_transport=httpx.MockTransport(respond),
    )
    try:
        if outcome == "cancelled_before_send":
            assert boundary.live is not None
            prime = await boundary.live.complete(
                "npc_dialogue",
                {},
                "Write a message.",
                {
                    "type": "object",
                    "properties": {"text": {"type": "string"}},
                    "required": ["text"],
                    "additionalProperties": False,
                },
            )
            assert prime.ok and prime.usage.requests == 1
        task = asyncio.create_task(
            boundary.complete(
                GROUNDING_ROLE,
                original,
                GROUNDING_INSTRUCTIONS,
                GroundingVerdict.model_json_schema(),
            )
        )
        if outcome in {"cancelled", "cancelled_before_send"}:
            if outcome == "cancelled":
                await asyncio.wait_for(entered.wait(), timeout=1)
            else:
                for _ in range(100):
                    if boundary.calls:
                        break
                    await asyncio.sleep(0)
                assert (
                    boundary.calls
                    and boundary.calls[0]["grounding_wire"]["status"]
                    == "prepared_representation_not_transport_confirmation"
                )
            task.cancel()
            with pytest.raises(ModelCallCancelled) as cancelled:
                await task
            result = cancelled.value.result
        else:
            result = await task
        record = boundary.calls[0]
        audit = record["grounding_wire"]
        sent = outcome not in {"context_limit", "cancelled_before_send"}
        assert result.usage.requests == int(sent)
        assert audit["request_attempts"] == int(sent)
        assert (
            audit["status"]
            == record["transport_status"]
            == ("transport_attempted" if sent else "not_sent")
        )
        assert record["status"] == ("cancelled" if outcome.startswith("cancelled") else "returned")
        assert record["input"] == original == untouched
        assert record["instructions"] == GROUNDING_INSTRUCTIONS
        assert result.output_reference_legend == ()
        codec = encode_grounding(original)
        assert audit["canonical_sha256"] == digest(original)
        assert audit["wire_sha256"] == digest(json.loads(codec.wire_json))
        assert audit["canonical_codec"]["alias_to_id"] == dict(codec.canonical_codec.alias_to_id)
        assert audit["draft_reference_legend"] == original["draft_reference_legend"]
        reconstructed = {
            **audit["request_parameters"],
            "messages": [
                {
                    "role": "system",
                    "content": json.dumps(
                        {"role": GROUNDING_ROLE, "instructions": audit["instructions"]},
                        ensure_ascii=False,
                    ),
                },
                {"role": "user", "content": codec.wire_json},
            ],
        }
        reconstructed = {key: reconstructed[key] for key in audit["body_key_order"]}
        assert digest(reconstructed) == audit["wire_body_sha256"]
        assert (
            audit["canonical_prompt_sha256"]
            == hashlib.sha256(GROUNDING_INSTRUCTIONS.encode()).hexdigest()
        )
        assert (
            audit["wire_prompt_sha256"]
            == hashlib.sha256(audit["instructions"].encode()).hexdigest()
        )
        if sent:
            assert reconstructed == bodies[-1]
            assert audit["wire_body_sha256"] == body_hashes[-1]
            assert codec.restore_state(json.loads(bodies[-1]["messages"][1]["content"])) == original
        assert result.accounting.unknown_usage_requests == int(outcome in {"failure", "cancelled"})
        if outcome == "success":
            assert result.ok and result.payload is not None
            assert result.payload["evidence_ids"] == list(draft.evidence_ids)
            assert result.accounting.reported_tokens == 15
        elif outcome == "context_limit":
            assert bodies == []
            assert result.failure is not None and result.failure.code == FailureCode.CONTEXT_LIMIT
        assert "grounding-audit-secret" not in json.dumps(record)
        assert "audit.invalid" not in json.dumps(record)
    finally:
        await boundary.aclose()
