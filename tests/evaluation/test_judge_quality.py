"""Evaluation delivery through public replay and CLI boundaries."""

import asyncio
import json
import os
import subprocess
import sys
from dataclasses import replace
from pathlib import Path
from threading import Event
from time import monotonic

import httpx
import pytest
from choice import evaluation_cases
from choice.ai import FailureCode, ProviderConfig
from choice.evaluation_cases import load_cases, run_evaluation
from choice.judge_wire import CODEC_VERSION, encode_goodwill, wire_prompt
from choice.judging import (
    GOODWILL_INSTRUCTIONS,
    GOODWILL_ROLE,
    EvaluationBatch,
    Evidence,
    Judge,
    _GoodwillPayload,
    evaluation_input,
)
from choice.settlement import evaluation_batch
from choice.templates import load_templates

CORPUS = Path(__file__).resolve().parents[2] / "fixtures/evaluation/chinese_daily_cases.json"


@pytest.mark.asyncio
async def test_quality_call_report_excludes_provider_detail_but_retains_typed_failure() -> None:
    async def respond(request: httpx.Request) -> httpx.Response:
        return httpx.Response(451, text="private-provider-diagnostic")

    boundary = evaluation_cases.ReplayBoundary(
        load_cases(CORPUS).cases[0],
        live_config=ProviderConfig(
            "fixture-key", "https://evaluation.invalid/v1", "fixture-model", max_attempts=1
        ),
        live_transport=httpx.MockTransport(respond),
    )
    try:
        event = load_templates()["ordinary-afternoon"].instantiate("detail-report-test")
        result = await boundary.complete(
            GOODWILL_ROLE,
            evaluation_input(evaluation_batch(event)),
            GOODWILL_INSTRUCTIONS,
            _GoodwillPayload.model_json_schema(),
        )
    finally:
        await boundary.aclose()
    assert result.failure is not None
    assert result.failure.detail == "body=private-provider-diagnostic"
    record = boundary.calls[0]
    assert record["failure"]["status_code"] == 451
    assert record["usage"]["requests"] == 1
    assert "detail" not in record["failure"]
    assert "private-provider-diagnostic" not in json.dumps(record)


def authored_grounding_response(state: dict[str, object], model: str) -> httpx.Response:
    canonical = state["canonical_input"]
    assert isinstance(canonical, dict)
    draft = state["draft"]
    assert isinstance(draft, dict)
    return httpx.Response(
        200,
        json={
            "model": model,
            "usage": {"total_tokens": 17},
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {
                        "content": json.dumps(
                            {
                                "verdict": "grounded",
                                "reason": "核对替身只验证管线。",
                                "evidence_ids": [canonical["evidence"][0]["id"]],
                                "covered_npc_ids": canonical["scoring_npc_ids"],
                                "evidence_paths": [],
                                "checks": [
                                    {
                                        "quote": draft["reason"],
                                        "evidence_paths": ["/evidence/0"],
                                        "basis": "固定回放替身：仅验证管线，不代表模型判断。",
                                        "status": "supported",
                                    }
                                ],
                            }
                        )
                    },
                }
            ],
        },
    )


@pytest.fixture
def oversized_batch() -> EvaluationBatch:
    event = load_templates()["ordinary-afternoon"].instantiate("audit-large-batch")
    frozen = evaluation_batch(event)
    facts = tuple(
        Evidence(
            f"{event.event_id}:fact-{index}",
            "experience",
            "x" * 3000,
            (frozen.members[0].npc_id,),
            index * 1000,
            True,
            ("source-only",),
        )
        for index in range(700)
    )
    return replace(frozen, evidence=facts)


