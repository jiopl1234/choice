import json
from copy import deepcopy
from pathlib import Path
from threading import Lock
from time import monotonic, sleep
from typing import Any

import pytest
from choice.ai import AIConfig
from choice.app import create_app
from fastapi.testclient import TestClient

TOKEN = "runtime-test-local-credential"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class ManualClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.lock = Lock()

    def __call__(self) -> float:
        with self.lock:
            return self.now

    def advance(self, seconds: float) -> None:
        with self.lock:
            self.now += seconds


@pytest.fixture
def two_candidates(tmp_path: Path) -> Path:
    definition_path = Path(__file__).parents[2] / "backend/choice/data/ordinary_day.json"
    definition = json.loads(definition_path.read_text(encoding="utf-8"))
    other = deepcopy(definition["events"][0])
    other["template_id"] = "ordinary-evening"
    other["title"] = "庭院里的普通傍晚"
    other["description"] = "傍晚的庭院里，另一组邻居正在休息。"
    definition["events"].append(other)
    path = tmp_path / "two-candidates.json"
    path.write_text(json.dumps(definition, ensure_ascii=False), encoding="utf-8")
    return path


def wait_for_time(client: TestClient, event_id: str, expected_ms: int) -> dict[str, Any]:
    deadline = monotonic() + 2.0
    while monotonic() < deadline:
        snapshot = client.get(f"/v1/events/{event_id}/snapshot", headers=AUTH).json()
        if snapshot["simulation_time_ms"] == expected_ms:
            return snapshot
        sleep(0.005)
    raise AssertionError(f"Simulation did not reach the expected {expected_ms} ms")


def test_player_can_enter_and_reopen_the_same_persistent_ordinary_event(tmp_path: Path) -> None:
    database = tmp_path / "world.sqlite3"
    with TestClient(create_app(db_path=database, session_token=TOKEN)) as client:
        catalog = client.get("/v1/catalog", headers=AUTH).json()["events"]
        assert catalog[0]["title"] == "庭院里的普通下午"
        entered = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": catalog[0]["template_id"], "request_id": "enter-afternoon"},
        )
        assert entered.status_code == 201
        snapshot = entered.json()
        assert snapshot["title"] == "庭院里的普通下午"
        assert snapshot["outcome"] == "challenge"
        assert snapshot["simulation_time_ms"] == 0
        assert snapshot["m"] == {
            "value": 50.0,
            "win_threshold": 80.0,
            "loss_threshold": 20.0,
            "pending": True,
            "reason": "初始条件；尚未取得 AI 语义评估。",
        }
        assert len(snapshot["npcs"]) == 3
        assert len({npc["id"] for npc in snapshot["npcs"]}) == 3
        assert {npc["name"] for npc in snapshot["npcs"]} == {"林阿姨", "陈立", "周悦"}
        assert snapshot["props"]
        event_id = snapshot["event_id"]

    with TestClient(create_app(db_path=database, session_token=TOKEN)) as reopened:
        events = reopened.get("/v1/events", headers=AUTH).json()["events"]
        assert [event["event_id"] for event in events] == [event_id]
        restored = reopened.get(f"/v1/events/{event_id}/snapshot", headers=AUTH).json()
        assert restored["npcs"] == snapshot["npcs"]
        assert restored["m"] == snapshot["m"]
        assert restored["simulation_time_ms"] == snapshot["simulation_time_ms"]


def test_repeated_creation_uses_one_event_and_conflicting_content_is_rejected(
    tmp_path: Path,
) -> None:
    database = tmp_path / "world.sqlite3"
    command = {"template_id": "ordinary-afternoon", "request_id": "create-once"}
    with TestClient(create_app(db_path=database, session_token=TOKEN)) as client:
        first = client.post("/v1/events", headers=AUTH, json=command).json()
        replay = client.post("/v1/events", headers=AUTH, json=command).json()
        assert replay["event_id"] == first["event_id"]
        conflict = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "another-template", "request_id": "create-once"},
        )
        assert conflict.status_code == 409
        assert "请求" in conflict.json()["detail"]
        assert len(client.get("/v1/events", headers=AUTH).json()["events"]) == 1

    with TestClient(create_app(db_path=database, session_token=TOKEN)) as reopened:
        replay = reopened.post("/v1/events", headers=AUTH, json=command).json()
        assert replay["event_id"] == first["event_id"]
        assert replay["paused"] is True
        assert len(reopened.get("/v1/events", headers=AUTH).json()["events"]) == 1


