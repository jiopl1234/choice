"""One global bounded queue, observed at HTTP and the external model seam."""

import asyncio
import json
from collections.abc import Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from threading import Event, Lock
from typing import Any

from choice.ai import (
    AIProviders,
    ModelAccounting,
    ModelResult,
    ModelUsage,
    UnconfiguredDecisionProvider,
)
from choice.app import create_app
from choice.scheduling import SchedulerConfig
from fastapi.testclient import TestClient
from test_background_events import BackgroundModels, independent_catalog
from test_lifecycle_ai import ShippingModels
from test_npc_actions import AUTH, TOKEN, Clock, await_snapshot, tiny_template


class HeldScheduledModels(BackgroundModels):
    def __init__(self) -> None:
        super().__init__()
        self.gate = Event()
        self.lock = Lock()
        self.active = 0
        self.peak = 0

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            await super().choose(state, question, options)
            await asyncio.to_thread(self.gate.wait)
            return ModelResult(
                "wait", "fixture", "held-decision", ModelUsage(total_tokens=7, requests=1)
            )
        finally:
            with self.lock:
                self.active -= 1

    async def aclose(self) -> None:
        self.gate.set()


def test_one_global_bound_prioritizes_foreground_and_gives_every_background_a_turn(
    tmp_path: Path,
) -> None:
    clock = Clock()
    models = HeldScheduledModels()
    try:
        with TestClient(
            create_app(
                db_path=tmp_path / "world.sqlite3",
                session_token=TOKEN,
                template_path=independent_catalog(tmp_path / "catalog.json"),
                clock=clock,
                tick_interval_seconds=0.005,
                heartbeat_timeout_seconds=300,
                providers=AIProviders(models, models, "fixture"),
            )
        ) as client:
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": True, "request_id": "prepare-fair-events"},
            )
            events = [
                client.post(
                    "/v1/events",
                    headers=AUTH,
                    json={
                        "template_id": f"independent-{index}",
                        "request_id": f"enter-fair-{index}",
                    },
                ).json()
                for index in range(4)
            ]
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": False, "request_id": "start-fair-events"},
            )
            await_snapshot(client, events[-1]["event_id"], lambda _: len(models.decisions) >= 8)
            assert models.peak <= 8
            diagnostics = client.get("/v1/diagnostics", headers=AUTH)
            assert diagnostics.status_code == 200
            queue = diagnostics.json()["scheduler"]
            assert queue["active_calls"] == 8
            assert queue["queued_calls"] == 18
            assert queue["max_active"] == 8 and queue["max_queued"] == 64
            first = models.decisions[:8]
            assert first[0]["event_id"] == events[-1]["event_id"]
            assert sum(item["event_id"] == events[-1]["event_id"] for item in first) >= 5
            assert (
                len(
                    {
                        item["event_id"]
                        for item in first
                        if item["event_id"] != events[-1]["event_id"]
                    }
                )
                >= 2
            )
            assert any(
                client.get(f"/v1/events/{event['event_id']}/snapshot", headers=AUTH).json()[
                    "runtime"
                ]["queued_calls"]
                > 0
                for event in events
            )
            models.gate.set()
            for event in events:
                await_snapshot(client, event["event_id"], lambda state: not state["m"]["pending"])
            assert len(models.decisions) == 26
            assert {item["event_id"] for item in models.decisions} == {
                event["event_id"] for event in events
            }
            calls = client.get("/v1/usage", headers=AUTH).json()["calls"]
            decisions = [item for item in calls if item["role"] == "npc_decision"]
            assert sum(item["total_tokens"] for item in decisions) == 182
            assert all(
                item["adopted"] is True and item["queue_wait_ms"] >= 0 and item["latency_ms"] >= 0
                for item in decisions
            )
            assert all(item["cost_status"] == "unknown" for item in decisions)
    finally:
        models.gate.set()


def test_tiny_queue_admits_foreground_first_and_eventually_every_independent_event(
    tmp_path: Path,
) -> None:
    models = HeldScheduledModels()
    try:
        with TestClient(
            create_app(
                db_path=tmp_path / "tiny.sqlite3",
                session_token=TOKEN,
                template_path=independent_catalog(tmp_path / "tiny.json"),
                clock=Clock(),
                tick_interval_seconds=0.005,
                providers=AIProviders(models, models, "fixture"),
                scheduler_config=SchedulerConfig(max_active=1, max_queued=2),
            )
        ) as client:
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": True, "request_id": "prepare-tiny"},
            )
            events = [
                client.post(
                    "/v1/events",
                    headers=AUTH,
                    json={"template_id": f"independent-{index}", "request_id": f"tiny-{index}"},
                ).json()
                for index in range(4)
            ]
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": False, "request_id": "start-tiny"},
            )
            await_snapshot(client, events[-1]["event_id"], lambda _: len(models.decisions) >= 1)
            assert models.decisions[0]["event_id"] == events[-1]["event_id"]
            queue = client.get("/v1/diagnostics", headers=AUTH).json()["scheduler"]
            assert queue["active_calls"] == 1 and queue["queued_calls"] <= 2
            assert queue["rejected_submissions"] > 0
            models.gate.set()
            for event in events:
                await_snapshot(client, event["event_id"], lambda state: not state["m"]["pending"])
            assert models.peak == 1
            assert len(models.decisions) == 26
            assert {request["event_id"] for request in models.decisions} == {
                event["event_id"] for event in events
            }
    finally:
        models.gate.set()