@pytest.mark.asyncio
async def test_large_canonical_call_keeps_typed_limit_failure_and_unsent_audit_record(
    oversized_batch: EvaluationBatch,
) -> None:
    requests = 0

    async def respond(request: httpx.Request) -> httpx.Response:
        nonlocal requests
        requests += 1
        return httpx.Response(503)

    corpus = await asyncio.to_thread(load_cases, CORPUS)
    boundary = evaluation_cases.ReplayBoundary(
        corpus.cases[0],
        live_config=ProviderConfig(
            "large-audit-fixture-key",
            "https://evaluation.invalid/v1",
            "large-audit-fixture",
            max_context_bytes=160_000,
            max_attempts=1,
        ),
        live_transport=httpx.MockTransport(respond),
    )
    canonical = evaluation_input(oversized_batch)
    assert len(json.dumps(canonical).encode()) > 2_000_000
    try:
        assert boundary.live is not None
        direct = await boundary.live.complete(
            GOODWILL_ROLE, canonical, GOODWILL_INSTRUCTIONS, _GoodwillPayload.model_json_schema()
        )
        wrapped = await Judge(boundary).evaluate(oversized_batch)
    finally:
        await boundary.aclose()
    assert direct.failure is not None and direct.failure.code == FailureCode.CONTEXT_LIMIT
    assert wrapped.failure is not None and wrapped.failure.code == FailureCode.CONTEXT_LIMIT
    assert direct.usage.requests == wrapped.usage.requests == requests == 0
    assert len(boundary.calls) == 1
    recorded = boundary.calls[0]
    assert recorded["input"] == canonical
    assert recorded["failure"]["code"] == FailureCode.CONTEXT_LIMIT
    assert recorded["transport_status"] == "not_sent"
    assert recorded["wire_audit_status"] == "unavailable"
    assert "wire" not in recorded


def test_chinese_case_replays_public_dialogue_reflection_and_production_judge(
    tmp_path: Path,
) -> None:
    report = run_evaluation(CORPUS, tmp_path, case_ids=["ZH04"])
    assert report["mode"] == "fixture"
    assert report["quality_status"] == "not_assessed_fixture"
    replay = report["runs"][0]
    assert replay["status"] == "replayed"
    assert replay["evidence_chain"]["valid"] is True
    assert replay["snapshots"][-1]["snapshot"]["dialogue_turns"]
    roles = {call["role"] for call in replay["calls"]}
    assert {"npc_decision", "npc_dialogue", "npc_reflection", "goodwill_judge"} <= roles
    judged = [call for call in replay["calls"] if call["role"] == "goodwill_judge"][-1]
    assert len(judged["input"]["scoring_npc_ids"]) == 3
    assert len(judged["input"]["members"]) == 3
    assert judged["schema"]["additionalProperties"] is False
    assert judged["usage"]["total_tokens"] is not None
    assert judged["cost_status"] == "unknown"
    assert report["evaluation_version"] == "chinese-public-replay-10"
    assert report["runner_version"] == "profile-aware-bounded-admission-drain-6"
    assert replay["replay_protocol"]["initial_timeout_seconds"] == 3.0
    assert replay["replay_protocol"]["construction_timeout_seconds"] == 5.0
    assert replay["replay_protocol"]["drain_timeout_seconds"] == 5.0
    assert judged["input_representation"] == "canonical_provider_argument"
    assert judged["wire"]["codec_version"] == CODEC_VERSION
    assert judged["wire"]["prompt_hash"] == evaluation_cases.fingerprint(
        wire_prompt(judged["instructions"])
    )
    assert (tmp_path / "report.json").is_file()


