"""Evaluation delivery through public replay and CLI boundaries."""

import json
import os
import subprocess
import sys
from pathlib import Path

import httpx
import pytest
from choice.evaluation_cases import load_cases, run_evaluation

CORPUS = Path(__file__).resolve().parents[2] / "fixtures/evaluation/chinese_daily_cases.json"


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

    def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        observed_roles.append(role)
        state = json.loads(body["messages"][1]["content"])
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
    assert set(observed_roles) == {"goodwill_judge"}
    run = report["runs"][0]
    assert run["snapshots"][-1]["snapshot"]["m"]["value"] == 76.0
    assert run["quality_preconditions"]["real_model_quality_executed"] is False
    assert "offline-test-key" not in json.dumps(report)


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
