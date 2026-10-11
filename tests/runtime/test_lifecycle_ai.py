"""Clock and model-boundary lifecycle behavior through HTTP."""

import asyncio
import json
from collections.abc import Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from typing import Any

import pytest
from choice.ai import (
    AIProviders,
    FailureCode,
    ModelFailure,
    ModelResult,
    ModelUsage,
    UnconfiguredDecisionProvider,
    UnconfiguredLLMProvider,
)
from choice.app import create_app
from fastapi.testclient import TestClient
from test_npc_actions import AUTH, TOKEN, Clock, await_snapshot, tiny_template

from tests.support.grounding_fixture import grounded_payload


class OneSlowDecision:
    def __init__(self) -> None:
        self.entered = Event()
        self.release = Event()
        self.first_event: str | None = None
        self.requests: list[dict[str, Any]] = []

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        self.requests.append(deepcopy(dict(state)))
        if state["name"] != "甲" or self.first_event is not None:
            return ModelResult(
                None,
                "fixture",
                "slow-decision",
                failure=ModelFailure(FailureCode.TIMEOUT, "未提供另一条人物决定。"),
            )
        self.first_event = str(state["event_id"])
        self.entered.set()
        while not self.release.is_set():
            try:
                await asyncio.sleep(0.005)
            except asyncio.CancelledError:
                continue
        return ModelResult(
            next(option for option in options if option.startswith("use:")),
            "fixture",
            "slow-decision",
            ModelUsage(total_tokens=37, requests=1),
        )

    async def aclose(self) -> None:
        self.release.set()


class WalkThenUnavailable:
    def __init__(self) -> None:
        self.moved = False

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        if state["name"] == "甲" and not self.moved:
            self.moved = True
            return ModelResult(
                next(option for option in options if option.startswith("move:")), "fixture", "walk"
            )
        return ModelResult(
            None,
            "fixture",
            "walk",
            failure=ModelFailure(FailureCode.TIMEOUT, "测试供应商未给出新选择。", True),
        )

    async def aclose(self) -> None:
        pass


def test_expired_client_lease_commits_complete_online_movement_and_no_offline_catchup(
    tmp_path: Path,
) -> None:
    path = tiny_template(tmp_path / "walking.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    catalog["events"][0]["props"][0]["x"] = 310.0
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    clock = Clock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=2,
            providers=AIProviders(WalkThenUnavailable(), UnconfiguredLLMProvider(), "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "enter-walking"},
        ).json()
        await_snapshot(
            client, event["event_id"], lambda state: state["npcs"][0]["intent"] is not None
        )
        await_snapshot(client, event["event_id"], lambda state: "暂不可用" in state["m"]["reason"])
        clock.advance(3)
        paused = await_snapshot(client, event["event_id"], lambda state: state["paused"])
        walker = paused["npcs"][0]
        assert paused["simulation_time_ms"] == 2000
        assert walker["x"] == 300.0
        assert walker["intent"]["elapsed_ms"] == 2000
        assert (
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": False, "request_id": "resume-walking"},
            ).status_code
            == 200
        )
        clock.advance(0.1)
        arrived = await_snapshot(
            client, event["event_id"], lambda state: state["npcs"][0]["x"] == 310.0
        )
        assert arrived["simulation_time_ms"] == 2100
        assert len([fact for fact in arrived["facts"] if fact["kind"] == "arrival"]) == 1


def test_focus_changes_and_clock_revisions_preserve_a_slow_npcs_valid_personal_proposal(
    tmp_path: Path,
) -> None:
    path = tiny_template(tmp_path / "two-events.json", second_event=True)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    catalog["events"][1]["npcs"][0]["memories"][0]["text"] = "另一个事件专有的秘密。"
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    clock = Clock()
    models = OneSlowDecision()
    try:
        with TestClient(
            create_app(
                db_path=tmp_path / "world.sqlite3",
                session_token=TOKEN,
                template_path=path,
                clock=clock,
                tick_interval_seconds=0.005,
                providers=AIProviders(models, UnconfiguredLLMProvider(), "fixture"),
            )
        ) as client:
            first = client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": "last-seat", "request_id": "enter-slow"},
            ).json()
            assert models.entered.wait(1)
            second = client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": "another-seat", "request_id": "enter-other"},
            ).json()
            clock.advance(2)
            for view in ("full", "limited", "full", "limited"):
                assert (
                    client.get(
                        f"/v1/events/{first['event_id']}/snapshot?view={view}", headers=AUTH
                    ).status_code
                    == 200
                )
            models.release.set()
            current = await_snapshot(
                client, first["event_id"], lambda state: bool(state["props"][0]["occupants"])
            )
            assert current["props"][0]["occupants"] == [first["npcs"][0]["id"]]
            assert current["simulation_mode"] == "background"
            for request in models.requests:
                if request["event_id"] == first["event_id"]:
                    serialized = json.dumps(request, ensure_ascii=False)
                    assert (
                        second["event_id"] not in serialized
                        and "另一个事件专有的秘密" not in serialized
                    )
    finally:
        models.release.set()