def test_judge_waiting_does_not_report_a_shipping_deadline_shift_as_a_life_change(
    tmp_path: Path,
) -> None:
    path = tiny_template(tmp_path / "semantic-shipping.json")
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
    clock = Clock()
    models = ShippingModels(hold_departure=True)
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
                json={"template_id": "last-seat", "request_id": "semantic-shipping"},
            ).json()
            client.post(
                f"/v1/events/{event['event_id']}/interventions",
                headers=AUTH,
                json={"request_id": "semantic-tea", "text": "从仓库配送一杯茶。"},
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
                held["runtime"]["last_semantic_update_ms"]
                == departed["runtime"]["last_semantic_update_ms"]
                == 1100
            )
            assert held["deliveries"][0]["x"] == departed["deliveries"][0]["x"] == 90.0
            assert held["facts"] == departed["facts"]
            assert held["runtime"]["lag_ms"] == 100
            models.release.set()
            await_snapshot(client, event["event_id"], lambda state: not state["m"]["pending"])
            clock.advance(0.1)
            resumed = await_snapshot(
                client, event["event_id"], lambda state: state["deliveries"][0]["x"] == 100.0
            )
            assert resumed["runtime"]["last_semantic_update_ms"] == 1300
    finally:
        models.release.set()


class ManyDetectionsModels(BackgroundModels):
    def __init__(self) -> None:
        super().__init__()
        self.gate = Event()
        self.lock = Lock()
        self.active = 0
        self.peak = 0
        self.verifiers: list[dict[str, Any]] = []

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        if state["npc_id"].endswith("-0") and not any(
            item["kind"] == "activity" for item in state["observations"]
        ):
            return ModelResult(
                next(item for item in options if item.startswith("use:")),
                "fixture",
                "background-decisions",
            )
        return await super().choose(state, question, options)

    async def complete(
        self,
        role: str,
        state: Mapping[str, Any] | str,
        instructions: str,
        schema: Mapping[str, Any],
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        if role == "npc_reflection":
            source = next(
                item["id"] for item in state["observations"] if item["kind"] == "activity"
            )
            return ModelResult(
                {
                    "memory": {
                        "kind": "inference",
                        "text": "我根据自己观察的活动形成了一条仍待核验的判断。",
                        "evidence_ids": [source],
                    },
                    "relation_updates": [],
                    "detection": {
                        "explicit": True,
                        "claim": "我确认有人通过社区安排操控邻里关系。",
                        "evidence_ids": [source],
                    },
                },
                "fixture",
                "twenty-reflections",
            )
        if role not in {"goodwill_judge", "detection_verifier"}:
            return await super().complete(role, state, instructions, schema)
        with self.lock:
            self.active += 1
            self.peak = max(self.peak, self.active)
            if role == "detection_verifier":
                self.verifiers.append(deepcopy(dict(state)))
        try:
            await asyncio.to_thread(self.gate.wait)
            if role == "detection_verifier":
                return ModelResult(
                    {
                        "verified": False,
                        "reason": "普通活动不足以证明暗中操控。",
                        "evidence_ids": list(state["candidate"]["evidence_ids"]),
                    },
                    "fixture",
                    "twenty-verifiers",
                )
            return await super().complete(role, state, instructions, schema)
        finally:
            with self.lock:
                self.active -= 1

    async def aclose(self) -> None:
        self.gate.set()


def test_twenty_detection_verifiers_share_the_global_bound_and_same_batch_barrier(
    tmp_path: Path,
) -> None:
    path = independent_catalog(tmp_path / "twenty-verifiers.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    event = catalog["events"][-1]
    for npc in event["npcs"]:
        npc["x"] = 100.0
    path.write_text(json.dumps({"events": [event]}, ensure_ascii=False), encoding="utf-8")
    models = ManyDetectionsModels()
    clock = Clock()
    try:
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
            created = client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": "independent-3", "request_id": "twenty-verifiers"},
            ).json()
            await_snapshot(client, created["event_id"], lambda _: len(models.verifiers) >= 7)
            assert models.peak <= 8
            waiting = client.get(f"/v1/events/{created['event_id']}/snapshot", headers=AUTH).json()
            assert waiting["m"]["value"] == 50.0 and waiting["m"]["pending"] is True
            assert (
                client.get("/v1/diagnostics", headers=AUTH).json()["scheduler"]["queued_calls"]
                >= 13
            )
            models.gate.set()
            settled = await_snapshot(
                client, created["event_id"], lambda state: not state["m"]["pending"]
            )
            assert settled["m"]["value"] == 50.0
            assert len(models.verifiers) == 20
            assert len({request["batch_id"] for request in models.verifiers}) == 1
    finally:
        models.gate.set()


def test_expired_queued_decisions_are_rebuilt_before_a_model_call(tmp_path: Path) -> None:
    clock = Clock()
    models = HeldScheduledModels()
    try:
        with TestClient(
            create_app(
                db_path=tmp_path / "expired.sqlite3",
                session_token=TOKEN,
                template_path=independent_catalog(tmp_path / "expired.json"),
                clock=clock,
                tick_interval_seconds=0.005,
                heartbeat_timeout_seconds=300,
                providers=AIProviders(models, models, "fixture"),
            )
        ) as client:
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": True, "request_id": "hold-expiry"},
            )
            events = [
                client.post(
                    "/v1/events",
                    headers=AUTH,
                    json={"template_id": f"independent-{index}", "request_id": f"expiry-{index}"},
                ).json()
                for index in range(4)
            ]
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": False, "request_id": "start-expiry"},
            )
            await_snapshot(client, events[-1]["event_id"], lambda _: len(models.decisions) == 8)
            clock.advance(121)
            await_snapshot(
                client, events[-1]["event_id"], lambda state: state["simulation_time_ms"] == 121000
            )
            models.gate.set()
            for event in events:
                await_snapshot(client, event["event_id"], lambda state: not state["m"]["pending"])
            assert all(request["simulation_time_ms"] == 121000 for request in models.decisions[8:])
            diagnostics = client.get("/v1/diagnostics", headers=AUTH).json()
            assert any(
                job["status"] == "expired" and job["adopted"] is False
                for job in diagnostics["jobs"]
            )
    finally:
        models.gate.set()


