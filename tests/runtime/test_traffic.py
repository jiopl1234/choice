"""Finite passage behavior through player HTTP and external decision responses."""

import json
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

import pytest
from choice.ai import (
    AIProviders,
    ModelResult,
    ModelUsage,
    ScriptedLLMProvider,
    UnconfiguredLLMProvider,
)
from choice.app import create_app
from fastapi.testclient import TestClient

from tests.runtime.test_npc_actions import AUTH, TOKEN, Clock, await_snapshot, tiny_template


def passage_template(path: Path) -> Path:
    tiny_template(path)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    event = catalog["events"][0]
    event["npcs"][1]["x"] = 300.0
    event["props"] = [
        {
            "id": identity,
            "kind": "bench",
            "name": name,
            "x": x,
            "y": 100.0,
            "capacity": 1,
        }
        for identity, name, x in [
            ("left-seat", "左边休息处", 100.0),
            ("right-seat", "右边休息处", 300.0),
        ]
    ]
    event["modules"] = [
        {"name": "movement", "version": "1", "dependencies": []},
        {"name": "facilities", "version": "1", "dependencies": ["movement"]},
        {"name": "conversation", "version": "1", "dependencies": ["movement"]},
        {"name": "traffic", "version": "1", "dependencies": ["movement", "facilities"]},
    ]
    event["traffic"] = {
        "waypoints": [
            {"id": "left", "x": 100.0, "y": 100.0},
            {"id": "right", "x": 300.0, "y": 100.0},
        ],
        "passages": [{"id": "narrow", "a": "left", "b": "right", "capacity": 1}],
        "bindings": {"a": "left", "b": "right", "left-seat": "left", "right-seat": "right"},
    }
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    return path


def passage_with_store(path: Path) -> Path:
    passage_template(path)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    event = catalog["events"][0]
    event["supply_sources"] = [
        {
            "id": "store",
            "name": "左边服务站",
            "x": 100.0,
            "y": 100.0,
            "inventory": {"tea": 2},
            "dispatch_delay_ms": 500,
            "speed_pixels_per_second": 100.0,
        }
    ]
    event["traffic"]["bindings"]["store"] = "left"
    event["modules"].append(
        {"name": "delivery", "version": "1", "dependencies": ["movement", "facilities"]}
    )
    event["capabilities"] = ["move", "use", "speak", "respond", "delivery"]
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    return path


class CrossingDecisions:
    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        target = "right-seat" if str(state["npc_id"]).endswith(":a") else "left-seat"
        selected = next((code for code in options if code.endswith(":" + target)), "wait")
        return ModelResult(selected, "fixture", "independent-crossing", ModelUsage(requests=1))

    async def aclose(self) -> None:
        pass


class PassageDelivery:
    async def complete(
        self,
        role: str,
        state: Mapping[str, Any] | str,
        instructions: str,
        schema: Mapping[str, Any],
    ) -> ModelResult[dict[str, Any]]:
        if role != "administrator":
            return await UnconfiguredLLMProvider().complete(role, state, instructions, schema)
        assert isinstance(state, Mapping)
        locations = state["world"]["locations"]
        source = next(item["id"] for item in locations if item["id"].endswith(":store"))
        destination = next(item["id"] for item in locations if item["id"].endswith(":right-seat"))
        return await ScriptedLLMProvider(
            [
                {
                    "status": "accepted",
                    "reason": "从左边服务站送一杯茶到右边休息处。",
                    "alternative": "",
                    "steps": [
                        {
                            "kind": "delivery",
                            "source_id": source,
                            "destination_id": destination,
                            "item_kind": "tea",
                            "quantity": 1,
                        }
                    ],
                }
            ]
        ).complete(role, state, instructions, schema)

    async def aclose(self) -> None:
        pass