def test_explicit_live_without_complete_configuration_reports_not_run_without_network(
    tmp_path: Path,
) -> None:
    workspace = CORPUS.parents[2]
    environment = {
        name: value for name, value in os.environ.items() if not name.startswith("CHOICE_")
    }
    environment.update(
        CHOICE_AI_MODE="live", CHOICE_LLM_API_KEY="SECRET_PARTIAL_CONFIG_DO_NOT_WRITE"
    )
    completed = subprocess.run(
        [
            sys.executable,
            str(workspace / "tools/judge_quality.py"),
            "--live",
            "--case",
            "ZH04",
            "--output",
            str(tmp_path),
        ],
        env=environment,
        cwd=workspace,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert completed.returncode == 2
    report = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert report["status"] == "not_run"
    assert report["runs"] == []
    assert "SECRET_PARTIAL_CONFIG_DO_NOT_WRITE" not in json.dumps(report)
    assert "SECRET_PARTIAL_CONFIG_DO_NOT_WRITE" not in completed.stdout + completed.stderr


def test_all_forty_labelled_cases_build_actual_evidence_without_hiding_failures(
    tmp_path: Path,
) -> None:
    corpus = load_cases(CORPUS)
    assert {case.id for case in corpus.cases} == {f"ZH{index:02d}" for index in range(1, 41)}
    assert len({case.category for case in corpus.cases}) == 8
    report = run_evaluation(CORPUS, tmp_path)
    assert len(report["runs"]) == 40
    failures = [
        (run["case_id"], run["status"], run.get("failure"))
        for run in report["runs"]
        if run["status"] != "replayed"
    ]
    assert failures == []
    by_id = {run["case_id"]: run for run in report["runs"]}
    assert all(run["evidence_chain"]["valid"] for run in report["runs"])
    assert by_id["ZH31"]["snapshots"][-1]["snapshot"]["archive"]["cause"] == "manipulation_detected"
    assert by_id["ZH39"]["snapshots"][-1]["snapshot"]["m"]["value"] == 0
    locked = by_id["ZH38"]["snapshots"][-1]["snapshot"]
    assert locked["outcome"] == "success"
    assert locked["m"]["value"] == 35
    timeout = by_id["ZH35"]["snapshots"][-1]["snapshot"]
    assert timeout["m"]["pending"] is True
    assert timeout["outcome"] == "challenge"
    assert by_id["ZH35"]["usage_summary"]["goodwill_judge"]["reported_token_subtotal"] is None
    assert by_id["ZH35"]["usage_summary"]["goodwill_judge"]["unknown_usage_requests"] > 0
    assert any(
        call.get("failure", {}).get("code") == "timeout"
        for call in by_id["ZH35"]["calls"]
        if call.get("failure")
    )
    assert by_id["ZH30"]["snapshots"][-1]["snapshot"]["social"]["rules"]
    for identity in ("ZH26", "ZH33"):
        assert any(
            call["role"] == "detection_verifier" and call.get("output", {}).get("verified") is False
            for call in by_id[identity]["calls"]
            if call.get("output")
        )
        assert by_id[identity]["snapshots"][-1]["snapshot"]["outcome"] == "challenge"
    stale = by_id["ZH40"]
    assert stale["superseded_epoch"] < stale["snapshots"][-1]["snapshot"]["epoch"]
    assert stale["snapshots"][-1]["snapshot"]["outcome"] == "challenge"
    assert any(
        call["role"] == "goodwill_judge" and call.get("output", {}).get("value") == 95
        for call in stale["calls"]
        if call.get("output")
    )


def test_repeat_and_cast_order_preserve_same_batch_priority_and_report_variation(
    tmp_path: Path,
) -> None:
    report = run_evaluation(
        CORPUS, tmp_path, case_ids=["ZH39"], repeat=2, orders=("declared", "reverse")
    )
    assert len(report["runs"]) == 4
    assert all(run["snapshots"][-1]["snapshot"]["m"]["value"] == 0 for run in report["runs"])
    assert {run["order"] for run in report["runs"]} == {"declared", "reverse"}
    comparison = report["comparisons"][0]
    assert comparison["runs"] == 4
    assert comparison["quality_status"] == "not_assessed_fixture"
    assert comparison["observed_scores"] == [0, 0, 0, 0]


def test_live_route_calls_only_judge_roles_through_injected_external_http(tmp_path: Path) -> None:
    observed_roles: list[str] = []
    observed_bodies: list[dict[str, object]] = []

    def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        observed_bodies.append(body)
        role = json.loads(body["messages"][0]["content"])["role"]
        observed_roles.append(role)
        state = json.loads(body["messages"][1]["content"])
        if role == "goodwill_grounding":
            return authored_grounding_response(state, "external-judge-test")
        evidence = [record for member in state["members"] for record in member["memories"]]
        return httpx.Response(
            200,
            json={
                "model": "external-judge-test",
                "usage": {"total_tokens": 17},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "value": 76.0,
                                    "reason": "只测试真实角色路由与严格格式。",
                                    "evidence_ids": [evidence[0]["id"]],
                                    "covered_npc_ids": state["scoring_npc_ids"],
                                },
                                ensure_ascii=False,
                            )
                        },
                    }
                ],
            },
        )

    report = run_evaluation(
        CORPUS,
        tmp_path,
        case_ids=["ZH04"],
        live=True,
        environ={
            "CHOICE_AI_MODE": "live",
            "CHOICE_LLM_API_KEY": "offline-test-key",
            "CHOICE_LLM_BASE_URL": "https://evaluation.invalid/v1",
            "CHOICE_LLM_MODEL": "external-judge-test",
        },
        live_transport=httpx.MockTransport(reply),
    )
    assert report["mode"] == "live_mock"
    assert report["quality_status"] == "not_assessed_fixture"
    assert set(observed_roles) == {"goodwill_judge", "goodwill_grounding"}
    run = report["runs"][0]
    assert run["snapshots"][-1]["snapshot"]["m"]["value"] == 76.0
    assert run["quality_preconditions"]["real_model_quality_executed"] is False
    calls = [call for call in run["calls"] if call["role"] == "goodwill_judge"]
    draft_bodies = []
    for body in observed_bodies:
        messages = body["messages"]
        assert isinstance(messages, list)
        if json.loads(messages[0]["content"])["role"] == "goodwill_judge":
            draft_bodies.append(body)
    assert len(calls) == len(draft_bodies)
    reviews = [call for call in run["calls"] if call["role"] == "goodwill_grounding"]
    assert reviews and all(call["usage_origin"] == "test_transport_fixture" for call in reviews)
    assert all("value" not in call["input"]["draft"] for call in reviews)
    for review in reviews:
        draft = next(
            call
            for call in calls
            if call["input"]["batch_id"] == review["input"]["canonical_input"]["batch_id"]
        )
        assert review["input"]["draft_reference_legend"] == draft["wire"]["alias_to_id"]
    for call, body in zip(calls, draft_bodies, strict=True):
        assert call["input_representation"] == "canonical_provider_argument"
        assert call["instructions_representation"] == "canonical_provider_argument"
        codec = encode_goodwill(call["input"])
        assert call["wire"]["codec_version"] == CODEC_VERSION
        assert call["wire"]["canonical_sha256"] == codec.audit_manifest()["canonical_sha256"]
        assert call["wire"]["wire_sha256"] == codec.audit_manifest()["wire_sha256"]
        assert call["wire"]["alias_to_id"] == dict(codec.alias_to_id)
        assert call["wire"]["status"] == "transport_attempted"
        assert call["wire"]["request_attempts"] == call["usage"]["requests"]
        messages = body["messages"]
        assert isinstance(messages, list)
        sent_instructions = json.loads(messages[0]["content"])["instructions"]
        sent_input = json.loads(messages[1]["content"])
        assert call["wire"]["instructions"] == sent_instructions
        assert call["wire"]["prompt_hash"] == evaluation_cases.fingerprint(sent_instructions)
        assert call["prompt_hash"] != call["wire"]["prompt_hash"]
        assert codec.restore_state(sent_input) == call["input"]
        assert call["output"]["covered_npc_ids"] == call["input"]["scoring_npc_ids"]
    assert "offline-test-key" not in json.dumps(report)


