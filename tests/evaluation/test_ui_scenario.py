"""Offline Godot scenarios settle through the genuine public HTTP authority."""

import asyncio
import json
import sys
from collections.abc import Callable, Mapping
from copy import deepcopy
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from typing import Any

import pytest
from choice.ai import AIProviders, ModelResult
from choice.ai.types import State
from choice.app import create_app
from choice.evaluation_cases import ReplayClock
from choice.grounding import GROUNDING_ROLE
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from run_game import scenario_catalog  # noqa: E402
from ui_scenario import PRIVATE_REASON, ScenarioModels  # noqa: E402

TOKEN = "offline-ui-scenario-test"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class ObservedScenarioModels(ScenarioModels):
    def __init__(self, scenario: str) -> None:
        super().__init__(scenario)
        self.review_requested = Event()
        self.review_released = Event()
        self.reviews: list[dict[str, Any]] = []

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        if role == GROUNDING_ROLE:
            assert isinstance(state, Mapping)
            self.reviews.append(deepcopy(dict(state)))
            self.review_requested.set()
            await asyncio.to_thread(self.review_released.wait)
        return await super().complete(role, state, instructions, schema)

    async def aclose(self) -> None:
        self.review_released.set()
        await super().aclose()


def full_snapshot(client: TestClient, identity: str) -> dict[str, Any]:
    response = client.get(f"/v1/events/{identity}/snapshot?view=full", headers=AUTH)
    response.raise_for_status()
    snapshot: dict[str, Any] = response.json()
    return snapshot


def await_snapshot(
    client: TestClient,
    identity: str,
    clock: ReplayClock,
    predicate: Callable[[dict[str, Any]], bool],
    *,
    advance: bool = False,
) -> dict[str, Any]:
    deadline = monotonic() + 8
    current = full_snapshot(client, identity)
    while monotonic() < deadline:
        if predicate(current):
            return current
        client.post("/v1/session/heartbeat", headers=AUTH).raise_for_status()
        if advance:
            clock.advance(0.5)
        sleep(0.01)
        current = full_snapshot(client, identity)
    pytest.fail(f"Public scenario did not settle: {current['m']}, {current['outcome']}")


@pytest.mark.parametrize("outcome,value", [("success", 80.0), ("failure", 20.0)])
def test_twenty_person_scenario_requires_grounding_and_preserves_public_outcome(
    tmp_path: Path, outcome: str, value: float
) -> None:
    catalog = scenario_catalog(tmp_path, f"crowd-{outcome}")
    template_id = json.loads(catalog.read_text(encoding="utf-8"))["events"][0]["template_id"]
    clock = ReplayClock()
    models = ObservedScenarioModels(f"crowd-{outcome}")
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=catalog,
            providers=AIProviders(models, models, "fixture"),
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        try:
            admitted = client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": template_id, "request_id": "enter-crowd"},
            )
            admitted.raise_for_status()
            identity = admitted.json()["event_id"]
            original = full_snapshot(client, identity)
            assert len(original["npcs"]) == 20
            assert models.review_requested.wait(timeout=3)
            waiting = full_snapshot(client, identity)
            assert waiting["m"]["pending"]
            assert waiting["m"]["value"] == original["m"]["value"]
            assert waiting["outcome"] == "challenge"
            models.review_released.set()
            initial = await_snapshot(
                client, identity, clock, lambda state: not state["m"]["pending"]
            )
            assert initial["m"]["value"] == 50.0
            intervention = client.post(
                f"/v1/events/{identity}/interventions",
                headers=AUTH,
                json={
                    "text": "请从庭院物资点给公共长椅送来一个休息座位，人物自行决定是否使用。",
                    "request_id": "deliver-seat",
                },
            )
            intervention.raise_for_status()
            settled = await_snapshot(
                client,
                identity,
                clock,
                lambda state: (
                    state["outcome"] == outcome
                    and any(row["status"] == "completed" for row in state["interventions"])
                ),
                advance=True,
            )
            assert settled["m"]["value"] == value
            assert not settled["m"]["pending"]
            assert settled["m"]["reason"] == PRIVATE_REASON
            assert len(settled["npcs"]) == 20
            roster = {npc["id"] for npc in original["npcs"]}
            assert {npc["id"] for npc in settled["npcs"]} == roster
            for review in models.reviews:
                assert set(review["canonical_input"]["scoring_npc_ids"]) == roster
                assert set(review["draft"]) == {"reason", "evidence_ids", "covered_npc_ids"}
                assert "m" not in review["canonical_input"]
            calls = client.get("/v1/usage", headers=AUTH).json()["calls"]
            assert any(call["role"] == GROUNDING_ROLE and call["adopted"] for call in calls)
            limited = client.get(
                f"/v1/events/{identity}/snapshot?view=limited", headers=AUTH
            ).json()
            assert PRIVATE_REASON not in json.dumps(limited, ensure_ascii=False)
            assert all("memories" not in npc for npc in limited["npcs"])
            if outcome == "failure":
                assert settled["archive"]["cause"] == "ordinary_failure"
                assert settled["archive"]["reason"] == PRIVATE_REASON
                assert settled["archive"]["evidence_ids"]
                for npc in settled["npcs"]:
                    before = next(row for row in original["npcs"] if row["id"] == npc["id"])
                    assert {m["id"] for m in before["memories"]} <= {
                        m["id"] for m in npc["memories"]
                    }
                reopened = client.post(
                    "/v1/events",
                    headers=AUTH,
                    json={"template_id": template_id, "request_id": "reenter-archive"},
                )
                reopened.raise_for_status()
                assert reopened.json()["event_id"] == identity
                rejected = client.post(
                    f"/v1/events/{identity}/interventions",
                    headers=AUTH,
                    json={"text": "请再送来一个座位。", "request_id": "archived-seat"},
                )
                assert rejected.status_code == 409
                clock.advance(30)
                retained = full_snapshot(client, identity)
                assert retained["simulation_time_ms"] == settled["simulation_time_ms"]
                assert retained["archive"] == settled["archive"]
            else:
                followup = client.post(
                    f"/v1/events/{identity}/interventions",
                    headers=AUTH,
                    json={"text": "请再送来一个座位。", "request_id": "successful-seat"},
                )
                followup.raise_for_status()
                assert full_snapshot(client, identity)["outcome"] == "success"
        finally:
            models.review_released.set()
