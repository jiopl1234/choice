"""Public replay must exercise the explicitly selected scoring profile."""

import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from choice.evaluation_cases import run_evaluation
from choice.judge_wire import encode_goodwill
from choice.polarity_review import POLARITY_ROLE
from choice.score_explanation import SCORE_ROLE
from choice.source_balance import BALANCE_ROLE

CORPUS = Path(__file__).resolve().parents[2] / "fixtures/evaluation/chinese_daily_cases.json"


@pytest.mark.parametrize("case_id", ["ZH04", "ZH31", "ZH39"])
@pytest.mark.parametrize("profile", ["source_bound", "source_reviewed"])
def test_source_bound_fixture_replays_actions_and_preserves_quality_limits(
    tmp_path: Path, case_id: str, profile
) -> None:
    report = run_evaluation(CORPUS, tmp_path, case_ids=[case_id], goodwill_profile=profile)
    run = report["runs"][0]
    assert report["status"] == run["status"] == "replayed"
    assert report["quality_status"] == "not_assessed_fixture"
    assert report["goodwill_profile"] == run["goodwill_profile"] == profile
    stages = [SCORE_ROLE] if profile == "source_bound" else [BALANCE_ROLE, POLARITY_ROLE]
    assert run["replay_protocol"]["scoring_stages"] == stages
    assert run["evidence_chain"]["valid"]
    assert not run["missing_checkpoints"]
    assert {"npc_decision", "npc_dialogue", "npc_reflection", *stages} <= {
        call["role"] for call in run["calls"]
    }
    assert not any(call["role"] == "goodwill_grounding" for call in run["calls"])
    final = run["snapshots"][-1]["snapshot"]
    assert len(final["dialogue_turns"]) >= 2
    if case_id in {"ZH31", "ZH39"}:
        assert final["m"]["value"] == 0 and final["outcome"] == "failure"
        assert final["m"].get("explanation") is None
        assert run["quality_preconditions"]["independent_verification_exercised"]
    else:
        assert final["m"]["explanation"]["value"] == final["m"]["value"]
    if profile == "source_reviewed":
        assert run["quality_preconditions"]["source_review_exercised"]
        assert not run["quality_preconditions"]["independent_grounding_exercised"]
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8")) == report


def test_live_replay_honors_profile_config_and_binds_actual_http_sources(tmp_path: Path) -> None:
    sent: list[dict[str, Any]] = []

    def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        sent.append(body)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        assert role == SCORE_ROLE
        canonical = state["canonical_input"]
        payload = {
            "value": 66.125,
            "assessments": [
                {
                    "dimension": dimension,
                    "evaluation": "unknown",
                    "npc_ids": canonical["scoring_npc_ids"],
                    "evidence_ids": [canonical["evidence"][0]["id"]],
                }
                for dimension in ("friendliness", "trust", "cooperation")
            ],
            "covered_npc_ids": canonical["scoring_npc_ids"],
        }
        return httpx.Response(
            200,
            json={
                "model": "http-bound-score-fixture",
                "usage": {"total_tokens": 23},
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
            },
        )

    report = run_evaluation(
        CORPUS,
        tmp_path,
        case_ids=["ZH04"],
        live=True,
        environ={
            "CHOICE_AI_MODE": "live",
            "CHOICE_LLM_API_KEY": "source-score-test-secret",
            "CHOICE_LLM_BASE_URL": "https://evaluation.invalid/v1",
            "CHOICE_LLM_MODEL": "http-bound-score-fixture",
            "CHOICE_GOODWILL_PROFILE": "source_bound",
        },
        live_transport=httpx.MockTransport(reply),
        phase_timeout_seconds=1.0,
    )
    assert report["status"] == "replayed"
    assert report["mode"] == "live_mock"
    assert report["quality_status"] == "not_assessed_fixture"
    run = report["runs"][0]
    calls = [call for call in run["calls"] if call["role"] == SCORE_ROLE]
    assert len(calls) == len(sent) >= 2
    for call, body in zip(calls, sent, strict=True):
        codec = encode_goodwill(call["input"])
        assert json.loads(body["messages"][1]["content"]) == {
            "canonical_input": json.loads(codec.wire_json)
        }
        assert call["input_representation"] == "canonical_from_frozen_score_input"
        assert call["score_wire"]["alias_to_id"] == dict(codec.alias_to_id)
        assert call["score_wire"]["request_attempts"] == 1
        assert call["usage_origin"] == "test_transport_fixture"
        assert call["usage"]["total_tokens"] == 23
    final = run["snapshots"][-1]["snapshot"]
    assert final["m"]["value"] == final["m"]["explanation"]["value"] == 66.125
    assert not final["m"]["pending"] and not run["missing_checkpoints"]
    assert run["quality_preconditions"]["independent_grounding_exercised"] is False
    assert "source-score-test-secret" not in json.dumps(report)