@pytest.mark.parametrize("final_wall_time", [1.1, 2.0])
def test_constructed_replay_waits_for_external_judge_without_advancing_world_time(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, final_wall_time: float
) -> None:
    clock = evaluation_cases.ReplayClock()
    monkeypatch.setattr(evaluation_cases, "ReplayClock", lambda: clock)
    wall_time = [0.0]
    monkeypatch.setattr(evaluation_cases, "monotonic", lambda: wall_time[0])
    advance = clock.advance

    def construction_near_deadline(seconds: float) -> None:
        advance(seconds)
        if seconds == 0.5 and wall_time[0] == 0.0:
            wall_time[0] = 0.9

    monkeypatch.setattr(clock, "advance", construction_near_deadline)
    case = next(case for case in load_cases(CORPUS).cases if case.id == "ZH04")
    delayed = False

    async def reply(request: httpx.Request) -> httpx.Response:
        nonlocal delayed
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        if role == "goodwill_grounding":
            return authored_grounding_response(state, "drain-judge-test")
        memories = [memory for member in state["members"] for memory in member["memories"]]
        constructed = sum(item["kind"] == "utterance" for item in state["evidence"]) == 2 and all(
            any(case.reflection[seed] in item["text"] for item in memories)
            for seed in ("lin", "chen")
        )
        if constructed and not delayed:
            delayed = True
            # The last request starts near the construction deadline. Let that
            # deadline pass before replying or exhaust the fresh bounded drain.
            wall_time[0] = 0.9
            await asyncio.sleep(0.05)
            wall_time[0] = final_wall_time
            await asyncio.sleep(0.1)
        return httpx.Response(
            200,
            json={
                "model": "drain-judge-test",
                "usage": {"total_tokens": 17},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "value": 63.0,
                                    "reason": "外部响应只验证完整构造后的合法结算。",
                                    "evidence_ids": [memories[0]["id"]],
                                    "covered_npc_ids": state["scoring_npc_ids"],
                                },
                                ensure_ascii=False,
                            )
                        },
                    }
                ],
            },
        )

    report = run_evaluation(
        CORPUS,
        tmp_path,
        case_ids=["ZH04"],
        live=True,
        environ={
            "CHOICE_AI_MODE": "live",
            "CHOICE_LLM_API_KEY": "offline-test-key",
            "CHOICE_LLM_BASE_URL": "https://evaluation.invalid/v1",
            "CHOICE_LLM_MODEL": "drain-judge-test",
        },
        live_transport=httpx.MockTransport(reply),
        phase_timeout_seconds=1.0,
    )
    run = report["runs"][0]
    assert delayed
    constructed = next(
        row["snapshot"] for row in run["snapshots"] if row["stage"] == "construction_completed"
    )
    final = run["snapshots"][-1]["snapshot"]
    assert final["simulation_time_ms"] == constructed["simulation_time_ms"]
    assert final["epoch"] == constructed["epoch"] == 1
    assert final["paused"] is False
    assert len(constructed["dialogue_turns"]) == 2
    assert final["m"]["value"] == 63.0
    if final_wall_time == 1.1:
        assert run["status"] == "replayed", run.get("missing_checkpoints")
        assert run["missing_checkpoints"] == []
        assert final["m"]["pending"] is False
    else:
        assert run["status"] == "incomplete"
        assert run["incomplete_reason"] == "deadline_exceeded"
        assert run["incomplete_phase"] == "drain"
        assert {"judged", "settled"} <= set(run["missing_checkpoints"])
        assert run["construction_checkpoints"]["planned_dialogue"] is True
        assert final["m"]["pending"] is True
        assert any(
            call["failure"]["code"] == "cancelled" for call in run["calls"] if call["failure"]
        )
    assert run["evidence_chain"]["valid"]
    assert run["quality_preconditions"]["real_model_quality_executed"] is False


