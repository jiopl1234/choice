"""Social/life boundaries through real HTTP and external SDK/model transports."""

import json
from pathlib import Path
from typing import Any

import pytest
from choice.app import create_app
from fastapi.testclient import TestClient
from test_social import (
    AUTH,
    TOKEN,
    ManualClock,
    SocialModels,
    enter_social,
    invitation_step,
    post_opportunity,
    snapshot_until,
    social_scene,
)


def rest_promise_scene(tmp_path: Path, duration_ms: int) -> Path:
    path = social_scene(tmp_path)
    catalog: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    scene = catalog["events"][0]
    scene["modules"].append(
        {
            "name": "needs",
            "version": "1",
            "dependencies": ["movement", "facilities", "conversation"],
        }
    )
    scene["capabilities"].append("rest")
    scene["life"] = {
        "needs": {
            "enabled": ["fatigue"],
            "idle": {
                "thirst_per_minute": 0.0,
                "fatigue_per_minute": 0.0,
                "comfort_per_minute": 0.0,
            },
            "rest_profiles": [
                {
                    "id": "meeting-rest",
                    "facility_ids": ["common-table"],
                    "duration_ms": duration_ms,
                    "fatigue_recovery_per_minute": 30.0,
                    "comfort_recovery_per_minute": 0.0,
                }
            ],
        }
    }
    for npc in scene["npcs"]:
        npc["needs"] = {"fatigue": 80.0}
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.mark.parametrize("duration_ms", [3000, 2000], ids=["fulfilled", "short-stay"])
def test_completed_rest_settles_the_actual_final_interval_of_its_stay_promise(
    tmp_path: Path,
    duration_ms: int,
) -> None:
    clock = ManualClock()
    rest_enabled = False
    requested: set[str] = set()

    def decide(state: dict[str, Any], options: list[str]) -> str:
        if not state["npc_id"].endswith(":lin"):
            return "wait"
        for prefix in ("promise_attendance:", "continue_rest:"):
            chosen = next((code for code in options if code.startswith(prefix)), None)
            if chosen:
                return chosen
        if rest_enabled and state["npc_id"] not in requested:
            chosen = next((code for code in options if code.startswith("rest:")), None)
            if chosen:
                requested.add(state["npc_id"])
                return chosen
        return next((code for code in options if code.startswith("continue_commitment:")), "wait")

    models = SocialModels(decide, lambda identity: [invitation_step(identity)])
    with TestClient(
        create_app(
            db_path=tmp_path / "rest-promise.sqlite3",
            session_token=TOKEN,
            providers=models.providers(),
            template_path=rest_promise_scene(tmp_path, duration_ms),
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event_id = enter_social(client)
        post_opportunity(client, event_id)
        clock.advance(4)
        promised = snapshot_until(
            client,
            event_id,
            lambda row: len(row["social"]["commitments"]) == 1 and not row["m"]["pending"],
        )
        original = promised["social"]["commitments"][0]
        start = original["starts_at_ms"]
        promise_fact = next(
            fact for fact in promised["facts"] if fact["kind"] == "commitment_promised"
        )
        clock.advance((start - clock.now * 1000) / 1000)
        snapshot_until(
            client,
            event_id,
            lambda row: row["simulation_time_ms"] == start and not row["m"]["pending"],
        )
        rest_enabled = True
        clock.advance(2)
        resting = snapshot_until(
            client,
            event_id,
            lambda row: len(row["life"]["rest_actions"]) == 1 and not row["m"]["pending"],
        )
        rest_started = resting["life"]["rest_actions"][0]["started_at_ms"]
        clock.advance(2)
        snapshot_until(
            client,
            event_id,
            lambda row: row["simulation_time_ms"] == start + 4000 and not row["m"]["pending"],
        )
        clock.advance(2)
        terminal = snapshot_until(
            client,
            event_id,
            lambda row: (
                row["life"]["rest_actions"][0]["status"] == "completed" and not row["m"]["pending"]
            ),
        )
        commitment = terminal["social"]["commitments"][0]
        expected_status = "fulfilled" if duration_ms == 3000 else "interrupted"
        assert commitment["status"] == expected_status
        assert commitment["progress_ms"] == duration_ms
        assert commitment["ended_at_ms"] == rest_started + duration_ms
        assert commitment["declared_starts_at_ms"] == original["declared_starts_at_ms"]
        rest = terminal["life"]["rest_actions"][0]
        assert (
            rest["elapsed_ms"] == duration_ms and rest["ended_at_ms"] == rest_started + duration_ms
        )
        lin = next(npc for npc in terminal["npcs"] if npc["id"].endswith(":lin"))
        assert lin["needs"]["fatigue"] == 80.0 - duration_ms / 2000
        result = next(
            fact for fact in terminal["facts"] if fact["kind"] == f"commitment_{expected_status}"
        )
        assert result["simulation_time_ms"] == rest_started + duration_ms
        assert (
            next(fact for fact in terminal["facts"] if fact["id"] == promise_fact["id"])
            == promise_fact
        )
        clock.advance(2)
        stable = snapshot_until(
            client,
            event_id,
            lambda row: row["simulation_time_ms"] == start + 8000 and not row["m"]["pending"],
        )
        assert stable["social"]["commitments"][0] == commitment
        assert len([fact for fact in stable["facts"] if fact["kind"] == result["kind"]]) == 1


@pytest.mark.parametrize("withdraw_own", [False, True], ids=["read-later", "withdraw-then-read"])
def test_a_remote_promisor_learns_cancellation_only_when_reading_its_actual_notice(
    tmp_path: Path,
    withdraw_own: bool,
) -> None:
    clock = ManualClock()
    path = social_scene(tmp_path)
    catalog: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    catalog["events"][0]["props"].extend(
        [
            {
                "id": "hop1",
                "kind": "bench",
                "name": "远处中点",
                "x": 650.0,
                "y": 250.0,
                "capacity": 1,
            },
            {
                "id": "hop2",
                "kind": "bench",
                "name": "远处终点",
                "x": 850.0,
                "y": 250.0,
                "capacity": 1,
            },
        ]
    )
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    returning = False
    withdrawing = False
    requested: set[str] = set()
    captured: list[tuple[dict[str, Any], tuple[str, ...]]] = []

    def decide(state: dict[str, Any], options: list[str]) -> str:
        if not state["npc_id"].endswith(":lin"):
            return "wait"
        captured.append((state, tuple(options)))
        promise = next((code for code in options if code.startswith("promise_attendance:")), None)
        if promise:
            return promise
        if withdrawing and "withdraw" not in requested:
            withdrawal = next(
                (code for code in options if code.startswith("withdraw_commitment:")),
                None,
            )
            if withdrawal:
                requested.add("withdraw")
                return withdrawal
        if returning:
            target = f"move:{state['event_id']}:hop1"
            if "return" not in requested and target in options:
                requested.add("return")
                return target
        elif any(row.get("kind") == "own_commitment" for row in state["observations"]):
            for target in ("hop1", "hop2"):
                code = f"move:{state['event_id']}:{target}"
                if target not in requested and code in options:
                    requested.add(target)
                    return code
        return "wait"

    models = SocialModels(decide, lambda identity: [invitation_step(identity)])
    with TestClient(
        create_app(
            db_path=tmp_path / "remote-cancellation.sqlite3",
            session_token=TOKEN,
            providers=models.providers(),
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event_id = enter_social(client)
        post_opportunity(client, event_id)
        clock.advance(4)
        promised = snapshot_until(
            client,
            event_id,
            lambda row: len(row["social"]["commitments"]) == 1 and not row["m"]["pending"],
        )
        promise_fact = next(
            fact for fact in promised["facts"] if fact["kind"] == "commitment_promised"
        )
        clock.advance(2)
        snapshot_until(
            client,
            event_id,
            lambda row: (
                any(
                    npc["intent"] and str(npc["intent"]["target_id"]).endswith(":hop1")
                    for npc in row["npcs"]
                    if npc["id"].endswith(":lin")
                )
                and not row["m"]["pending"]
            ),
        )
        clock.advance(3)
        snapshot_until(
            client,
            event_id,
            lambda row: (
                any(
                    npc["intent"] and str(npc["intent"]["target_id"]).endswith(":hop2")
                    for npc in row["npcs"]
                    if npc["id"].endswith(":lin")
                )
                and not row["m"]["pending"]
            ),
        )
        clock.advance(3)
        snapshot_until(
            client,
            event_id,
            lambda row: (
                any(npc["x"] == 850 for npc in row["npcs"] if npc["id"].endswith(":lin"))
                and not row["m"]["pending"]
            ),
        )
        cancelled = client.post(
            f"/v1/events/{event_id}/interventions/opportunity/cancel",
            headers=AUTH,
            json={"request_id": "cancel-far"},
        )
        assert cancelled.status_code == 200, cancelled.text
        clock.advance(3)
        terminal = snapshot_until(
            client,
            event_id,
            lambda row: (
                row["social"]["invitations"][0]["status"] == "cancelled" and not row["m"]["pending"]
            ),
        )
        lin_id = f"{event_id}:lin"
        lin = next(npc for npc in terminal["npcs"] if npc["id"] == lin_id)
        withdrawal = next(
            fact for fact in terminal["facts"] if fact["kind"] == "social_opportunity_cancelled"
        )
        interruption = next(
            fact for fact in terminal["facts"] if fact["kind"] == "commitment_interrupted"
        )
        assert withdrawal["witnesses"] and lin_id not in withdrawal["witnesses"]
        assert lin_id not in interruption["witnesses"]
        assert set(interruption["witnesses"]) <= set(withdrawal["witnesses"])
        assert withdrawal["id"] not in lin["known_fact_ids"]
        assert interruption["id"] not in lin["known_fact_ids"]
        assert not any(memory["source"] == interruption["id"] for memory in lin["memories"])
        assert terminal["social"]["commitments"][0]["status"] == "interrupted"
        assert (
            next(fact for fact in terminal["facts"] if fact["id"] == promise_fact["id"])
            == promise_fact
        )
        clock.advance(2)
        snapshot_until(
            client,
            event_id,
            lambda row: (
                row["simulation_time_ms"] == 17000
                and any(state["simulation_time_ms"] >= 17000 for state, _ in captured)
                and not row["m"]["pending"]
            ),
        )
        far_state, far_options = next(
            (state, options) for state, options in captured if state["simulation_time_ms"] >= 17000
        )
        serialized = json.dumps(far_state, ensure_ascii=False)
        assert withdrawal["id"] not in serialized and interruption["id"] not in serialized
        own = next(row for row in far_state["observations"] if row.get("kind") == "own_commitment")
        assert own["status"] == "promised" and own["reason"] == "" and own["ended_at_ms"] is None
        assert any(code.startswith("withdraw_commitment:") for code in far_options)
        assert (
            next(row for row in far_state["observations"] if row.get("kind") == "known_invitation")[
                "status"
            ]
            == "active"
        )

        objective_commitments = terminal["social"]["commitments"]
        if withdraw_own:
            withdrawing = True
            clock.advance(2)
            declared = snapshot_until(
                client,
                event_id,
                lambda row: (
                    any(fact["kind"] == "commitment_withdrawn" for fact in row["facts"])
                    and not row["m"]["pending"]
                ),
            )
            objective_commitments = declared["social"]["commitments"]
            before, after = terminal["social"]["commitments"][0], objective_commitments[0]
            for field in ("status", "ended_at_ms", "reason", "progress_ms"):
                assert after[field] == before[field]
            statement = next(
                fact for fact in declared["facts"] if fact["kind"] == "commitment_withdrawn"
            )
            assert lin_id in statement["witnesses"] and statement["source"] == lin_id
            assert withdrawal["id"] not in statement["evidence_ids"]
            assert interruption["id"] not in statement["evidence_ids"]
            after_lin = next(npc for npc in declared["npcs"] if npc["id"] == lin_id)
            assert withdrawal["id"] not in after_lin["known_fact_ids"]
            assert interruption["id"] not in after_lin["known_fact_ids"]

        returning = True
        clock.advance(2)
        snapshot_until(
            client,
            event_id,
            lambda row: (
                any(
                    npc["intent"] and str(npc["intent"]["target_id"]).endswith(":hop1")
                    for npc in row["npcs"]
                    if npc["id"] == lin_id
                )
                and not row["m"]["pending"]
            ),
        )
        clock.advance(3)
        read = snapshot_until(
            client,
            event_id,
            lambda row: (
                any(
                    fact["kind"] == "social_read"
                    and fact["source"] == withdrawal["id"]
                    and fact["witnesses"] == [lin_id]
                    for fact in row["facts"]
                )
                and not row["m"]["pending"]
            ),
        )
        reading = next(
            fact
            for fact in read["facts"]
            if fact["kind"] == "social_read"
            and fact["source"] == withdrawal["id"]
            and fact["witnesses"] == [lin_id]
        )
        assert reading["simulation_time_ms"] == read["simulation_time_ms"]
        assert reading["simulation_time_ms"] > withdrawal["simulation_time_ms"]
        assert next(fact for fact in read["facts"] if fact["id"] == withdrawal["id"]) == withdrawal
        assert (
            next(fact for fact in read["facts"] if fact["id"] == interruption["id"]) == interruption
        )
        assert read["social"]["commitments"] == objective_commitments
        clock.advance(2)
        snapshot_until(
            client,
            event_id,
            lambda row: (
                any(
                    state["simulation_time_ms"] >= reading["simulation_time_ms"]
                    and any(
                        observation.get("kind") == "known_invitation"
                        and observation["status"] == "cancelled"
                        for observation in state["observations"]
                    )
                    for state, _ in captured
                )
                and not row["m"]["pending"]
            ),
        )