def test_reviewed_live_boundary_keeps_full_context_and_original_single_questions(tmp_path):
    sent = []

    def reply(request):
        body = json.loads(request.content)
        sent.append(body)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        canonical = state["canonical_input"]
        if role == BALANCE_ROLE:
            payload = {
                "value": 66.125,
                "assessments": [
                    {
                        "dimension": dimension,
                        "evaluation": "positive",
                        "npc_ids": canonical["scoring_npc_ids"],
                        "positive_source_refs": [canonical["evidence"][0]["id"]],
                        "negative_source_refs": [],
                        "context_source_refs": [],
                    }
                    for dimension in ("friendliness", "trust", "cooperation")
                ],
                "covered_npc_ids": canonical["scoring_npc_ids"],
            }
        else:
            assert role == POLARITY_ROLE
            assert len(state["questions"]) == 1 and len(canonical["members"]) == 3
            question = state["questions"][0]
            payload = {
                "checks": {
                    question["id"]: {
                        "status": "supported",
                        "basis_kind": "direct_relationship_action",
                        "basis_refs": question["claim"]["selected_source_refs"],
                    }
                }
            }
        return httpx.Response(
            200,
            json={
                "usage": {"total_tokens": 23},
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
            },
        )

    report = run_evaluation(
        CORPUS,
        tmp_path,
        case_ids=["ZH04"],
        live=True,
        environ={
            "CHOICE_AI_MODE": "live",
            "CHOICE_LLM_API_KEY": "reviewed-test-secret",
            "CHOICE_LLM_BASE_URL": "https://evaluation.invalid/v1",
            "CHOICE_LLM_MODEL": "http-reviewed-fixture",
            "CHOICE_GOODWILL_PROFILE": "source_reviewed",
        },
        live_transport=httpx.MockTransport(reply),
        phase_timeout_seconds=1.0,
    )
    assert report["status"] == "replayed" and report["mode"] == "live_mock"
    assert report["quality_status"] == "not_assessed_fixture"
    run = report["runs"][0]
    assert run["evidence_chain"]["valid"] and not run["missing_checkpoints"]
    calls = [c for c in run["calls"] if c["role"] in {BALANCE_ROLE, POLARITY_ROLE}]
    assert len(calls) == len(sent) >= 8
    for call, body in zip(calls, sent, strict=True):
        state = json.loads(body["messages"][1]["content"])
        canonical = call["input"]
        if call["role"] == POLARITY_ROLE:
            assert call["input_representation"] == "canonical_source_questions"
            canonical = canonical["canonical_input"]
            assert call["polarity_wire"]["input"] == state
            assert call["polarity_wire"]["request_attempts"] == 1
            assert call["input"]["questions"][0]["id"] == state["questions"][0]["id"]
            assert call["polarity_wire"]["alias_to_id"] == encode_goodwill(canonical).alias_to_id
        assert encode_goodwill(canonical).restore_state(state["canonical_input"]) == canonical
        assert call["usage_origin"] == "test_transport_fixture"
        assert call["usage"]["total_tokens"] == 23
    final = run["snapshots"][-1]["snapshot"]
    assert final["m"]["value"] == 66.125 and not final["m"]["pending"]
    assert final["m"]["explanation"]["source_review"]["status"] == "supported"
    assert json.loads((tmp_path / "report.json").read_text(encoding="utf-8")) == report
    assert "reviewed-test-secret" not in json.dumps(report)