def test_two_independent_npcs_share_one_bidirectional_passage_and_pause(tmp_path: Path) -> None:
    clock = Clock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=passage_template(tmp_path / "catalog.json"),
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(CrossingDecisions(), UnconfiguredLLMProvider(), "fixture"),
        )
    ) as client:
        entered = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "enter-passage"},
        )
        assert entered.status_code == 201, entered.text
        identity = entered.json()["event_id"]
        await_snapshot(client, identity, lambda s: len(s["traffic"]["journeys"]) == 2)
        clock.advance(0.5)
        crossing = await_snapshot(client, identity, lambda s: s["simulation_time_ms"] == 500)
        assert sum(100.0 < npc["x"] < 300.0 for npc in crossing["npcs"]) == 1
        journeys = crossing["traffic"]["journeys"]
        assert sum(journey["status"] == "moving" for journey in journeys) == 1
        assert sum(journey["status"] == "waiting" for journey in journeys) == 1
        client.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": True, "request_id": "pause-passage"},
        ).raise_for_status()
        clock.advance(3.0)
        frozen = client.get(f"/v1/events/{identity}/snapshot?view=full", headers=AUTH).json()
        assert [npc["x"] for npc in frozen["npcs"]] == [npc["x"] for npc in crossing["npcs"]]
        assert frozen["traffic"] == crossing["traffic"]
        client.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": False, "request_id": "resume-passage"},
        ).raise_for_status()
        clock.advance(1.5)
        halfway = await_snapshot(client, identity, lambda s: s["simulation_time_ms"] == 2000)
        assert sum(j["status"] == "arrived" for j in halfway["traffic"]["journeys"]) == 1
        clock.advance(2.0)
        arrived = await_snapshot(client, identity, lambda s: s["simulation_time_ms"] == 4000)
        assert {npc["name"]: npc["x"] for npc in arrived["npcs"]} == {"甲": 300.0, "乙": 100.0}
        assert arrived["m"]["value"] == entered.json()["m"]["value"]


def test_delivery_joins_the_same_queue_and_only_real_arrival_adds_stock(tmp_path: Path) -> None:
    clock = Clock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=passage_with_store(tmp_path / "catalog.json"),
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(CrossingDecisions(), PassageDelivery(), "fixture"),
        )
    ) as client:
        entered = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "last-seat",
                "request_id": "enter-delivery-passage",
            },
        )
        assert entered.status_code == 201, entered.text
        identity = entered.json()["event_id"]
        await_snapshot(client, identity, lambda s: len(s["traffic"]["journeys"]) == 2)
        command = {"request_id": "one-real-tea", "text": "送一杯茶到右边休息处。"}
        response = client.post(f"/v1/events/{identity}/interventions", headers=AUTH, json=command)
        assert response.status_code == 202, response.text
        await_snapshot(client, identity, lambda s: len(s["deliveries"]) == 1)
        clock.advance(3.0)
        waiting = await_snapshot(client, identity, lambda s: s["simulation_time_ms"] == 3000)
        right = next(prop for prop in waiting["props"] if prop["id"].endswith(":right-seat"))
        assert right["inventory"].get("tea", 0) == 0
        assert waiting["deliveries"][0]["picked_up"] is True
        assert waiting["deliveries"][0]["status"] == "in_transit"
        assert waiting["supply_sources"][0]["inventory"]["tea"] == 1
        moving = [j for j in waiting["traffic"]["journeys"] if j["status"] == "moving"]
        assert len(moving) == 1 and moving[0]["actor_kind"] == "npc"
        client.post(
            f"/v1/events/{identity}/interventions", headers=AUTH, json=command
        ).raise_for_status()
        clock.advance(3.0)
        arrived = await_snapshot(client, identity, lambda s: s["simulation_time_ms"] == 6000)
        right = next(prop for prop in arrived["props"] if prop["id"].endswith(":right-seat"))
        assert right["inventory"].get("tea", 0) == 1
        assert len(arrived["deliveries"]) == 1
        assert arrived["deliveries"][0]["status"] == "delivered"
        assert arrived["deliveries"][0]["arrival_at_ms"] == 6000
        assert arrived["supply_sources"][0]["inventory"]["tea"] == 1


def test_saved_passage_positions_and_queue_resume_without_offline_catchup(tmp_path: Path) -> None:
    clock = Clock()
    path = passage_template(tmp_path / "catalog.json")
    database = tmp_path / "world.sqlite3"

    def app() -> Any:
        return create_app(
            db_path=database,
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(CrossingDecisions(), UnconfiguredLLMProvider(), "fixture"),
        )

    with TestClient(app()) as client:
        response = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "last-seat",
                "request_id": "enter-saved-passage",
            },
        )
        assert response.status_code == 201, response.text
        identity = response.json()["event_id"]
        await_snapshot(client, identity, lambda s: len(s["traffic"]["journeys"]) == 2)
        clock.advance(0.5)
        saved = await_snapshot(client, identity, lambda s: s["simulation_time_ms"] == 500)
        client.post("/v1/session/shutdown", headers=AUTH).raise_for_status()
    clock.advance(600)
    with TestClient(app()) as client:
        restored = client.get(f"/v1/events/{identity}/snapshot?view=full", headers=AUTH).json()
        assert restored["paused"] is True
        assert restored["simulation_time_ms"] == 500
        assert restored["traffic"] == saved["traffic"]
        assert [(n["x"], n["y"]) for n in restored["npcs"]] == [
            (n["x"], n["y"]) for n in saved["npcs"]
        ]
        client.post(
            "/v1/session/pause",
            headers=AUTH,
            json={
                "paused": False,
                "request_id": "resume-saved-passage",
            },
        ).raise_for_status()
        clock.advance(3.5)
        completed = await_snapshot(client, identity, lambda s: s["simulation_time_ms"] == 4000)
        assert {n["name"]: n["x"] for n in completed["npcs"]} == {"甲": 300.0, "乙": 100.0}