class LateScheduledModels(HeldScheduledModels):
    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        await BackgroundModels.choose(self, state, question, options)
        waiter = asyncio.create_task(asyncio.to_thread(self.gate.wait))
        try:
            await asyncio.shield(waiter)
        except asyncio.CancelledError:
            await asyncio.shield(waiter)
        return ModelResult(
            "wait",
            "fixture",
            "late-unknown-usage",
            ModelUsage(requests=1),
            accounting=ModelAccounting(
                estimated_tokens=23, reported_tokens=None, unknown_usage_requests=1
            ),
        )


def test_pause_cancels_queued_calls_and_preserves_late_unknown_usage_on_reopen(
    tmp_path: Path,
) -> None:
    clock = Clock()
    models = LateScheduledModels()
    database = tmp_path / "late.sqlite3"
    catalog = independent_catalog(tmp_path / "late.json")
    try:
        with TestClient(
            create_app(
                db_path=database,
                session_token=TOKEN,
                template_path=catalog,
                clock=clock,
                tick_interval_seconds=0.005,
                heartbeat_timeout_seconds=300,
                providers=AIProviders(models, models, "fixture"),
            )
        ) as client:
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": True, "request_id": "prepare-late"},
            )
            events = [
                client.post(
                    "/v1/events",
                    headers=AUTH,
                    json={"template_id": f"independent-{index}", "request_id": f"late-{index}"},
                ).json()
                for index in range(4)
            ]
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": False, "request_id": "start-late"},
            )
            await_snapshot(client, events[-1]["event_id"], lambda _: len(models.decisions) == 8)
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": True, "request_id": "cancel-late"},
            )
            snapshots = [
                client.get(
                    f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
                ).json()
                for event in events
            ]
            clock.advance(60)
            models.gate.set()
            await_snapshot(
                client,
                events[-1]["event_id"],
                lambda _: len(client.get("/v1/usage", headers=AUTH).json()["calls"]) == 8,
            )
            calls = client.get("/v1/usage", headers=AUTH).json()["calls"]
            assert len(models.decisions) == 8
            assert all(
                call["requests"] == 1
                and call["total_tokens"] is None
                and call["reported_tokens"] is None
                and call["unknown_usage_requests"] == 1
                and call["estimated_tokens"] == 23
                and call["adopted"] is False
                and call["discarded"] == "cancelled"
                for call in calls
            )
            assert [
                client.get(
                    f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
                ).json()
                for event in events
            ] == snapshots
            assert (
                client.get("/v1/diagnostics", headers=AUTH).json()["scheduler"]["queued_calls"] == 0
            )
        clock.advance(3600)
        with TestClient(
            create_app(
                db_path=database,
                session_token=TOKEN,
                template_path=catalog,
                clock=clock,
                providers=AIProviders(models, models, "fixture"),
            )
        ) as reopened:
            assert reopened.get("/v1/usage", headers=AUTH).json()["calls"] == calls
            assert len(models.decisions) == 8
    finally:
        models.gate.set()
