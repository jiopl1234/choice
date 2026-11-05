"""Public sessions and real adapters; all external responses are explicit fixtures."""

import json
import sqlite3
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import pytest
from choice.app import create_app
from choice.capacity_probe import FixturePolicy, OfflineModels, ProbeOptions, run_probe
from fastapi.testclient import TestClient

from tools.capacity_report import main, render_markdown


def test_public_twenty_npc_foreground_and_three_distinct_backgrounds_ignore_live_env(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHOICE_AI_MODE", "live")
    monkeypatch.setenv("CHOICE_LLM_MAX_CONCURRENCY", "invalid-ambient-setting")
    token = "capacity-test-local-token"
    auth = {"Authorization": f"Bearer {token}"}
    models = OfflineModels(FixturePolicy(delay_seconds=0.005))
    with TestClient(
        create_app(
            db_path=tmp_path / "capacity.sqlite3",
            session_token=token,
            providers=models.providers(),
            tick_interval_seconds=0.01,
        )
    ) as client:
        client.post(
            "/v1/session/pause",
            headers=auth,
            json={"paused": True, "request_id": "prepare-load"},
        ).raise_for_status()
        identities = []
        for index, template_id in enumerate(
            (
                "street-tea-break",
                "ordinary-afternoon",
                "neighborhood-reading",
                "park-evening",
            )
        ):
            entered = client.post(
                "/v1/events",
                headers=auth,
                json={"template_id": template_id, "request_id": f"enter-{index}"},
            )
            assert entered.status_code == 201, entered.text
            identities.append(entered.json()["event_id"])
        focused = client.post(
            "/v1/focus",
            headers=auth,
            json={"event_id": identities[0], "request_id": "explicit-foreground"},
        )
        assert focused.status_code == 200
        assert len(focused.json()["npcs"]) == 20
        client.post(
            "/v1/session/pause",
            headers=auth,
            json={"paused": False, "request_id": "start-load"},
        ).raise_for_status()
        deadline = monotonic() + 3
        calls = []
        while monotonic() < deadline:
            calls = client.get("/v1/usage", headers=auth).json()["calls"]
            if {call["event_id"] for call in calls if call["role"] == "npc_decision"} == set(
                identities
            ):
                break
            sleep(0.01)
        assert {call["event_id"] for call in calls} == set(identities)
        assert all(call["provider"] in {"jev", "llm"} for call in calls)
        assert any(call["role"] == "npc_decision" for call in calls)
        diagnostics = client.get("/v1/diagnostics", headers=auth).json()
        assert diagnostics["scheduler"]["max_active"] == 8
        assert diagnostics["scheduler"]["max_queued"] == 64
        snapshots = [
            client.get(f"/v1/events/{identity}/snapshot", headers=auth).json()
            for identity in identities
        ]
        assert [len(row["npcs"]) for row in snapshots] == [20, 3, 6, 4]
        assert [row["simulation_mode"] for row in snapshots] == [
            "foreground",
            "background",
            "background",
            "background",
        ]
        assert all(call["cost_status"] == "unknown" for call in calls)
        foreground_npcs = {item["id"] for item in snapshots[0]["npcs"]}
        decisions = [call for call in calls if call["role"] == "npc_decision"]
        # Every NPC-owned model record names its actor; event-level roles never invent one.
        assert decisions and all(call.get("npc_id") for call in decisions)
        assert {call["npc_id"] for call in decisions if call["event_id"] == identities[0]} <= (
            foreground_npcs
        )
        npc_roles = {"npc_decision", "npc_dialogue", "npc_reflection"}
        assert all(call.get("npc_id") for call in calls if call["role"] in npc_roles)
        assert all("npc_id" not in call for call in calls if call["role"] not in npc_roles)
        assert client.post("/v1/session/shutdown", headers=auth).json() == {"saved": True}
    committed = [
        json.loads(details)
        for (details,) in sqlite3.connect(tmp_path / "capacity.sqlite3").execute(
            "SELECT details FROM event_log WHERE kind='npc_action_committed'"
        )
    ]
    assert committed and all(item["npc_id"] and "epoch" in item for item in committed)


def test_probe_report_contains_public_measurements_and_keeps_real_capacity_unknown(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHOICE_AI_MODE", "live")
    monkeypatch.setenv("CHOICE_LLM_MAX_CONCURRENCY", "malformed-unused-live-setting")
    report = run_probe(
        ProbeOptions(
            duration_seconds=0.4,
            sample_interval_seconds=0.04,
            usage_interval_seconds=0.1,
            fixture=FixturePolicy(0.005),
        ),
        tmp_path / "probe.sqlite3",
    )
    assert report["status"] == "completed", report["reason"]
    assert report["mode"] == "fixture"
    assert report["capacity_verdict"] == "not_assessed"
    assert report["quality_verdict"] == "not_run"
    assert [event["npc_count"] for event in report["workload"]] == [20, 3, 6, 4]
    assert [event["actual_mode"] for event in report["workload"]] == [
        "foreground",
        "background",
        "background",
        "background",
    ]
    assert all(
        event["template_version"] and event["simulated_ms"] > 0 for event in report["workload"]
    )
    assert report["cleanup"]["paused"] is True and report["cleanup"]["saved"] is True
    assert report["measured_wall_seconds"] >= 0.4
    metrics = report["metrics"]
    assert metrics["all_calls"]["requests"] > 0
    assert metrics["all_calls"]["latency_ms"]["p95"] > 0
    assert metrics["sampled_active_peak"] <= 8
    assert metrics["sampled_queue_peak"] <= 64
    assert metrics["tokens"]["input_tokens"]["known_subtotal"] > 0
    assert metrics["tokens"]["output_tokens"]["known_subtotal"] > 0
    assert metrics["cost"]["status"] == "unknown" and metrics["cost"]["amount"] is None
    assert set(metrics["model_ids_observed"]) == {
        "capacity-fixture-decision",
        "capacity-fixture-completion",
    }
    assert all(event["requests"] > 0 for event in metrics["by_event"].values())
    foreground = report["workload"][0]
    per_npc = foreground["npc_actions"]
    assert per_npc["npc_count"] == 20
    assert per_npc["adopted_action_npc_count"] + len(per_npc["npcs_without_adopted_action"]) == 20
    assert set(per_npc["npcs_without_adopted_action"]) <= set(foreground["npc_ids"])
    assert per_npc["adopted_action_npc_count"] > 0
    assert per_npc["actions_without_npc_id"] == 0
    markdown = render_markdown(report)
    assert "20 人中至少一次被采用的行动" in markdown
    assert len(report["samples"]) >= 3 and report["sampled_jobs"]


def test_rate_limit_failures_and_unknown_usage_are_reported_without_invented_cost(
    tmp_path: Path,
) -> None:
    report = run_probe(
        ProbeOptions(
            duration_seconds=0.3,
            sample_interval_seconds=0.03,
            fixture=FixturePolicy(0.01, failure_every=2),
        ),
        tmp_path / "rate-limit.sqlite3",
    )
    assert report["status"] == "completed", report["reason"]
    assert report["metrics"]["all_calls"]["failures"]["rate_limit"] > 0
    assert report["metrics"]["unknown_usage_requests"] > 0
    assert report["metrics"]["tokens"]["total_tokens"]["unknown_records"] > 0
    assert report["metrics"]["cost"]["amount"] is None
    assert report["cleanup"]["saved"] is True


@pytest.mark.parametrize("stop", ["requested", "timeout"])
def test_partial_probe_saves_and_pauses_instead_of_claiming_success(
    tmp_path: Path, stop: str
) -> None:
    stop_event = Event()
    if stop == "requested":
        stop_event.set()
    report = run_probe(
        ProbeOptions(
            duration_seconds=1.0,
            sample_interval_seconds=0.03,
            fixture=FixturePolicy(0.05),
            timeout_seconds=0.1 if stop == "timeout" else None,
        ),
        tmp_path / "partial.sqlite3",
        stop_event=stop_event,
    )
    assert report["status"] == "partial"
    assert report["reason"] == ("stop_requested" if stop == "requested" else "wall_timeout")
    assert report["cleanup"]["paused"] is True and report["cleanup"]["saved"] is True
    assert report["capacity_verdict"] == "not_assessed"
    assert all(event["paused"] for event in report["workload"])


@pytest.mark.parametrize("environ", [{}, {"CHOICE_AI_MODE": "live"}])
def test_explicit_live_without_complete_configuration_is_not_run_and_makes_no_save(
    tmp_path: Path,
    environ: dict[str, str],
) -> None:
    database = tmp_path / "never-created.sqlite3"
    report = run_probe(ProbeOptions(duration_seconds=0.1, live=True), database, environ=environ)
    assert report["status"] == "not_run"
    assert report["reason"] == "live_mode_and_complete_jev_llm_configuration_required"
    assert "metrics" not in report and "samples" not in report
    assert not database.exists()


def test_default_cli_writes_json_markdown_and_preserves_its_fresh_saved_session(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHOICE_AI_MODE", "live")
    monkeypatch.setenv("CHOICE_JEV_MAX_REQUESTS_PER_WINDOW", "ignored-invalid-setting")
    output = tmp_path / "fixture.json"
    assert main(["--duration", "0.2", "--output", str(output)]) == 0
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["mode"] == "fixture" and report["status"] == "completed"
    assert Path(report["database"]).exists()
    assert report["cleanup"]["saved"] is True
    markdown = output.with_suffix(".md").read_text(encoding="utf-8")
    assert "真实模型容量未评定" in markdown and "费用估算（非账单）" in markdown
    assert report["metrics"]["cost"]["status"] == "not_billable_fixture"
    assert report["metrics"]["cost"]["amount_max"] is None
    assert "offline-key" not in output.read_text(encoding="utf-8")


def test_legacy_usage_without_npc_id_is_counted_as_unattributed_not_as_acting() -> None:
    from choice.capacity_probe import summarize_npc_actions

    calls = [
        {"role": "npc_decision", "adopted": True, "npc_id": "a"},
        {"role": "npc_decision", "adopted": True},
        {"role": "npc_decision", "adopted": False, "npc_id": "b"},
        {"role": "npc_dialogue", "adopted": True, "npc_id": "c"},
    ]
    result = summarize_npc_actions(["a", "b", "c"], calls)
    assert result["adopted_action_npc_count"] == 1
    assert result["npcs_without_adopted_action"] == ["b", "c"]
    assert result["adopted_actions"] == 2 and result["actions_without_npc_id"] == 1


def test_live_cli_without_configuration_writes_not_run_report(tmp_path: Path) -> None:
    output = tmp_path / "not-run.json"
    assert main(["--live", "--output", str(output)]) == 2
    report = json.loads(output.read_text(encoding="utf-8"))
    assert report["status"] == "not_run"
    assert report["requested_duration_seconds"] == 3600.0
    assert not Path(report["database"]).exists()
    assert "not_run" in output.with_suffix(".md").read_text(encoding="utf-8")


@pytest.mark.parametrize("duration", ["nan", "inf", "0", "14401"])
def test_cli_invalid_duration_exits_before_starting_or_writing_a_session(
    tmp_path: Path,
    duration: str,
) -> None:
    output = tmp_path / "invalid.json"
    with pytest.raises(SystemExit) as error:
        main(["--duration", duration, "--output", str(output)])
    assert error.value.code == 2
    assert not output.exists()