@pytest.mark.parametrize(
    ("final_wall_time", "phase_timeout", "expected_status"),
    [(91.0, None, "replayed"), (246.0, None, "incomplete"), (1.1, 1.0, "incomplete")],
)
def test_live_construction_budget_observes_sequential_grounding_and_retains_sent_usage(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    final_wall_time: float,
    phase_timeout: float | None,
    expected_status: str,
) -> None:
    wall_time = [0.0]
    monkeypatch.setattr(evaluation_cases, "monotonic", lambda: wall_time[0])
    sent_roles: list[str] = []
    delayed = False

    async def reply(request: httpx.Request) -> httpx.Response:
        nonlocal delayed
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        sent_roles.append(role)
        if role == "goodwill_grounding":
            # Initial grading is immediate. Delay an actual post-dialogue review
            # while construction still needs its social checkpoint.
            if not delayed and any(
                item["kind"] == "utterance" for item in state["canonical_input"]["evidence"]
            ):
                delayed = True
                await asyncio.sleep(0.04)
                wall_time[0] = final_wall_time
                await asyncio.sleep(0.15)
            return authored_grounding_response(state, "construction-budget-test")
        assert role == "goodwill_judge"
        return httpx.Response(
            200,
            json={
                "model": "construction-budget-test",
                "usage": {"total_tokens": 17},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "value": 63.0,
                                    "reason": "离线响应只验证阶段预算。",
                                    "evidence_ids": [state["evidence"][0]["id"]],
                                    "covered_npc_ids": state["scoring_npc_ids"],
                                },
                                ensure_ascii=False,
                            )
                        },
                    }
                ],
            },
        )

    report = run_evaluation(
        CORPUS,
        tmp_path,
        case_ids=["ZH30"],
        live=True,
        environ={
            "CHOICE_AI_MODE": "live",
            "CHOICE_LLM_API_KEY": "offline-test-key",
            "CHOICE_LLM_BASE_URL": "https://evaluation.invalid/v1",
            "CHOICE_LLM_MODEL": "construction-budget-test",
            "CHOICE_LLM_TIMEOUT_SECONDS": "120",
        },
        live_transport=httpx.MockTransport(reply),
        phase_timeout_seconds=phase_timeout,
    )
    run = report["runs"][0]
    assert delayed
    assert run["status"] == expected_status, run.get("missing_checkpoints")
    assert run["replay_protocol"]["initial_timeout_seconds"] == 245.0
    expected_phase_budget = 245.0 if phase_timeout is None else phase_timeout
    assert run["replay_protocol"]["construction_timeout_seconds"] == expected_phase_budget
    assert run["replay_protocol"]["drain_timeout_seconds"] == expected_phase_budget
    sent_calls = [call for call in run["calls"] if call["role"] in evaluation_cases.JUDGE_ROLES]
    assert sum(call["usage"]["requests"] for call in sent_calls) == len(sent_roles)
    final = run["snapshots"][-1]["snapshot"]
    if expected_status == "replayed":
        assert run["missing_checkpoints"] == []
        assert final["m"]["pending"] is False
    else:
        assert run["incomplete_reason"] == "deadline_exceeded"
        assert run["incomplete_phase"] == "construction"
        assert {"judged", "settled", "social"} <= set(run["missing_checkpoints"])
        assert final["m"]["pending"] is True
        cancelled = [call for call in sent_calls if call["status"] == "cancelled"]
        assert any(call["role"] == "goodwill_grounding" for call in cancelled)
        assert all(call["transport_status"] == "transport_attempted" for call in cancelled)
        assert all(call["usage"]["requests"] == 1 for call in cancelled)
        assert all(call["accounting"]["unknown_usage_requests"] == 1 for call in cancelled)
        assert run["usage_summary"]["goodwill_grounding"]["unknown_usage_requests"] == 1
    assert run["evidence_chain"]["valid"]
    assert run["quality_preconditions"]["real_model_quality_executed"] is False