@pytest.mark.parametrize("lifecycle", ["pause", "shutdown"])
def test_late_npc_decision_is_discarded_but_actual_usage_is_saved_separately(
    tmp_path: Path, lifecycle: str
) -> None:
    path = tiny_template(tmp_path / "late-decision.json")
    models = OneSlowDecision()
    db_path = tmp_path / "world.sqlite3"
    clock = Clock()
    with TestClient(
        create_app(
            db_path=db_path,
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(models, UnconfiguredLLMProvider(), "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "enter-late"},
        ).json()
        assert models.entered.wait(1)
        response = client.post(
            "/v1/session/pause" if lifecycle == "pause" else "/v1/session/shutdown",
            headers=AUTH,
            json={"paused": True, "request_id": "pause-late"} if lifecycle == "pause" else None,
        )
        assert response.status_code == 200
        before = client.get(
            f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
        ).json()
        models.release.set()
        deadline = monotonic() + 1
        recorded: list[dict[str, Any]] = []
        while monotonic() < deadline:
            response = client.get("/v1/usage", headers=AUTH)
            assert response.status_code == 200
            recorded = [row for row in response.json()["calls"] if row["total_tokens"] == 37]
            if recorded:
                break
            sleep(0.005)
        assert len(recorded) == 1 and recorded[0]["event_id"] == event["event_id"]
        after = client.get(
            f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
        ).json()
        assert after == before
        assert after["props"][0]["occupants"] == []
    with TestClient(
        create_app(
            db_path=db_path,
            session_token=TOKEN,
            template_path=path,
            providers=AIProviders(
                UnconfiguredDecisionProvider(), UnconfiguredLLMProvider(), "unconfigured"
            ),
        )
    ) as reopened:
        records = reopened.get("/v1/usage", headers=AUTH).json()["calls"]
        assert len([row for row in records if row["total_tokens"] == 37]) == 1


class ShippingModels:
    def __init__(self, *, hold_departure: bool = False) -> None:
        self.hold_departure = hold_departure
        self.entered = Event()
        self.release = Event()

    async def complete(
        self,
        role: str,
        state: Mapping[str, Any] | str,
        instructions: str,
        schema: Mapping[str, Any],
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        output: dict[str, Any]
        if role == "administrator":
            world = state["world"]
            output = {
                "status": "accepted",
                "reason": "从现有仓库配送一杯茶，供人物自行使用。",
                "alternative": "",
                "steps": [
                    {
                        "kind": "delivery",
                        "source_id": world["stocks"][0]["source_id"],
                        "destination_id": next(
                            item["id"]
                            for item in world["locations"]
                            if item["id"].endswith(":bench")
                        ),
                        "item_kind": "tea",
                        "quantity": 1,
                    }
                ],
            }
        elif role == "goodwill_judge":
            kinds = {item["kind"] for item in state["evidence"]}
            if (
                self.hold_departure
                and "delivery_departure" in kinds
                and "delivery_arrival" not in kinds
            ):
                self.entered.set()
                await asyncio.to_thread(self.release.wait)
            output = {
                "value": 50.0,
                "reason": "固定测试裁判根据来源判断当前处境。",
                "evidence_ids": [state["evidence"][0]["id"]],
                "covered_npc_ids": list(state["scoring_npc_ids"]),
            }
        elif role == "goodwill_grounding":
            output = grounded_payload(state)
        else:
            return ModelResult(
                None,
                "fixture",
                "shipping",
                failure=ModelFailure(FailureCode.UNCONFIGURED, "没有人物反思输出。"),
            )
        return ModelResult(output, "fixture", "shipping", ModelUsage(requests=1))

    async def aclose(self) -> None:
        self.release.set()


def test_judge_barrier_preserves_actual_departure_and_resumes_remaining_travel(
    tmp_path: Path,
) -> None:
    path = tiny_template(tmp_path / "held-shipping.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    catalog["events"][0]["supply_sources"] = [
        {
            "id": "stock",
            "name": "社区仓库",
            "x": 80.0,
            "y": 100.0,
            "inventory": {"tea": 4},
            "dispatch_delay_ms": 1000,
            "speed_pixels_per_second": 100.0,
        }
    ]
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    models = ShippingModels(hold_departure=True)
    clock = Clock()
    try:
        with TestClient(
            create_app(
                db_path=tmp_path / "world.sqlite3",
                session_token=TOKEN,
                template_path=path,
                clock=clock,
                tick_interval_seconds=0.005,
                providers=AIProviders(UnconfiguredDecisionProvider(), models, "fixture"),
            )
        ) as client:
            event = client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": "last-seat", "request_id": "enter-shipping"},
            ).json()
            client.post(
                f"/v1/events/{event['event_id']}/interventions",
                headers=AUTH,
                json={"request_id": "ship-during-judge", "text": "从仓库送一杯茶。"},
            )
            await_snapshot(
                client,
                event["event_id"],
                lambda state: bool(state["deliveries"]) and not state["m"]["pending"],
            )
            clock.advance(1.1)
            assert models.entered.wait(1)
            departed = client.get(
                f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
            ).json()
            clock.advance(0.1)
            held = await_snapshot(
                client, event["event_id"], lambda state: state["simulation_time_ms"] == 1200
            )
            assert (
                held["deliveries"][0]["departed_at_ms"]
                == departed["deliveries"][0]["departed_at_ms"]
                == 1000
            )
            assert held["deliveries"][0]["x"] == departed["deliveries"][0]["x"] == 90.0
            models.release.set()
            await_snapshot(client, event["event_id"], lambda state: not state["m"]["pending"])
            clock.advance(0.1)
            resumed = await_snapshot(
                client, event["event_id"], lambda state: state["deliveries"][0]["x"] == 100.0
            )
            assert resumed["deliveries"][0]["status"] == "in_transit"
            clock.advance(0.1)
            arrived = await_snapshot(
                client,
                event["event_id"],
                lambda state: state["deliveries"][0]["status"] == "delivered",
            )
            assert arrived["supply_sources"][0]["inventory"]["tea"] == 3
            assert (
                len([fact for fact in arrived["facts"] if fact["kind"] == "delivery_arrival"]) == 1
            )
    finally:
        models.release.set()