def test_player_pause_freezes_all_events_and_resume_discards_paused_time(tmp_path: Path) -> None:
    clock = ManualClock()
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        clock=clock,
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=300.0,
    )
    with TestClient(app) as client:
        event_id = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "create-for-pause"},
        ).json()["event_id"]
        clock.advance(2.0)
        running = wait_for_time(client, event_id, 2000)
        paused = client.post(
            "/v1/session/pause", headers=AUTH, json={"paused": True, "request_id": "pause-world"}
        )
        assert paused.json() == {"paused": True}
        before = client.get(f"/v1/events/{event_id}/snapshot", headers=AUTH).json()
        assert before["epoch"] > running["epoch"]
        clock.advance(120.0)
        sleep(0.03)
        after = client.get(f"/v1/events/{event_id}/snapshot", headers=AUTH).json()
        assert after == before
        resumed = client.post(
            "/v1/session/pause", headers=AUTH, json={"paused": False, "request_id": "resume-world"}
        )
        assert resumed.json() == {"paused": False}
        clock.advance(3.0)
        current = wait_for_time(client, event_id, 5000)
        assert current["epoch"] > before["epoch"]


def test_shutdown_and_reopen_preserve_time_until_player_explicitly_resumes(tmp_path: Path) -> None:
    clock = ManualClock()
    database = tmp_path / "world.sqlite3"
    settings = {
        "db_path": database,
        "session_token": TOKEN,
        "clock": clock,
        "tick_interval_seconds": 0.005,
    }
    with TestClient(create_app(**settings)) as client:
        event_id = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "create-before-close"},
        ).json()["event_id"]
        clock.advance(2.0)
        before = wait_for_time(client, event_id, 2000)
        assert client.post("/v1/session/shutdown", headers=AUTH).json() == {"saved": True}
        clock.advance(1000.0)
        stopped = client.get(f"/v1/events/{event_id}/snapshot", headers=AUTH).json()
        assert stopped["simulation_time_ms"] == 2000
        assert stopped["paused"] is True

    clock.advance(3600.0)
    with TestClient(create_app(**settings)) as reopened:
        focused = reopened.post(
            "/v1/focus",
            headers=AUTH,
            json={"event_id": event_id, "request_id": "focus-after-close"},
        )
        assert focused.status_code == 200
        after = focused.json()
        assert after["npcs"] == before["npcs"]
        assert after["simulation_time_ms"] == 2000
        assert after["paused"] is True
        assert after["epoch"] > before["epoch"]
        clock.advance(100.0)
        sleep(0.02)
        assert reopened.get(f"/v1/events/{event_id}/snapshot", headers=AUTH).json() == after
        reopened.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": False, "request_id": "resume-reopened"},
        )
        clock.advance(1.0)
        assert wait_for_time(reopened, event_id, 3000)["paused"] is False


def test_lost_client_lease_pauses_in_bounded_time_and_heartbeat_does_not_resume(
    tmp_path: Path,
) -> None:
    clock = ManualClock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=5.0,
        )
    ) as client:
        entered = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "create-for-lease"},
        ).json()
        clock.advance(8.0)
        heartbeat = client.post("/v1/session/heartbeat", headers=AUTH)
        assert heartbeat.json() == {"alive": True}
        expired = wait_for_time(client, entered["event_id"], 5000)
        assert expired["paused"] is True
        assert expired["epoch"] > entered["epoch"]
        clock.advance(300.0)
        sleep(0.02)
        assert (
            client.get(f"/v1/events/{entered['event_id']}/snapshot", headers=AUTH).json() == expired
        )


def test_unimplemented_intervention_reports_unavailable_without_changing_world(
    tmp_path: Path,
) -> None:
    clock = ManualClock()
    with TestClient(
        create_app(db_path=tmp_path / "world.sqlite3", session_token=TOKEN, clock=clock)
    ) as client:
        assert client.get("/health").json()["ai_mode"] == "unconfigured"
        before = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "create-admin-target"},
        ).json()
        target = f"/v1/events/{before['event_id']}/interventions"
        command = {"text": "请给庭院送来一壶茶", "request_id": "bring-tea"}
        unavailable = client.post(target, headers=AUTH, json=command)
        assert unavailable.status_code == 200
        assert unavailable.json()["request_id"] == "bring-tea"
        assert unavailable.json()["status"] == "unavailable"
        assert "尚未" in unavailable.json()["message"]
        assert client.post(target, headers=AUTH, json=command).json() == unavailable.json()
        assert (
            client.post(
                target, headers=AUTH, json={"text": "直接提高 M", "request_id": "bring-tea"}
            ).status_code
            == 409
        )
        assert (
            client.get(f"/v1/events/{before['event_id']}/snapshot", headers=AUTH).json() == before
        )


