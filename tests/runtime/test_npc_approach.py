"""NPCs can voluntarily reach visible people without sharing private knowledge."""

import asyncio
import json
from collections.abc import Mapping, Sequence
from concurrent.futures import Future
from copy import deepcopy
from pathlib import Path
from threading import Event
from time import sleep
from typing import Any

from choice.ai import AIProviders, FailureCode, ModelFailure, ModelResult
from choice.app import create_app
from fastapi.testclient import TestClient
from test_npc_actions import AUTH, TOKEN, Clock, await_snapshot, tiny_template
from test_traffic import passage_template


def encounter_template(path: Path) -> Path:
    tiny_template(path)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    event = catalog["events"][0]
    event["npcs"][1]["x"] = 250.0
    event["npcs"][0]["goals"] = ["问问乙是否愿意聊家常菜，尊重对方的选择"]
    distant = deepcopy(event["npcs"][1])
    distant.update(id="c", name="远处的人", x=800.0)
    distant["goals"] = ["尚未公开的私人安排"]
    distant["memories"] = [
        {**distant["memories"][0], "id": "c-private", "source": "c", "text": "远处的秘密"}
    ]
    event["npcs"].append(distant)
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    return path


class EncounterModels:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.approached = False
        self.allow_talk = False

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        self.requests.append(deepcopy(dict(state)))
        selected = "wait"
        if state["name"] == "甲":
            if not self.approached:
                selected = next((item for item in options if item.startswith("approach:")), "wait")
                self.approached = selected != "wait"
            elif self.allow_talk:
                selected = next((item for item in options if item.startswith("talk:")), "wait")
        return ModelResult(selected, "fixture", "voluntary-encounter")

    async def complete(
        self,
        role: str,
        state: Mapping[str, Any] | str,
        instructions: str,
        schema: Mapping[str, Any],
    ) -> ModelResult[dict[str, Any]]:
        if role == "npc_dialogue":
            return ModelResult({"text": "下午好，愿意聊聊家常菜吗？"}, "fixture", "ordinary-speech")
        return ModelResult(
            None,
            "fixture",
            "unused-language",
            failure=ModelFailure(FailureCode.UNCONFIGURED, "本回归不提供反思或评分。"),
        )

    async def aclose(self) -> None:
        pass


def test_visible_person_can_be_reached_before_ai_separately_chooses_to_talk(tmp_path: Path) -> None:
    clock, models = Clock(), EncounterModels()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=encounter_template(tmp_path / "catalog.json"),
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(models, models, "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "voluntary-approach"},
        ).json()
        assert event["npcs"][0]["x"] == 100.0 and event["npcs"][1]["x"] == 250.0
        moving = await_snapshot(
            client,
            event["event_id"],
            lambda state: (
                state["npcs"][0]["intent"] is not None
                and state["npcs"][0]["intent"]["kind"] == "move"
            ),
        )
        assert moving["dialogue_turns"] == []
        clock.advance(0.5)
        halfway = await_snapshot(
            client, event["event_id"], lambda state: 100.0 < state["npcs"][0]["x"] < 250.0
        )
        assert halfway["dialogue_turns"] == []
        clock.advance(1.5)
        arrived = await_snapshot(
            client,
            event["event_id"],
            lambda state: state["npcs"][0]["x"] == 250.0,
        )
        assert arrived["dialogue_turns"] == []
        for _ in range(20):
            if any(
                request["name"] == "甲"
                and any(action["id"].startswith("talk:") for action in request["actions"])
                for request in models.requests
            ):
                break
            clock.advance(0.2)
            client.post("/v1/session/heartbeat", headers=AUTH)
            sleep(0.01)
        assert any(
            request["name"] == "甲"
            and any(action["id"].startswith("talk:") for action in request["actions"])
            for request in models.requests
        )
        assert not models.allow_talk
        models.allow_talk = True
        clock.advance(2)
        spoken = await_snapshot(client, event["event_id"], lambda state: state["dialogue_turns"])
        assert spoken["dialogue_turns"][0]["text"] == "下午好，愿意聊聊家常菜吗？"
        first = next(request for request in models.requests if request["name"] == "甲")
        visible = [item for item in first["observations"] if item["kind"] == "person"]
        assert [item["name"] for item in visible] == ["乙"]
        assert not any(action["id"].startswith("talk:") for action in first["actions"])
        assert any(action["id"].startswith("approach:") for action in first["actions"])
        serialized = json.dumps(first, ensure_ascii=False)
        assert "在等家人的消息" not in serialized
        assert "远处的人" not in serialized and "远处的秘密" not in serialized
        assert "尚未公开的私人安排" not in serialized


