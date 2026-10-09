import json
from collections.abc import Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from threading import Lock
from time import monotonic, sleep
from typing import Any

import pytest
from choice.ai import AIProviders, ModelResult, ModelUsage, UnconfiguredLLMProvider
from choice.app import create_app
from fastapi.testclient import TestClient

TOKEN = "npc-test-session-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class Clock:
    def __init__(self) -> None:
        self.now = 0.0
        self.lock = Lock()

    def __call__(self) -> float:
        with self.lock:
            return self.now

    def advance(self, seconds: float) -> None:
        with self.lock:
            self.now += seconds


class SeatDecisions:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        self.requests.append(deepcopy(dict(state)))
        choice = next((option for option in options if option.startswith("use:")), "wait")
        return ModelResult(choice, "fixture", "seat-decisions", ModelUsage(requests=1))

    async def aclose(self) -> None:
        pass


def tiny_template(path: Path, *, second_event: bool = False) -> Path:
    event: dict[str, Any] = {
        "template_id": "last-seat",
        "title": "等候室的最后一个座位",
        "description": "两位邻居在等候室休息。",
        "region": "社区等候室",
        "width": 900.0,
        "height": 600.0,
        "initial_m": 50.0,
        "win_threshold": 80.0,
        "loss_threshold": 20.0,
        "npcs": [
            {
                "id": identity,
                "name": name,
                "role": "等候的邻居",
                "x": x,
                "y": 100.0,
                "activity": "等候",
                "color": "#517DA6",
                "observable": {"mood": "平静", "detail": "站在长椅附近。"},
                "memories": [
                    {
                        "id": identity + "-private",
                        "kind": "experience",
                        "text": secret,
                        "source": identity,
                        "simulation_time_ms": 0,
                    }
                ],
                "goals": ["找个位置休息"],
            }
            for identity, name, x, secret in [
                ("a", "甲", 100.0, "甲只告诉自己：昨夜没有睡好。"),
                ("b", "乙", 120.0, "乙只告诉自己：在等家人的消息。"),
            ]
        ],
        "props": [
            {
                "id": "bench",
                "kind": "bench",
                "name": "唯一的座位",
                "x": 110.0,
                "y": 100.0,
                "capacity": 1,
            }
        ],
    }
    events = [event]
    if second_event:
        other = deepcopy(event)
        other["template_id"] = "another-seat"
        events.append(other)
    path.write_text(json.dumps({"events": events}, ensure_ascii=False), encoding="utf-8")
    return path


def await_snapshot(client: TestClient, event_id: str, predicate: Any) -> dict[str, Any]:
    deadline = monotonic() + 2.0
    latest: dict[str, Any] = {}
    while monotonic() < deadline:
        latest = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        if predicate(latest):
            return latest
        sleep(0.005)
    raise AssertionError(f"Expected observable behavior did not occur: {latest}")


def test_npc_choices_keep_private_knowledge_separate_and_last_seat_has_one_occupant(
    tmp_path: Path,
) -> None:
    clock = Clock()
    decisions = SeatDecisions()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=tiny_template(tmp_path / "catalog.json"),
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(decisions, UnconfiguredLLMProvider(), "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "enter-last-seat"},
        ).json()
        clock.advance(1.0)
        observed = await_snapshot(
            client,
            event["event_id"],
            lambda state: len(state["props"][0].get("occupants", [])) == 1,
        )
        assert len(observed["props"][0]["occupants"]) == 1
        assert len(decisions.requests) >= 2
        for request in decisions.requests:
            assert request["npc_id"] in {npc["id"] for npc in event["npcs"]}
            text = json.dumps(request, ensure_ascii=False)
            if request["name"] == "甲":
                assert "昨夜没有睡好" in text
                assert "在等家人的消息" not in text
            else:
                assert "在等家人的消息" in text
                assert "昨夜没有睡好" not in text
            assert "request_id" not in request


@pytest.mark.parametrize("invalid", ["duplicate-source", "outside-source", "over-reservation"])
def test_template_rejects_invalid_supplies_before_a_session_is_created(
    tmp_path: Path, invalid: str
) -> None:
    path = tiny_template(tmp_path / "invalid-supply.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    source = {"id": "stock", "name": "社区仓库", "x": 80.0, "y": 100.0, "inventory": {"tea": 4}}
    if invalid == "duplicate-source":
        source["id"] = "bench"
    elif invalid == "outside-source":
        source["x"] = 901.0
    else:
        source["reserved"] = {"tea": 5}
    catalog["events"][0]["supply_sources"] = [source]
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="事件模板无效"):
        create_app(db_path=tmp_path / "world.sqlite3", session_token=TOKEN, template_path=path)


class DrinkDecisions(SeatDecisions):
    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        self.requests.append(deepcopy(dict(state)))
        option = next((option for option in options if option.startswith("drink:")), "wait")
        return ModelResult(option, "fixture", "drink", ModelUsage(requests=1))


def test_two_npcs_cannot_both_consume_the_last_real_cup(tmp_path: Path) -> None:
    path = tiny_template(tmp_path / "last-cup.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    catalog["events"][0]["props"][0]["inventory"] = {"tea": 1}
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    clock = Clock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(DrinkDecisions(), UnconfiguredLLMProvider(), "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "enter-last-cup"},
        ).json()
        consumed = await_snapshot(
            client, event["event_id"], lambda state: state["props"][0]["inventory"]["tea"] == 0
        )
        facts = [fact for fact in consumed["facts"] if fact["kind"] == "consumption"]
        assert len(facts) == 1 and len(facts[0]["npc_ids"]) == 1
        assert sum("一杯茶" in npc["activity"] for npc in consumed["npcs"]) == 1


class LeaveSeatDecisions(SeatDecisions):
    def __init__(self) -> None:
        super().__init__()
        self.first_use = False

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        option = "wait"
        if state["name"] == "甲":
            if not self.first_use:
                option = next((item for item in options if item.startswith("use:")), "wait")
                self.first_use = option != "wait"
            else:
                option = next((item for item in options if item.endswith(":walkway")), "wait")
        elif state["simulation_time_ms"] >= 2000:
            option = next((item for item in options if item.startswith("use:")), "wait")
        return ModelResult(option, "fixture", "leave-seat")


def test_departing_npc_releases_the_seat_for_another_autonomous_choice(tmp_path: Path) -> None:
    path = tiny_template(tmp_path / "leave-seat.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    catalog["events"][0]["props"].append(
        {"id": "walkway", "kind": "garden", "name": "散步处", "x": 210.0, "y": 100.0, "capacity": 3}
    )
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    clock = Clock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(LeaveSeatDecisions(), UnconfiguredLLMProvider(), "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "enter-leaving"},
        ).json()
        first = await_snapshot(
            client,
            event["event_id"],
            lambda state: state["props"][0]["occupants"] == [event["npcs"][0]["id"]],
        )
        clock.advance(2)
        second = await_snapshot(
            client,
            event["event_id"],
            lambda state: state["props"][0]["occupants"] == [event["npcs"][1]["id"]],
        )
        assert first["props"][0]["occupants"] != second["props"][0]["occupants"]
        assert second["npcs"][0]["intent"]["kind"] == "move"
        clock.advance(0.5)
        moving = await_snapshot(
            client, event["event_id"], lambda state: state["npcs"][0]["x"] > 100.0
        )
        assert moving["props"][0]["occupants"] == [event["npcs"][1]["id"]]
