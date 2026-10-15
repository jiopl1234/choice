"""Candidate score explanations through normal game HTTP operations."""

import json
import sqlite3
import subprocess
from pathlib import Path
from threading import Thread
from time import monotonic, sleep

import httpx
import pytest
import uvicorn
from choice.ai import (
    AIConfig,
    AIProviders,
    LLMProvider,
    ModelResult,
    ProviderConfig,
    create_providers,
)
from choice.app import create_app
from fastapi.testclient import TestClient

from tools.run_game import client_environment, find_godot, free_port

TOKEN = "source-bound-session-fixture"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
PRIVATE = "我今天仍因过去被忽视而担心，尚未告诉其他人。"


class WaitingNPCs:
    async def choose(self, state, question, options):
        return ModelResult("wait", "fixture", "waiting-npcs")

    async def aclose(self):
        pass


def catalog_with_private_memory(tmp_path, generated=False):
    original = Path(__file__).resolve().parents[2] / "backend/choice/data/ordinary_day.json"
    catalog = json.loads(original.read_text(encoding="utf-8"))
    catalog["events"][0]["npcs"][0]["memories"].append(
        {
            "id": "private-basis",
            "kind": "experience",
            "text": PRIVATE,
            "source": "lin",
            "simulation_time_ms": 0,
        }
    )
    if generated:
        catalog["events"][0]["generation"] = {
            "schema_version": 1,
            "fields": ["npc.name"],
            "guidance": "保留普通邻里角色。",
        }
    path = tmp_path / "templates.json"
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    return path


def observed(client, event_id, predicate):
    deadline = monotonic() + 3
    while monotonic() < deadline:
        response = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH)
        assert response.status_code == 200
        snapshot = response.json()
        if predicate(snapshot):
            return snapshot
        sleep(0.005)
    raise AssertionError(f"Expected game state was not observed: {snapshot['m']}")


def score_provider(calls, value=63.25):
    async def respond(request):
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        calls.append(role)
        state = json.loads(body["messages"][1]["content"])
        if role == "event_generator":
            payload = {"npcs": [{"slot_id": n["id"], "name": n["name"]} for n in state["slots"]]}
        else:
            assert role == "goodwill_judge:source_bound"
            state = state["canonical_input"]
            memory = state["members"][0]["memories"][-1]
            payload = {
                "value": value,
                "assessments": [
                    {
                        "dimension": dim,
                        "evaluation": "unknown",
                        "npc_ids": state["scoring_npc_ids"],
                        "evidence_ids": [memory["id"]],
                    }
                    for dim in ["friendliness", "trust", "cooperation"]
                ],
                "covered_npc_ids": state["scoring_npc_ids"],
            }
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
                "usage": {"prompt_tokens": 100, "completion_tokens": 30, "total_tokens": 130},
            },
        )

    return LLMProvider(
        ProviderConfig(
            "local-test-secret-73813", "https://fixture.invalid/v1", "source-bound-fixture"
        ),
        transport=httpx.MockTransport(respond),
    )