def test_slow_rule_replay_retains_semantic_transitions_and_all_provider_calls(
    tmp_path: Path,
) -> None:
    observed_batches: list[dict[str, object]] = []

    async def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        if role == "goodwill_grounding":
            return authored_grounding_response(state, "sampled-judge-test")
        observed_batches.append(state)
        await asyncio.sleep(0.12)
        return httpx.Response(
            200,
            json={
                "model": "sampled-judge-test",
                "usage": {"total_tokens": 17},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "value": 62.0,
                                    "reason": "固定响应只验证公开规则经历与报告采样。",
                                    "evidence_ids": [state["evidence"][0]["id"]],
                                    "covered_npc_ids": state["scoring_npc_ids"],
                                },
                                ensure_ascii=False,
                            )
                        },
                    }
                ],
            },
        )

    report = run_evaluation(
        CORPUS,
        tmp_path,
        case_ids=["ZH30"],
        live=True,
        environ={
            "CHOICE_AI_MODE": "live",
            "CHOICE_LLM_API_KEY": "offline-test-key",
            "CHOICE_LLM_BASE_URL": "https://evaluation.invalid/v1",
            "CHOICE_LLM_MODEL": "sampled-judge-test",
        },
        live_transport=httpx.MockTransport(reply),
        phase_timeout_seconds=4.0,
    )
    run = report["runs"][0]
    assert run["status"] == "replayed", run.get("missing_checkpoints")
    final = run["snapshots"][-1]["snapshot"]
    assert final["social"]["rules"] and len(final["dialogue_turns"]) == 2
    stages = {row["stage"] for row in run["snapshots"]}
    assert {"admitted", "initial_judgment", "construction_completed", "final"} <= stages
    sampling = run["snapshot_sampling"]
    progress = [row for row in run["snapshots"] if row["stage"] == "progress"]
    assert sampling["retained_progress_snapshots"] == len(progress)
    assert len(progress) < sampling["polled_progress_snapshots"] / 2
    assert all(
        {"revision", "simulation_time_ms", "facts", "npcs", "social"} <= row["snapshot"].keys()
        for row in progress
    )
    calls = [call for call in run["calls"] if call["role"] == "goodwill_judge"]
    assert len(calls) == len(observed_batches)
    retained_versions = {row["snapshot"]["fact_version"] for row in run["snapshots"]}
    assert {call["input"]["fact_version"] for call in calls} <= retained_versions
    assert run["evidence_chain"]["valid"]
    saved = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert saved["runs"][0]["calls"] == run["calls"]
    assert saved["runs"][0]["commands"] == run["commands"]