class PassageApproaches(EncounterModels):
    def __init__(self) -> None:
        super().__init__()
        self.chosen: set[str] = set()

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        selected = "wait"
        if (state["self"].get("intent") or {}).get("kind") == "move":
            self.chosen.add(state["npc_id"])
        if state["npc_id"] not in self.chosen:
            selected = next((item for item in options if item.startswith("approach:")), "wait")
        return ModelResult(selected, "fixture", "shared-passage-approach")


def test_approaching_people_uses_the_existing_shared_passage_capacity(tmp_path: Path) -> None:
    clock, models = Clock(), PassageApproaches()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=passage_template(tmp_path / "catalog.json"),
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(models, models, "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "shared-approach"},
        ).json()
        identity = event["event_id"]
        await_snapshot(client, identity, lambda state: len(state["traffic"]["journeys"]) == 2)
        clock.advance(0.5)
        crossing = await_snapshot(
            client, identity, lambda state: state["simulation_time_ms"] == 500
        )
        assert sum(100.0 < npc["x"] < 300.0 for npc in crossing["npcs"]) == 1
        assert sum(j["status"] == "moving" for j in crossing["traffic"]["journeys"]) == 1
        assert sum(j["status"] == "waiting" for j in crossing["traffic"]["journeys"]) == 1
        assert crossing["dialogue_turns"] == []
        clock.advance(3.5)
        arrived = await_snapshot(
            client, identity, lambda state: state["simulation_time_ms"] == 4000
        )
        assert {npc["name"]: npc["x"] for npc in arrived["npcs"]} == {"甲": 300.0, "乙": 100.0}
        assert all(j["status"] == "arrived" for j in arrived["traffic"]["journeys"])
        assert arrived["dialogue_turns"] == []


def departing_template(path: Path) -> Path:
    encounter_template(path)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    catalog["events"][0]["props"].append(
        {
            "id": "departure",
            "kind": "garden",
            "name": "离开处",
            "x": 500.0,
            "y": 100.0,
            "capacity": 3,
        }
    )
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    return path


class DepartingModels(EncounterModels):
    def __init__(self, *, delay_actor: bool) -> None:
        super().__init__()
        self.delay_actor = delay_actor
        self.actor_waiting = Event()
        self.release_actor: Future[None] = Future()
        self.release_target: Future[None] = Future()

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        self.requests.append(deepcopy(dict(state)))
        selected = "wait"
        if state["name"] == "甲" and not self.approached:
            selected = next((item for item in options if item.startswith("approach:")), "wait")
            self.approached = True
            if self.delay_actor:
                self.actor_waiting.set()
                await asyncio.wrap_future(self.release_actor)
        elif state["name"] == "乙" and state["self"]["x"] < 500.0:
            await asyncio.wrap_future(self.release_target)
            selected = next((item for item in options if item.endswith(":departure")), "wait")
        return ModelResult(selected, "fixture", "moving-visible-target")