@pytest.mark.parametrize("picked_up", [False, True])
def test_cancelling_a_shipment_preserves_real_pickup_and_shared_capacity(
    tmp_path: Path, picked_up: bool
) -> None:
    clock = Clock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=passage_with_store(tmp_path / "catalog.json"),
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(CrossingDecisions(), PassageDelivery(), "fixture"),
        )
    ) as client:
        entered = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "enter-cancel-passage"},
        )
        assert entered.status_code == 201, entered.text
        identity = entered.json()["event_id"]
        await_snapshot(client, identity, lambda s: len(s["traffic"]["journeys"]) == 2)
        endpoint = f"/v1/events/{identity}/interventions"
        client.post(
            endpoint, headers=AUTH, json={"request_id": "tea", "text": "送一杯茶。"}
        ).raise_for_status()
        planned = await_snapshot(client, identity, lambda s: len(s["deliveries"]) == 1)
        shipment_id = planned["deliveries"][0]["id"]
        if picked_up:
            clock.advance(0.75)
            await_snapshot(client, identity, lambda s: s["deliveries"][0]["picked_up"])
        cancellation = client.post(
            endpoint + "/tea/cancel", headers=AUTH, json={"request_id": "cancel-tea"}
        )
        assert cancellation.status_code == 200, cancellation.text
        after = client.get(f"/v1/events/{identity}/snapshot?view=full", headers=AUTH).json()
        stock = after["supply_sources"][0]
        assert stock["reserved"].get("tea", 0) == 0
        assert stock["inventory"]["tea"] == (1 if picked_up else 2)
        if not picked_up:
            assert after["deliveries"][0]["status"] == "cancelled"
            assert all(
                journey["actor_id"] != shipment_id for journey in after["traffic"]["journeys"]
            )
        clock.advance(5.25 if picked_up else 6.0)
        final = await_snapshot(client, identity, lambda s: s["simulation_time_ms"] == 6000)
        assert {npc["name"]: npc["x"] for npc in final["npcs"]} == {"甲": 300.0, "乙": 100.0}
        right = next(prop for prop in final["props"] if prop["id"].endswith(":right-seat"))
        assert right["inventory"].get("tea", 0) == int(picked_up)
        assert final["interventions"][0]["status"] == "cancelled"
        client.post(
            endpoint + "/tea/cancel", headers=AUTH, json={"request_id": "cancel-tea"}
        ).raise_for_status()
        replay = client.get(f"/v1/events/{identity}/snapshot?view=full", headers=AUTH).json()
        assert replay["deliveries"] == final["deliveries"]
        assert replay["supply_sources"] == final["supply_sources"]


@pytest.mark.parametrize("broken", ["disconnected", "position", "capacity", "unbound", "duplicate"])
def test_invalid_passages_are_rejected_before_an_event_can_start(
    tmp_path: Path, broken: str
) -> None:
    path = passage_template(tmp_path / "invalid.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    traffic = catalog["events"][0]["traffic"]
    if broken == "disconnected":
        traffic["waypoints"].append({"id": "island", "x": 400.0, "y": 100.0})
    elif broken == "position":
        traffic["bindings"]["a"] = "right"
    elif broken == "capacity":
        traffic["passages"][0]["capacity"] = 0
    elif broken == "unbound":
        del traffic["bindings"]["right-seat"]
    else:
        traffic["passages"].append({"id": "reverse", "a": "right", "b": "left", "capacity": 1})
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    with pytest.raises(ValueError, match="事件模板无效"):
        create_app(db_path=tmp_path / "world.sqlite3", session_token=TOKEN, template_path=path)