def test_replay_finishes_planned_candidate_before_freezing_the_external_clock(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock = evaluation_cases.ReplayClock()
    advance = clock.advance
    monkeypatch.setattr(evaluation_cases, "ReplayClock", lambda: clock)
    monkeypatch.setattr(clock, "advance", lambda seconds: advance(min(seconds, 0.25)))

    report = run_evaluation(CORPUS, tmp_path, case_ids=["ZH26"], phase_timeout_seconds=2.0)
    run = report["runs"][0]
    assert run["status"] == "replayed", run.get("missing_checkpoints")
    assert run["construction_checkpoints"]["candidate"] is True
    assert any(call["role"] == "detection_verifier" for call in run["calls"])
    constructed = next(
        row["snapshot"] for row in run["snapshots"] if row["stage"] == "construction_completed"
    )
    final = run["snapshots"][-1]["snapshot"]
    assert final["simulation_time_ms"] == constructed["simulation_time_ms"]
    assert final["epoch"] == constructed["epoch"] == 1
    assert len(constructed["dialogue_turns"]) == 2
    assert run["evidence_chain"]["valid"]


@pytest.mark.parametrize("delayed_phase", ["initial", "construction"])
def test_active_public_replay_completes_after_the_original_heartbeat_lease(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, delayed_phase: str
) -> None:
    # Move time near/across the production lease while an external reply waits.
    # Keep ordinary construction at its normal pace so invitations do not expire.
    clock = evaluation_cases.ReplayClock()
    advance = clock.advance
    initial_waiting = Event()
    response_release = Event()
    first_step = True

    def advance_simulation(seconds: float) -> None:
        nonlocal first_step
        if delayed_phase == "initial" and (first_step or initial_waiting.is_set()):
            advance(30.0)
        elif delayed_phase == "construction" and first_step:
            advance(270.0)
        else:
            advance(seconds)
        first_step = False
        if clock() >= 310.0:
            response_release.set()

    monkeypatch.setattr(clock, "advance", advance_simulation)
    monkeypatch.setattr(evaluation_cases, "ReplayClock", lambda: clock)
    started = monotonic()
    monkeypatch.setattr(evaluation_cases, "monotonic", lambda: (monotonic() - started) * 30)
    goodwill_calls = 0

    async def reply(request: httpx.Request) -> httpx.Response:
        nonlocal goodwill_calls
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        if role == "goodwill_grounding":
            return authored_grounding_response(state, "heartbeat-judge-test")
        if role == "goodwill_judge":
            goodwill_calls += 1
            delayed_call = 1 if delayed_phase == "initial" else 2
            if goodwill_calls == delayed_call:
                initial_waiting.set()
                try:
                    await asyncio.to_thread(response_release.wait)
                finally:
                    initial_waiting.clear()
            evidence = [record for member in state["members"] for record in member["memories"]]
            output = {
                "value": 50.0,
                "reason": "只测试活客户端跨租约继续完成公开构造与结算。",
                "evidence_ids": [evidence[0]["id"]],
                "covered_npc_ids": state["scoring_npc_ids"],
            }
        else:
            assert role == "detection_verifier"
            output = {
                "verified": False,
                "reason": "离线接口替身保留正常公开组织的独立核验。",
                "evidence_ids": state["candidate"]["evidence_ids"],
            }
        return httpx.Response(
            200,
            json={
                "model": "heartbeat-judge-test",
                "usage": {"total_tokens": 17},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(output, ensure_ascii=False)},
                    }
                ],
            },
        )

    report = run_evaluation(
        CORPUS,
        tmp_path,
        case_ids=["ZH26"],
        live=True,
        environ={
            "CHOICE_AI_MODE": "live",
            "CHOICE_LLM_API_KEY": "offline-test-key",
            "CHOICE_LLM_BASE_URL": "https://evaluation.invalid/v1",
            "CHOICE_LLM_MODEL": "heartbeat-judge-test",
        },
        live_transport=httpx.MockTransport(reply),
    )
    replay = report["runs"][0]
    final = replay["snapshots"][-1]["snapshot"]
    assert replay["status"] == "replayed", replay.get("missing_checkpoints")
    assert final["simulation_time_ms"] > 300_000
    assert final["simulation_mode"] == "foreground"
    assert final["m"]["pending"] is False
    assert len(final["dialogue_turns"]) == 2
    assert all(replay["construction_checkpoints"].values())
    assert replay["evidence_chain"]["valid"] is True
    assert replay["provider_failures"] == []
    if delayed_phase == "initial":
        initial_judgment = next(
            row["snapshot"] for row in replay["snapshots"] if row["stage"] == "initial_judgment"
        )
        assert initial_judgment["simulation_time_ms"] > 300_000
    assert report["mode"] == "live_mock"
    assert report["quality_status"] == "not_assessed_fixture"
    assert replay["quality_preconditions"]["real_model_quality_executed"] is False
    assert replay["usage_summary"]["goodwill_judge"]["usage_origin"] == "test_transport_fixture"