def test_target_leaving_view_before_choice_returns_cannot_start_a_remote_approach(
    tmp_path: Path,
) -> None:
    clock, models = Clock(), DepartingModels(delay_actor=True)
    models.release_target.set_result(None)
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=departing_template(tmp_path / "catalog.json"),
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(models, models, "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "stale-visible-target"},
        ).json()
        assert models.actor_waiting.wait(1)
        await_snapshot(
            client,
            event["event_id"],
            lambda state: (
                state["npcs"][1]["intent"] is not None
                and state["npcs"][1]["intent"]["kind"] == "move"
            ),
        )
        clock.advance(2.5)
        departed = await_snapshot(
            client, event["event_id"], lambda state: state["npcs"][1]["x"] == 500.0
        )
        assert departed["npcs"][0]["x"] == 100.0
        models.release_actor.set_result(None)
        refreshed = await_snapshot(
            client,
            event["event_id"],
            lambda state: (
                state["npcs"][0]["intent"] is not None
                and state["npcs"][0]["intent"]["kind"] == "wait"
            ),
        )
        assert refreshed["npcs"][0]["x"] == 100.0 and refreshed["dialogue_turns"] == []
        later = next(
            request
            for request in models.requests
            if request["name"] == "甲" and request["simulation_time_ms"] >= 2500
        )
        assert not any(item["id"].endswith(":b") for item in later["observations"])
        assert not any(item["id"].endswith(":b") for item in later["actions"])


def test_committed_approach_keeps_its_observed_destination_when_target_moves(
    tmp_path: Path,
) -> None:
    clock, models = Clock(), DepartingModels(delay_actor=False)
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=departing_template(tmp_path / "catalog.json"),
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(models, models, "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "fixed-visible-position"},
        ).json()
        committed = await_snapshot(
            client,
            event["event_id"],
            lambda state: (
                state["npcs"][0]["intent"] is not None
                and state["npcs"][0]["intent"]["kind"] == "move"
            ),
        )
        assert committed["npcs"][0]["intent"]["destination_x"] == 250.0
        models.release_target.set_result(None)
        await_snapshot(
            client,
            event["event_id"],
            lambda state: (
                state["npcs"][1]["intent"] is not None
                and state["npcs"][1]["intent"]["kind"] == "move"
            ),
        )
        clock.advance(3)
        arrived = await_snapshot(
            client,
            event["event_id"],
            lambda state: state["npcs"][0]["x"] == 250.0 and state["npcs"][1]["x"] == 500.0,
        )
        assert arrived["dialogue_turns"] == []
        assert any(
            fact["kind"] == "arrival" and "先前看到的位置" in fact["text"]
            for fact in arrived["facts"]
        )


def test_saved_approach_resumes_to_the_exact_observed_position(tmp_path: Path) -> None:
    clock, models = Clock(), EncounterModels()
    path = encounter_template(tmp_path / "catalog.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    catalog["events"][0]["npcs"][0]["x"] = 200.0
    catalog["events"][0]["npcs"][1].update(x=0.1, y=100.2)
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    database = tmp_path / "world.sqlite3"
    with TestClient(
        create_app(
            db_path=database,
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(models, models, "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "persist-visible-position"},
        ).json()
        identity = event["event_id"]
        await_snapshot(
            client,
            identity,
            lambda state: (
                state["npcs"][0]["intent"] is not None
                and state["npcs"][0]["intent"]["kind"] == "move"
            ),
        )
        clock.advance(0.4)
        await_snapshot(client, identity, lambda state: 0.1 < state["npcs"][0]["x"] < 200.0)
    reopened_models = EncounterModels()
    with TestClient(
        create_app(
            db_path=database,
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(reopened_models, reopened_models, "fixture"),
        )
    ) as client:
        saved = client.get(f"/v1/events/{identity}/snapshot?view=full", headers=AUTH).json()
        assert saved["paused"]
        assert saved["npcs"][0]["intent"]["destination_x"] == 0.1
        assert saved["npcs"][0]["intent"]["destination_y"] == 100.2
        client.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": False, "request_id": "continue-saved-approach"},
        ).raise_for_status()
        clock.advance(2)
        arrived = await_snapshot(
            client,
            identity,
            lambda state: state["npcs"][0]["intent"]["status"] != "active",
        )
        assert arrived["npcs"][0]["x"] == 0.1
        assert arrived["npcs"][0]["y"] == 100.2
        assert arrived["dialogue_turns"] == []