def test_fixture_model_mode_is_explicit_and_does_not_fake_autonomous_life(tmp_path: Path) -> None:
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            ai_config=AIConfig(mode="fixture"),
        )
    ) as client:
        assert client.get("/health").json()["ai_mode"] == "fixture"
        snapshot = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "explicit-fixture"},
        ).json()
        assert snapshot["ai_status"]["mode"] == "fixture"
        assert snapshot["ai_status"]["status"] == "waiting"
        assert snapshot["dialogue"] == []
        assert snapshot["m"]["pending"] is True


def test_invalid_template_memory_reference_is_rejected_before_a_session_starts(
    tmp_path: Path,
) -> None:
    definition = {
        "events": [
            {
                "template_id": "bad-source",
                "title": "普通的候车时间",
                "description": "等待公交车的普通时刻。",
                "region": "公交站",
                "width": 900.0,
                "height": 600.0,
                "initial_m": 50.0,
                "win_threshold": 80.0,
                "loss_threshold": 20.0,
                "npcs": [
                    {
                        "id": "traveler",
                        "name": "旅客",
                        "role": "等车的人",
                        "x": 100.0,
                        "y": 100.0,
                        "activity": "等候",
                        "color": "#517DA6",
                        "observable": {"mood": "平静", "detail": "站在站牌旁。"},
                        "memories": [
                            {
                                "id": "bad-memory",
                                "kind": "hearsay",
                                "text": "另一个事件中的人告诉了我一件事。",
                                "source": "other-event:someone",
                                "simulation_time_ms": 0,
                            }
                        ],
                    }
                ],
                "props": [
                    {
                        "id": "stop",
                        "kind": "station",
                        "name": "站牌",
                        "x": 100.0,
                        "y": 120.0,
                        "capacity": 5,
                    }
                ],
            }
        ]
    }
    path = tmp_path / "invalid-template.json"
    path.write_text(json.dumps(definition, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="来源"):
        create_app(db_path=tmp_path / "world.sqlite3", session_token=TOKEN, template_path=path)


def test_state_stream_sends_versioned_observations_and_current_pause_state(tmp_path: Path) -> None:
    clock = ManualClock()
    with TestClient(
        create_app(db_path=tmp_path / "world.sqlite3", session_token=TOKEN, clock=clock)
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "create-stream-target"},
        ).json()
        with client.websocket_connect("/v1/stream", headers=AUTH) as stream:
            first = stream.receive_json()
            assert first["type"] == "snapshot"
            assert first["event_id"] == event["event_id"]
            assert first["epoch"] == event["epoch"]
            assert first["snapshot"] == event
            assert "memories" not in first["snapshot"]["npcs"][0]
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": True, "request_id": "pause-stream-target"},
            )
            paused = stream.receive_json()
            assert paused["event_id"] == event["event_id"]
            assert paused["sequence"] > first["sequence"]
            assert paused["epoch"] > first["epoch"]
            assert paused["snapshot"]["paused"] is True


def test_invalid_credentials_are_rejected_without_exposing_or_changing_state(
    tmp_path: Path,
) -> None:
    with TestClient(create_app(db_path=tmp_path / "world.sqlite3", session_token=TOKEN)) as client:
        assert client.get("/health").status_code == 200
        assert client.get("/v1/catalog").status_code == 401
        assert (
            client.get("/v1/catalog", headers={"Authorization": "Bearer wrong"}).status_code == 401
        )
        malformed = client.get("/v1/catalog", headers=[(b"Authorization", b"Bearer \xff")])
        assert malformed.status_code == 401
        assert client.get("/v1/events", headers=AUTH).json() == {"events": []}


def test_information_views_and_distinct_events_keep_private_memories_isolated(
    tmp_path: Path,
    two_candidates: Path,
) -> None:
    clock = ManualClock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            clock=clock,
            template_path=two_candidates,
        )
    ) as client:
        first = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "first-independent-event"},
        ).json()
        second = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-evening", "request_id": "second-independent-event"},
        ).json()
        target = f"/v1/events/{first['event_id']}/snapshot"
        limited = client.get(target, headers=AUTH).json()
        full = client.get(target + "?view=full", headers=AUTH).json()
        private = {"memories", "goals", "relations", "suspicion"}
        first_ids = {npc["id"] for npc in full["npcs"]}
        second_ids = {npc["id"] for npc in second["npcs"]}
        assert not first_ids & second_ids
        for observed, exposed in zip(limited["npcs"], full["npcs"], strict=True):
            assert not private & set(observed)
            assert private <= set(exposed)
            assert exposed["memories"]
            assert set(exposed["relations"]) <= first_ids
            for memory in exposed["memories"]:
                assert memory["id"].startswith(first["event_id"] + ":")
                assert memory["source"].startswith(first["event_id"] + ":")
        assert client.get(target + "?view=omniscient", headers=AUTH).status_code == 422
        assert client.get(target, headers=AUTH).json() == limited


