"""Cadence and independent event life through public session requests."""

import json
from collections.abc import Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from typing import Any

import pytest
from choice.ai import (
    AIProviders,
    FailureCode,
    ModelAccounting,
    ModelFailure,
    ModelResult,
    ModelUsage,
)
from choice.app import create_app
from fastapi.testclient import TestClient
from test_npc_actions import AUTH, TOKEN, Clock, await_snapshot, tiny_template

from tests.support.grounding_fixture import grounded_payload


class BackgroundModels:
    def __init__(
        self, *, move_first: bool = False, score: float = 50.0, reflect: bool = False
    ) -> None:
        self.decisions: list[dict[str, Any]] = []
        self.move_first = move_first
        self.score = score
        self.success_marker: str | None = None
        self.reflect = reflect

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        first = not any(item["npc_id"] == state["npc_id"] for item in self.decisions)
        self.decisions.append(deepcopy(dict(state)))
        option = (
            next((item for item in options if item.startswith("move:")), "wait")
            if self.move_first and first
            else "wait"
        )
        return ModelResult(option, "fixture", "background-decisions")

    async def complete(
        self,
        role: str,
        state: Mapping[str, Any] | str,
        instructions: str,
        schema: Mapping[str, Any],
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        if role == "goodwill_grounding":
            return ModelResult(
                grounded_payload(state),
                "fixture",
                "background-grounding",
                ModelUsage(total_tokens=11, requests=1),
                accounting=ModelAccounting(15, 11, 0),
            )
        if role == "npc_reflection" and self.reflect:
            source = next(
                item["id"] for item in reversed(state["observations"]) if item["kind"] != "facility"
            )
            return ModelResult(
                {
                    "memory": {
                        "kind": "inference",
                        "text": "我根据自己的观察记下经过，仍保留来源。",
                        "evidence_ids": [source],
                    },
                    "relation_updates": [],
                    "detection": {"explicit": False, "claim": "", "evidence_ids": []},
                },
                "fixture",
                "background-reflection",
            )
        if role == "goodwill_judge":
            return ModelResult(
                {
                    "value": 100.0
                    if self.success_marker and self.success_marker in str(state)
                    else self.score,
                    "reason": "这是固定外部回应，验证生活节奏而不代表真实质量。",
                    "evidence_ids": [state["evidence"][0]["id"]],
                    "covered_npc_ids": list(state["scoring_npc_ids"]),
                },
                "fixture",
                "background-judge",
                ModelUsage(total_tokens=13, requests=1),
                accounting=ModelAccounting(17, 13, 0),
            )
        if role == "administrator":
            world = state["world"]
            source = next(
                item
                for item in world["stocks"]
                if item["item_kind"] == "tea" and item["quantity"] > 0
            )
            destination = next(
                item for item in world["locations"] if item["id"] != source["source_id"]
            )
            return ModelResult(
                {
                    "status": "accepted",
                    "reason": "从社区仓库按实际路程配送一杯茶，人物自行决定是否使用。",
                    "alternative": "",
                    "steps": [
                        {
                            "kind": "delivery",
                            "source_id": source["source_id"],
                            "destination_id": destination["id"],
                            "item_kind": "tea",
                            "quantity": 1,
                        }
                    ],
                },
                "fixture",
                "background-administrator",
                ModelUsage(total_tokens=19, requests=1),
                accounting=ModelAccounting(23, 19, 0),
            )
        return ModelResult(
            None,
            "fixture",
            "background-language",
            failure=ModelFailure(FailureCode.UNCONFIGURED, "该外部角色未配置测试回应。"),
        )

    async def aclose(self) -> None:
        pass


@pytest.mark.parametrize("reflect", [False, True])
def test_focused_success_has_low_cadence_while_its_committed_movement_continues(
    tmp_path: Path,
    reflect: bool,
) -> None:
    path = tiny_template(tmp_path / "successful-life.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    catalog["events"][0]["npcs"] = catalog["events"][0]["npcs"][:1]
    catalog["events"][0]["props"][0]["x"] = 230.0
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    clock = Clock()
    models = BackgroundModels(move_first=True, score=100.0, reflect=reflect)
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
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
            json={"template_id": "last-seat", "request_id": "enter-successful-life"},
        ).json()
        won = await_snapshot(client, event["event_id"], lambda state: state["outcome"] == "success")
        assert won["simulation_mode"] == "foreground"
        clock.advance(0.5)
        moving = await_snapshot(
            client, event["event_id"], lambda state: state["simulation_time_ms"] == 500
        )
        assert moving["npcs"][0]["x"] == 150.0
        clock.advance(2.0)
        arrived = await_snapshot(
            client, event["event_id"], lambda state: state["npcs"][0]["x"] == 230.0
        )
        assert len(models.decisions) == 1
        assert arrived["runtime"]["cadence"] == "success"
        assert arrived["runtime"]["decision_interval_ms"] == 10000
        assert arrived["runtime"]["last_semantic_update_ms"] == 2500
        if reflect:
            await_snapshot(
                client,
                event["event_id"],
                lambda state: (
                    any(memory["kind"] == "inference" for memory in state["npcs"][0]["memories"])
                    and len(
                        [
                            call
                            for call in client.get("/v1/usage", headers=AUTH).json()["calls"]
                            if call["role"] == "goodwill_judge"
                        ]
                    )
                    >= 2
                    and not state["m"]["pending"]
                ),
            )
            assert len(models.decisions) == 1
            clock.advance(0.5)
            await_snapshot(
                client,
                event["event_id"],
                lambda state: (
                    state["simulation_time_ms"] == 3000
                    and state["runtime"]["active_calls"] == 0
                    and state["runtime"]["queued_calls"] == 0
                ),
            )
            assert len(models.decisions) == 1
        clock.advance(7.0 if reflect else 7.5)
        await_snapshot(client, event["event_id"], lambda _: len(models.decisions) == 2)


def test_declared_capabilities_limit_real_model_options_and_reject_disabled_delivery(
    tmp_path: Path,
) -> None:
    path = tiny_template(tmp_path / "movement-only.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    template = catalog["events"][0]
    template["props"].append(
        {
            "id": "far-bench",
            "kind": "bench",
            "name": "远处座位",
            "x": 240.0,
            "y": 100.0,
            "capacity": 1,
        }
    )
    template["supply_sources"] = [
        {"id": "stock", "name": "社区仓库", "x": 80.0, "y": 100.0, "inventory": {"tea": 4}}
    ]
    template["capabilities"] = ["move"]
    template["modules"] = [{"name": "movement", "version": "1", "dependencies": []}]
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    models = BackgroundModels()
    with TestClient(
        create_app(
            db_path=tmp_path / "movement-only.sqlite3",
            session_token=TOKEN,
            template_path=path,
            clock=Clock(),
            tick_interval_seconds=0.005,
            providers=AIProviders(models, models, "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events", headers=AUTH, json={"template_id": "last-seat", "request_id": "move-only"}
        ).json()
        ready = await_snapshot(client, event["event_id"], lambda state: not state["m"]["pending"])
        assert all(
            {item["kind"] for item in request["actions"]} <= {"wait", "move"}
            for request in models.decisions
        )
        assert all(
            any(item["kind"] == "move" for item in request["actions"])
            for request in models.decisions
        )
        denied = client.post(
            f"/v1/events/{event['event_id']}/interventions",
            headers=AUTH,
            json={"request_id": "disabled-delivery", "text": "配送一杯茶。"},
        )
        assert denied.status_code == 409 and "配送" in denied.json()["detail"]
        snapshot = client.get(
            f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
        ).json()
        assert (
            snapshot["supply_sources"] == ready["supply_sources"] and snapshot["deliveries"] == []
        )
        assert not any(
            call["role"] == "administrator"
            for call in client.get("/v1/usage", headers=AUTH).json()["calls"]
        )


def test_successful_reflection_does_not_bypass_low_frequency_decision_cadence(
    tmp_path: Path,
) -> None:
    path = tiny_template(tmp_path / "reflection-cadence.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    template = catalog["events"][0]
    template["npcs"] = template["npcs"][:1]
    template["supply_sources"] = [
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
    clock = Clock()
    models = BackgroundModels(score=100.0, reflect=True)
    with TestClient(
        create_app(
            db_path=tmp_path / "reflection-cadence.sqlite3",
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
            json={"template_id": "last-seat", "request_id": "reflection-cadence"},
        ).json()
        await_snapshot(client, event["event_id"], lambda state: state["outcome"] == "success")
        client.post(
            f"/v1/events/{event['event_id']}/interventions",
            headers=AUTH,
            json={"request_id": "reflection-source", "text": "配送一杯茶。"},
        )
        await_snapshot(
            client,
            event["event_id"],
            lambda state: bool(state["deliveries"]) and not state["m"]["pending"],
        )
        clock.advance(1)
        await_snapshot(
            client,
            event["event_id"],
            lambda state: (
                any(memory["kind"] == "inference" for memory in state["npcs"][0]["memories"])
                and not state["m"]["pending"]
                and state["runtime"]["active_calls"] == 0
                and state["runtime"]["queued_calls"] == 0
            ),
        )
        clock.advance(0.1)
        await_snapshot(
            client,
            event["event_id"],
            lambda state: (
                state["simulation_time_ms"] == 1100
                and state["runtime"]["active_calls"] == 0
                and state["runtime"]["queued_calls"] == 0
            ),
        )
        assert len(models.decisions) == 1
        clock.advance(8.9)
        await_snapshot(client, event["event_id"], lambda _: len(models.decisions) == 2)


def independent_catalog(path: Path) -> Path:
    tiny_template(path)
    source = json.loads(path.read_text(encoding="utf-8"))["events"][0]
    events = []
    for index, size in enumerate((2, 2, 2, 20)):
        event = deepcopy(source)
        event["template_id"] = f"independent-{index}"
        event["title"] = f"独立社区{index}的普通午后"
        event["npcs"] = []
        for member in range(size):
            npc = deepcopy(source["npcs"][0])
            identity = f"neighbor-{member}"
            npc.update(id=identity, name="同名邻居", x=100.0 + member * 10)
            npc["memories"][0].update(
                id=f"memory-{member}",
                source=identity,
                text=f"PRIVATE_{index}_{member}：仅本人的独立经历。",
            )
            event["npcs"].append(npc)
        event["supply_sources"] = [
            {"id": "warehouse", "name": "社区仓库", "x": 90.0, "y": 100.0, "inventory": {"tea": 4}}
        ]
        events.append(event)
    path.write_text(json.dumps({"events": events}, ensure_ascii=False), encoding="utf-8")
    return path


def test_twenty_foreground_neighbors_and_three_background_events_stay_independent_and_reopen(
    tmp_path: Path,
) -> None:
    path = independent_catalog(tmp_path / "independent-catalog.json")
    db_path = tmp_path / "world.sqlite3"
    clock = Clock()
    models = BackgroundModels()
    models.success_marker = "PRIVATE_0_"
    with TestClient(
        create_app(
            db_path=db_path,
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
            providers=AIProviders(models, models, "fixture"),
        )
    ) as client:
        events = [
            client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": f"independent-{index}", "request_id": f"enter-{index}"},
            ).json()
            for index in range(4)
        ]
        for event in events:
            await_snapshot(client, event["event_id"], lambda state: not state["m"]["pending"])
        assert len(models.decisions) == 26
        clock.advance(2.0)
        await_snapshot(
            client,
            events[3]["event_id"],
            lambda _: (
                len(
                    [item for item in models.decisions if item["event_id"] == events[3]["event_id"]]
                )
                == 40
            ),
        )
        assert [
            len([item for item in models.decisions if item["event_id"] == event["event_id"]])
            for event in events[:3]
        ] == [2, 2, 2]
        clock.advance(8.0)
        for event in events[:3]:
            await_snapshot(
                client,
                event["event_id"],
                lambda _, identity=event["event_id"]: (
                    len([item for item in models.decisions if item["event_id"] == identity]) == 4
                ),
            )
        for index, event in enumerate(events):
            scoped = [item for item in models.decisions if item["event_id"] == event["event_id"]]
            for request in scoped:
                member = int(request["npc_id"].rsplit("-", 1)[1])
                text = json.dumps(request, ensure_ascii=False)
                assert f"PRIVATE_{index}_{member}：" in text
                for other_index, other_event in enumerate(events):
                    if other_index != index:
                        assert f"PRIVATE_{other_index}_" not in text
                        assert other_event["event_id"] not in text
                assert all(
                    identity.startswith(event["event_id"] + ":")
                    for identity in request["self"]["relations"]
                )
        visited = client.post(
            "/v1/focus",
            headers=AUTH,
            json={"event_id": events[0]["event_id"], "request_id": "revisit-success"},
        ).json()
        assert visited["outcome"] == "success"
        assert visited["runtime"]["cadence"] == "success"
        queued = client.post(
            f"/v1/events/{events[0]['event_id']}/interventions",
            headers=AUTH,
            json={"request_id": "success-tea", "text": "请从社区仓库给公共座位送一杯茶。"},
        )
        assert queued.status_code == 202
        await_snapshot(
            client,
            events[0]["event_id"],
            lambda state: bool(state["deliveries"]) and not state["m"]["pending"],
        )
        clock.advance(2.0)
        delivered = await_snapshot(
            client,
            events[0]["event_id"],
            lambda state: state["interventions"][0]["status"] == "completed",
        )
        assert delivered["outcome"] == "success"
        assert delivered["props"][0]["inventory"]["tea"] == 1
        accounting = client.get("/v1/usage", headers=AUTH).json()["calls"]
        admin_call = next(item for item in accounting if item["role"] == "administrator")
        assert admin_call["estimated_tokens"] == 23 and admin_call["reported_tokens"] == 19
        assert admin_call["total_tokens"] == 19 and admin_call["adopted"] is True
        assert all(
            item["estimated_tokens"] == 17 and item["reported_tokens"] == 13
            for item in accounting
            if item["role"] == "goodwill_judge"
        )
        client.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": True, "request_id": "pause-all-events"},
        )
        saved = {
            event["event_id"]: client.get(
                f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
            ).json()
            for event in events
        }
        clock.advance(30)
        assert all(
            client.get(f"/v1/events/{identity}/snapshot", headers=AUTH).json()["simulation_time_ms"]
            == state["simulation_time_ms"]
            for identity, state in saved.items()
        )
        assert client.post("/v1/session/shutdown", headers=AUTH).json() == {"saved": True}
    clock.advance(3600)
    with TestClient(
        create_app(db_path=db_path, session_token=TOKEN, template_path=path, clock=clock)
    ) as reopened:
        for identity, before in saved.items():
            after = reopened.get(f"/v1/events/{identity}/snapshot?view=full", headers=AUTH).json()
            assert after["paused"] is True
            for field in ("simulation_time_ms", "outcome", "npcs", "props", "facts", "dialogue"):
                assert after[field] == before[field]


def test_fixed_roster_keeps_initial_source_chains_and_reopen_does_not_duplicate_knowledge(
    tmp_path: Path,
) -> None:
    path = tiny_template(tmp_path / "initial-knowledge.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    catalog["events"][0]["npcs"][0]["memories"].extend(
        [
            {
                "id": "a-hearsay",
                "kind": "hearsay",
                "text": "只有甲听到的一条转述。",
                "source": "a",
                "simulation_time_ms": 0,
            },
            {
                "id": "a-inference",
                "kind": "inference",
                "text": "甲自己的不确定推断，需要两个来源。",
                "source": "a-private",
                "simulation_time_ms": 0,
                "evidence_ids": ["a-private", "a-hearsay"],
            },
        ]
    )
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    db_path = tmp_path / "world.sqlite3"
    clock = Clock()
    models = BackgroundModels()
    with TestClient(
        create_app(
            db_path=db_path,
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
            json={"template_id": "last-seat", "request_id": "enter-initial-sources"},
        ).json()
        observed = await_snapshot(client, event["event_id"], lambda _: len(models.decisions) == 2)
        assert len(observed["facts"]) == 4
        first = observed["npcs"][0]
        inference = next(memory for memory in first["memories"] if memory["kind"] == "inference")
        assert inference["evidence_ids"] == [
            event["event_id"] + ":a-private",
            event["event_id"] + ":a-hearsay",
        ]
        assert len(first["known_fact_ids"]) == 3
        first_request = next(request for request in models.decisions if request["name"] == "甲")
        assert any(
            item["kind"] == "inference" and item["evidence_ids"] == inference["evidence_ids"]
            for item in first_request["observations"]
        )
        second_request = next(request for request in models.decisions if request["name"] == "乙")
        assert "甲自己的不确定推断" not in str(second_request)
        client.post("/v1/session/shutdown", headers=AUTH)
    clock.advance(3600)
    with TestClient(
        create_app(db_path=db_path, session_token=TOKEN, template_path=path, clock=clock)
    ) as reopened:
        persisted = reopened.get(
            f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
        ).json()
        assert persisted["facts"] == observed["facts"]
        assert persisted["npcs"] == observed["npcs"]