@pytest.mark.parametrize(
    ("value", "outcome"), [(63.25, "challenge"), (20.0, "failure"), (80.0, "success")]
)
def test_full_view_explains_m_with_sources_and_limited_view_hides_them(tmp_path, value, outcome):
    calls = []
    providers = create_providers(
        AIConfig.from_env(
            {
                "CHOICE_AI_MODE": "fixture",
                "CHOICE_GOODWILL_PROFILE": "source_bound",
            }
        )
    )
    providers.decision, providers.llm = WaitingNPCs(), score_provider(calls, value)
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        template_path=catalog_with_private_memory(tmp_path),
        clock=lambda: 0.0,
        tick_interval_seconds=0.005,
        providers=providers,
    )
    with TestClient(app) as client:
        entered = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "ordinary-afternoon",
                "request_id": "enter-source-bound",
            },
        )
        assert entered.status_code == 201
        event_id = entered.json()["event_id"]
        full = observed(client, event_id, lambda row: not row["m"]["pending"])
        assert full["m"]["value"] == value
        assert full["outcome"] == outcome
        explanation = full["m"]["explanation"]
        assert explanation["value"] == value
        assert explanation["event_id"] == event_id
        assert explanation["fact_version"] == full["fact_version"]
        assert explanation["version"] == "source-bound-score-v2"
        assert explanation["sources"][0]["record"]["text"].endswith(PRIVATE)
        assert explanation["sources"][0]["memory_owner_npc_id"] == full["npcs"][0]["id"]
        assert explanation["sources"][0]["record"]["public"] is False
        limited = client.get(f"/v1/events/{event_id}/snapshot?view=limited", headers=AUTH).json()
        assert limited["m"]["value"] == value
        assert "explanation" not in limited["m"]
        assert PRIVATE not in json.dumps(limited, ensure_ascii=False)
        assert calls == ["goodwill_judge:source_bound"]
        usage = client.get("/v1/usage", headers=AUTH).json()["calls"]
        scores = [c for c in usage if c["role"] == "goodwill_judge:source_bound"]
        assert len(scores) == 1 and scores[0]["reported_tokens"] == 130

    with TestClient(
        create_app(db_path=tmp_path / "world.sqlite3", session_token=TOKEN)
    ) as reopened:
        saved = observed(reopened, event_id, lambda row: row["paused"])
        assert saved["m"] == full["m"]
        assert saved["outcome"] == outcome
        if outcome == "failure":
            assert saved["simulation_mode"] == "stopped"
            assert saved["archive"]["batch_id"] == explanation["batch_id"]
            assert (
                reopened.post(
                    f"/v1/events/{event_id}/interventions",
                    headers=AUTH,
                    json={
                        "text": "重新开始这件事",
                        "request_id": "no-retry-bound-archive",
                    },
                ).status_code
                == 409
            )


def test_prepared_event_uses_selected_initial_judge_and_records_its_actual_policy(tmp_path):
    calls = []
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        template_path=catalog_with_private_memory(tmp_path, generated=True),
        clock=lambda: 0.0,
        tick_interval_seconds=0.005,
        providers=AIProviders(WaitingNPCs(), score_provider(calls), "fixture", "source_bound"),
    )
    with TestClient(app) as client:
        request_id = "prepare-source-bound"
        result = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "ordinary-afternoon",
                "request_id": request_id,
            },
        )
        assert result.status_code == 202
        deadline = monotonic() + 3
        while monotonic() < deadline:
            prepared = client.get(f"/v1/preparations/{request_id}", headers=AUTH).json()
            if prepared["status"] in {"ready", "failed"}:
                break
            sleep(0.005)
        assert prepared["status"] == "ready", prepared
        full = observed(client, prepared["event_id"], lambda row: "explanation" in row["m"])
        assert full["m"]["value"] == 63.25
        assert calls == ["event_generator", "goodwill_judge:source_bound"]
        metadata = full["preparation"]
        assert metadata["judge_call"]["role"] == "goodwill_judge:source_bound"
        assert metadata["grounding_call"] is None
        initial = metadata["initial_evaluation"]
        assert initial["grounding_prompt_version"] is None
        assert initial["evidence_version"] == "source-bound-score-v2"
        assert initial["prompt_version"].startswith("goodwill_judge:source_bound-")
        assert initial["batch_id"] == full["m"]["explanation"]["batch_id"]
        usage = client.get("/v1/usage", headers=AUTH).json()["calls"]
        score_call = next(c for c in usage if c["role"] == "goodwill_judge:source_bound")
        assert score_call["prompt_version"] == initial["prompt_version"]
        assert score_call["evaluation_version"] == initial["evidence_version"]
        with sqlite3.connect(tmp_path / "world.sqlite3") as connection:
            row = connection.execute(
                "SELECT details FROM model_usage WHERE role=?", ("goodwill_judge:source_bound",)
            ).fetchone()
        audit = json.loads(row[0])["judge_audit"]
        assert audit["input"] == initial["evidence_snapshot"]
        legend = dict(audit["output_reference_legend"])
        encoded = audit["output"]["assessments"][0]["evidence_ids"]
        assert [legend[identity] for identity in encoded] == (
            full["m"]["explanation"]["assessments"][0]["evidence_ids"]
        )
        usage = client.get("/v1/usage", headers=AUTH).json()["calls"]
        scores = [c for c in usage if c["role"] == "goodwill_judge:source_bound"]
        assert len(scores) == 1 and scores[0]["reported_tokens"] == 130