def test_default_fixture_ignores_live_configuration_and_preserves_existing_report(
    tmp_path: Path,
) -> None:
    report = run_evaluation(
        CORPUS,
        tmp_path,
        case_ids=["ZH04"],
        environ={
            "CHOICE_AI_MODE": "live",
            "CHOICE_LLM_API_KEY": "not-sent-key",
            "CHOICE_LLM_BASE_URL": "https://never-called.invalid/v1",
            "CHOICE_LLM_MODEL": "never-called-model",
        },
    )
    assert report["mode"] == "fixture"
    assert all(
        run["quality_preconditions"]["real_model_quality_executed"] is False
        for run in report["runs"]
    )
    original = (tmp_path / "report.json").read_bytes()
    with pytest.raises(ValueError, match="preserve"):
        run_evaluation(CORPUS, tmp_path, case_ids=["ZH04"])
    assert (tmp_path / "report.json").read_bytes() == original


@pytest.mark.parametrize("initial_value", [0.0, 20.0])
def test_early_live_judgment_archive_preserves_history_and_reports_incomplete_construction(
    tmp_path: Path, initial_value: float
) -> None:
    def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        state = json.loads(body["messages"][1]["content"])
        role = json.loads(body["messages"][0]["content"])["role"]
        if role == "goodwill_grounding":
            return authored_grounding_response(state, "early-archive-judge-test")
        evidence = [record for member in state["members"] for record in member["memories"]]
        return httpx.Response(
            200,
            json={
                "model": "early-archive-judge-test",
                "usage": {"total_tokens": 17},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "value": initial_value,
                                    "reason": "初始材料已达到低分归档条件，尚未形成计划对话。",
                                    "evidence_ids": [evidence[0]["id"]],
                                    "covered_npc_ids": state["scoring_npc_ids"],
                                },
                                ensure_ascii=False,
                            )
                        },
                    }
                ],
            },
        )

    report = run_evaluation(
        CORPUS,
        tmp_path,
        case_ids=["ZH04"],
        live=True,
        environ={
            "CHOICE_AI_MODE": "live",
            "CHOICE_LLM_API_KEY": "offline-test-key",
            "CHOICE_LLM_BASE_URL": "https://evaluation.invalid/v1",
            "CHOICE_LLM_MODEL": "early-archive-judge-test",
        },
        live_transport=httpx.MockTransport(reply),
    )
    run = report["runs"][0]
    final = run["snapshots"][-1]["snapshot"]
    assert final["simulation_mode"] == "stopped"
    assert final["archive"] is not None
    assert final["m"]["value"] == initial_value
    assert final["dialogue_turns"] == []
    assert run["quality_preconditions"]["planned_dialogue_completed"] is False
    assert run["status"] == "incomplete"
    assert run["incomplete_reason"] == "event_stopped"
    assert {"built", "reflected"} <= set(run["missing_checkpoints"])
    assert report["status"] == "failures_reported"
    assert report["comparisons"][0]["incomplete_runs"] == 1
    assert report["comparisons"][0]["completed_runs"] == 0
    assert report["comparisons"][0]["failures"] == 1
    assert report["comparisons"][0]["observed_scores"] == []
    assert report["comparisons"][0]["observed_orders"] == []
    assert report["comparisons"][0]["incomplete_observations"][0]["score"] == initial_value
    saved = json.loads((tmp_path / "report.json").read_text(encoding="utf-8"))
    assert saved["status"] == "failures_reported"

    # Exercise the actual CLI exit contract using an explicit offline response,
    # while the run above separately exercises the live role via MockTransport.
    corpus = json.loads(CORPUS.read_text(encoding="utf-8"))
    corpus["cases"] = [case for case in corpus["cases"] if case["id"] == "ZH04"]
    corpus["cases"][0]["fixture"]["initial_value"] = initial_value
    cli_corpus = tmp_path / "early-archive-corpus.json"
    cli_corpus.write_text(json.dumps(corpus, ensure_ascii=False), encoding="utf-8")
    workspace = CORPUS.parents[2]
    completed = subprocess.run(
        [
            sys.executable,
            str(workspace / "tools/judge_quality.py"),
            "--corpus",
            str(cli_corpus),
            "--case",
            "ZH04",
            "--output",
            str(tmp_path / "cli"),
        ],
        cwd=workspace,
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert completed.returncode == 1
    assert json.loads(completed.stdout)["status"] == "failures_reported"
    cli_report = json.loads((tmp_path / "cli/report.json").read_text(encoding="utf-8"))
    assert cli_report["runs"][0]["status"] == "incomplete"
