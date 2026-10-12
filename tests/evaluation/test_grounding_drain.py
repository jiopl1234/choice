"""A public replay must observe new evidence after a semantic rejection.

Mock HTTP replies test scheduling and accounting, never real-model quality. The
production five-second scoring throttle and same-evidence rejection stay intact.
"""

import json
from collections import Counter
from pathlib import Path
from typing import Any

import httpx
import pytest
from choice import evaluation_cases
from choice.ai import ProviderConfig
from choice.evaluation_cases import load_cases, replay_case

CORPUS = Path(__file__).resolve().parents[2] / "fixtures/evaluation/chinese_daily_cases.json"


@pytest.mark.parametrize("accept_new_facts", [True, False])
def test_public_drain_waits_for_new_fact_scoring_without_redrawing_rejected_evidence(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, accept_new_facts: bool
) -> None:
    case = next(case for case in load_cases(CORPUS).cases if case.id == "ZH04")
    clock = evaluation_cases.ReplayClock()
    monkeypatch.setattr(evaluation_cases, "ReplayClock", lambda: clock)
    sent: list[dict[str, Any]] = []
    initial_fact_version: int | None = None
    first_verdict = "unsupported" if accept_new_facts else "uncertain"

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal initial_fact_version
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        canonical = state.get("canonical_input", state)
        version = canonical["fact_version"]
        sent.append({"role": role, "fact_version": version, "simulation_seconds": clock()})
        if role == "goodwill_judge":
            if initial_fact_version is None:
                initial_fact_version = version
            memories = [memory for member in state["members"] for memory in member["memories"]]
            output = {
                "value": case.fixture.later_value,
                "reason": "本次问路和回应是有限互动，不据此推断长期关系。",
                "evidence_ids": [memories[0]["id"]],
                "covered_npc_ids": state["scoring_npc_ids"],
            }
        else:
            assert role == "goodwill_grounding"
            assert initial_fact_version is not None
            grounded = accept_new_facts and version > initial_fact_version
            verdict = "grounded" if grounded else first_verdict
            output = {
                "verdict": verdict,
                "reason": "接口替身保留首次拒绝，只核对实际传入的这一批资料。",
                "evidence_ids": [canonical["evidence"][0]["id"]],
                "covered_npc_ids": canonical["scoring_npc_ids"],
                "evidence_paths": ["/evidence/0"],
                "checks": [
                    {
                        "quote": state["draft"]["reason"],
                        "evidence_paths": ["/evidence/0"],
                        "basis": "固定 HTTP 替身：仅验证拒绝后续评机制，不代表真实事实判断。",
                        "status": "supported" if grounded else first_verdict,
                    }
                ],
            }
        return httpx.Response(
            200,
            json={
                "model": "drain-rejection-http-fixture",
                "usage": {"total_tokens": 17},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(output, ensure_ascii=False)},
                    }
                ],
            },
        )

    run = replay_case(
        case,
        tmp_path,
        live_config=ProviderConfig(
            "offline-drain-fixture-key",
            "https://evaluation.invalid/v1",
            "drain-rejection-http-fixture",
            max_context_bytes=1_000_000,
            max_tokens_per_window=2_000_000,
        ),
        live_transport=httpx.MockTransport(respond),
        phase_timeout_seconds=0.75,
    )
    admitted = next(row["snapshot"] for row in run["snapshots"] if row["stage"] == "admitted")
    initial = next(
        row["snapshot"] for row in run["snapshots"] if row["stage"] == "initial_judgment"
    )
    constructed = next(
        row["snapshot"] for row in run["snapshots"] if row["stage"] == "construction_completed"
    )
    final = run["snapshots"][-1]["snapshot"]
    grades = [call for call in run["calls"] if call["role"] == "goodwill_judge"]
    reviews = [call for call in run["calls"] if call["role"] == "goodwill_grounding"]
    counts = Counter((row["role"], row["fact_version"]) for row in sent)
    assert initial_fact_version is not None

    assert initial["m"]["pending"] is True
    assert initial["m"]["value"] == admitted["m"]["value"]
    assert reviews[0]["output"]["verdict"] == first_verdict
    assert any(job["failure"] == "ungrounded_response" for job in run["judgment_workflows"])
    assert counts[("goodwill_judge", initial_fact_version)] == 1
    assert counts[("goodwill_grounding", initial_fact_version)] == 1
    assert all(count == 1 for count in counts.values()), "A rejected fact version was redrawn."
    assert len(constructed["dialogue_turns"]) == len(case.speech) == 2
    assert constructed["fact_version"] > initial_fact_version
    assert all(
        run["construction_checkpoints"][name]
        for name in (
            "built",
            "planned_dialogue",
            "reflected",
            "candidate",
            "intervention",
            "social",
        )
    )
    assert initial["epoch"] == constructed["epoch"] == final["epoch"]
    assert run["evidence_chain"]["valid"] is True
    assert run["quality_preconditions"]["real_model_quality_executed"] is False
    assert run["replay_protocol"]["construction_timeout_seconds"] == 0.75
    assert run["replay_protocol"]["drain_timeout_seconds"] == 0.75
    protocol = run["replay_protocol"]
    assert protocol["version"] == "construct-then-bounded-admission-drain-4"
    assert protocol["admission_status"] == "current_scoring_observed"
    assert 0 < protocol["admission_advanced_simulation_ms"] <= 5000
    assert protocol["clock_frozen"] is True
    assert protocol["clock_frozen_fact_version"] == final["fact_version"]
    frozen = next(
        row["snapshot"] for row in run["snapshots"] if row["stage"] == "drain_clock_frozen"
    )
    assert frozen["simulation_time_ms"] == final["simulation_time_ms"]
    assert len(protocol["admission_steps"]) == len(
        [row for row in run["snapshots"] if row["stage"] == "scoring_admission_progress"]
    )
    assert (
        protocol["admission_steps"][-1]["advanced_total_simulation_ms"]
        == protocol["admission_advanced_simulation_ms"]
    )
    assert len(sent) == sum(call["usage"]["requests"] for call in grades + reviews)
    assert all(call["accounting"]["reported_tokens"] == 17 for call in grades + reviews)
    assert all(call["accounting"]["unknown_usage_requests"] == 0 for call in grades + reviews)
    saved = json.loads((tmp_path / "run.json").read_bytes())
    assert saved["calls"] == run["calls"]
    newer = [call for call in grades if call["input"]["fact_version"] > initial_fact_version]
    assert newer, (
        "Legal dialogue/reflection created new evidence, but drain stopped the simulation clock "
        f"at {final['simulation_time_ms']}ms before the unchanged five-second scoring throttle; "
        f"status={run['status']}, missing={run['missing_checkpoints']}."
    )
    assert len(newer) == 1
    new_version = newer[0]["input"]["fact_version"]
    latest = next(
        call for call in reviews if call["input"]["canonical_input"]["fact_version"] == new_version
    )
    assert new_version == final["fact_version"]
    first_review_time = next(
        row["simulation_seconds"]
        for row in sent
        if row["role"] == "goodwill_grounding" and row["fact_version"] == initial_fact_version
    )
    new_grade_time = next(
        row["simulation_seconds"]
        for row in sent
        if row["role"] == "goodwill_judge" and row["fact_version"] == new_version
    )
    assert round(new_grade_time * 1000) >= round(first_review_time * 1000) + 5000
    if accept_new_facts:
        assert latest["output"]["verdict"] == "grounded"
        assert run["status"] == "replayed" and run["missing_checkpoints"] == []
        assert final["m"]["pending"] is False
        assert final["m"]["value"] == newer[0]["output"]["value"]
        assert any(job["status"] == "adopted" for job in run["judgment_workflows"])
    else:
        assert latest["output"]["verdict"] == "uncertain"
        assert final["m"]["pending"] is True
        assert final["m"]["value"] == admitted["m"]["value"]
        assert not any(job["status"] == "adopted" for job in run["judgment_workflows"])
        # A completed pipeline with pending M is still not semantic acceptance.
        assert run["status"] in {"replayed", "incomplete"}