def test_changed_scoring_profile_preserves_explanation_and_requires_future_policy_choice(tmp_path):
    calls = []
    catalog = catalog_with_private_memory(tmp_path)

    def app(profile):
        return create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=catalog,
            clock=lambda: 0.0,
            tick_interval_seconds=0.005,
            providers=AIProviders(WaitingNPCs(), score_provider(calls), "fixture", profile),
        )

    with TestClient(app("source_bound")) as client:
        response = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "ordinary-afternoon",
                "request_id": "enter-recover-bound",
            },
        )
        assert response.status_code == 201
        event_id = response.json()["event_id"]
        before = observed(client, event_id, lambda row: not row["m"]["pending"])

    with TestClient(app("grounded_text")) as client:
        after = observed(client, event_id, lambda row: row["paused"])
        assert after["m"] == before["m"]
        assert after["archive_versioning"]["continuation_status"] == "decision_required"
        historical_policy = after["history_provenance"]["policies"][-1]
        assert historical_policy["evaluation_version"] == "source-bound-score-v2"
        assert "goodwill_judge:source_bound" in historical_policy["prompt_versions"]
        assert "goodwill_grounding" not in historical_policy["prompt_versions"]
        limited = client.get(f"/v1/events/{event_id}/snapshot?view=limited", headers=AUTH).json()
        assert "explanation" not in limited["m"]
        assert PRIVATE not in json.dumps(limited, ensure_ascii=False)
        assert calls == ["goodwill_judge:source_bound"]


@pytest.mark.parametrize(
    ("profile", "duplicate_order"),
    [("source_bound", None), ("source_reviewed", None)]
    + [("source_reviewed", order) for order in ("same", "reversed", "rotated")],
)
def test_godot_shows_original_score_sources_and_clears_them_on_view_switch(
    tmp_path, profile, duplicate_order
):
    godot = find_godot(None)
    assert godot is not None, "Set CHOICE_GODOT for the real-client acceptance."
    calls = []
    if profile == "source_reviewed":
        from test_reviewed_score_session import reviewed_provider

        def duplicate_assessment(payload):
            if duplicate_order is None:
                return
            duplicate = dict(payload["assessments"][0])
            members = duplicate["npc_ids"]
            if duplicate_order == "reversed":
                duplicate["npc_ids"] = list(reversed(members))
            elif duplicate_order == "rotated":
                duplicate["npc_ids"] = members[1:] + members[:1]
            payload["assessments"].append(duplicate)

        llm = reviewed_provider(calls, "supported", 63.25, balance_transform=duplicate_assessment)
    else:
        llm = score_provider(calls)
    app = create_app(
        db_path=tmp_path / "client.sqlite3",
        session_token=TOKEN,
        template_path=catalog_with_private_memory(tmp_path),
        clock=lambda: 0.0,
        tick_interval_seconds=0.005,
        providers=AIProviders(WaitingNPCs(), llm, "fixture", profile),
    )
    port = free_port()
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    thread = Thread(target=server.run, daemon=True)
    thread.start()
    try:
        deadline = monotonic() + 5
        while not server.started and thread.is_alive() and monotonic() < deadline:
            sleep(0.01)
        assert server.started
        environment = client_environment(f"http://127.0.0.1:{port}", TOKEN)
        environment["CHOICE_TEST_REVIEWED_SCORE"] = "1" if profile == "source_reviewed" else "0"
        environment["CHOICE_TEST_DUPLICATE_SCORE"] = "1" if duplicate_order else "0"
        result = subprocess.run(
            [
                str(godot),
                "--headless",
                "--path",
                str(Path(__file__).resolve().parents[2] / "game"),
                "--script",
                "res://tests/score_explanation_smoke.gd",
            ],
            env=environment,
            capture_output=True,
            text=True,
            encoding="utf-8",
            timeout=40,
            check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        output = result.stdout + result.stderr
        assert result.returncode == 0, output
        assert "UI_SCORE_SOURCES_PASS" in output, output
        assert "SCRIPT ERROR" not in output and "ERROR:" not in output, output
        if profile == "source_bound":
            assert calls == ["goodwill_judge:source_bound"]
        else:
            assert [role for role, _ in calls].count("goodwill_judge:source_balance") == 1
            assert [role for role, _ in calls].count("goodwill_grounding:polarity_batch_probe") == 3
    finally:
        server.should_exit = True
        thread.join(timeout=5)
        assert not thread.is_alive()