def test_player_commands_validate_strictly_and_cannot_override_authoritative_state(
    tmp_path: Path,
) -> None:
    clock = ManualClock()
    with TestClient(
        create_app(db_path=tmp_path / "world.sqlite3", session_token=TOKEN, clock=clock)
    ) as client:
        invalid = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "ordinary-afternoon",
                "request_id": "illegal-m",
                "m": {"value": 100},
            },
        )
        assert invalid.status_code == 422
        assert client.get("/v1/events", headers=AUTH).json() == {"events": []}
        before = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "valid-authority"},
        ).json()
        assert (
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": "false", "request_id": "invalid-pause-type"},
            ).status_code
            == 422
        )
        assert (
            client.post(
                f"/v1/events/{before['event_id']}/interventions",
                headers=AUTH,
                json={"text": "   ", "request_id": "empty-intervention"},
            ).status_code
            == 422
        )
        assert (
            client.get(f"/v1/events/{before['event_id']}/snapshot", headers=AUTH).json() == before
        )


def test_replayed_control_requests_return_current_state_without_reversing_lifecycle(
    tmp_path: Path,
    two_candidates: Path,
) -> None:
    clock = ManualClock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            clock=clock,
            template_path=two_candidates,
        )
    ) as client:
        first = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "old-focus-event"},
        ).json()
        focus = {"event_id": first["event_id"], "request_id": "old-focus-command"}
        client.post("/v1/focus", headers=AUTH, json=focus)
        second = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-evening", "request_id": "current-focus-event"},
        ).json()
        replay = client.post("/v1/focus", headers=AUTH, json=focus).json()
        assert replay["focus_event_id"] == second["event_id"]
        assert replay["simulation_mode"] == "background"
        pause = {"paused": True, "request_id": "old-pause-command"}
        client.post("/v1/session/pause", headers=AUTH, json=pause)
        client.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": False, "request_id": "current-resume-command"},
        )
        target = f"/v1/events/{second['event_id']}/snapshot"
        before = client.get(target, headers=AUTH).json()
        assert client.post("/v1/session/pause", headers=AUTH, json=pause).json() == {
            "paused": False
        }
        assert client.get(target, headers=AUTH).json() == before
        assert (
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": False, "request_id": "old-pause-command"},
            ).status_code
            == 409
        )


def test_entering_the_same_candidate_with_a_new_request_never_clones_its_event(
    tmp_path: Path,
) -> None:
    database = tmp_path / "world.sqlite3"
    clock = ManualClock()
    with TestClient(create_app(db_path=database, session_token=TOKEN, clock=clock)) as client:
        first = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "enter-candidate-first"},
        ).json()
        reentered = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "enter-candidate-again"},
        ).json()
        assert reentered["event_id"] == first["event_id"]
        assert reentered["npcs"] == first["npcs"]
        assert len(client.get("/v1/events", headers=AUTH).json()["events"]) == 1
    with TestClient(create_app(db_path=database, session_token=TOKEN, clock=clock)) as reopened:
        reentered = reopened.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "enter-after-client-restart"},
        ).json()
        assert reentered["event_id"] == first["event_id"]
        assert reentered["npcs"] == first["npcs"]
        assert reentered["paused"] is True


def test_a_second_authority_cannot_open_a_live_save_and_the_original_keeps_working(
    tmp_path: Path,
) -> None:
    database = tmp_path / "world.sqlite3"
    clock = ManualClock()
    with TestClient(create_app(db_path=database, session_token=TOKEN, clock=clock)) as original:
        before = original.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "one-authority"},
        ).json()
        with pytest.raises(ValueError, match="权威会话"):
            with TestClient(create_app(db_path=database, session_token=TOKEN, clock=clock)):
                pass
        assert (
            original.get(f"/v1/events/{before['event_id']}/snapshot", headers=AUTH).json() == before
        )


def test_template_preflight_rejects_ids_that_cannot_fit_real_event_identity(tmp_path: Path) -> None:
    source = Path(__file__).resolve().parents[2] / "backend/choice/data/ordinary_day.json"
    catalog = json.loads(source.read_text(encoding="utf-8"))
    catalog["events"][0]["props"][0]["id"] = "p" * 96
    configured = tmp_path / "long-id-template.json"
    configured.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="模板无效"):
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=configured,
        )