def test_unadmitted_current_scoring_exhausts_one_simulation_allowance_and_keeps_failure(
    tmp_path: Path,
) -> None:
    case = next(case for case in load_cases(CORPUS).cases if case.id == "ZH04")
    sent = 0

    async def rate_limited(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        body = json.loads(request.content)
        assert json.loads(body["messages"][0]["content"])["role"] == "goodwill_judge"
        return httpx.Response(429, headers={"Retry-After": "10"})

    run = replay_case(
        case,
        tmp_path,
        live_config=ProviderConfig(
            "offline-drain-limit-key",
            "https://evaluation.invalid/v1",
            "drain-limit-http-fixture",
            max_context_bytes=1_000_000,
            max_tokens_per_window=2_000_000,
        ),
        live_transport=httpx.MockTransport(rate_limited),
        phase_timeout_seconds=0.75,
    )
    constructed = next(
        row["snapshot"] for row in run["snapshots"] if row["stage"] == "construction_completed"
    )
    final = run["snapshots"][-1]["snapshot"]
    protocol = run["replay_protocol"]
    assert run["status"] == "incomplete" and run["incomplete_phase"] == "drain"
    assert {"judged", "settled"} <= set(run["missing_checkpoints"])
    assert protocol["admission_status"] == "simulation_budget_exhausted"
    assert protocol["admission_advanced_simulation_ms"] == 5000
    assert len(protocol["admission_steps"]) == 10
    assert protocol["clock_frozen"] is True
    assert final["simulation_time_ms"] == constructed["simulation_time_ms"] + 5000
    assert final["simulation_time_ms"] == protocol["clock_frozen_simulation_time_ms"]
    assert final["epoch"] == constructed["epoch"]
    assert final["m"]["pending"] is True
    assert sent == 1
    scores = [call for call in run["calls"] if call["role"] == "goodwill_judge"]
    assert len(scores) == 1 and scores[0]["failure"]["code"] == "rate_limit"
    assert scores[0]["usage"]["requests"] == 1
    assert scores[0]["accounting"]["reported_tokens"] is None
    assert scores[0]["accounting"]["unknown_usage_requests"] == 1
    assert (
        len([row for row in run["snapshots"] if row["stage"] == "scoring_admission_progress"]) == 10
    )
