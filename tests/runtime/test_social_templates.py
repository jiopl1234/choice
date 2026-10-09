"""The shipped social templates share one observed, voluntary governance flow."""

import math
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from choice.app import create_app
from fastapi.testclient import TestClient
from test_social import AUTH, TOKEN, ManualClock, SocialModels, discussion_step, snapshot_until


@pytest.mark.parametrize(
    ("template_id", "owner", "cast_size", "capacity"),
    [("social-courtyard", "lin", 3, 1), ("social-reading-room", "person-01", 6, 4)],
)
def test_shipped_social_templates_reuse_observed_votes_and_owner_authorization(
    tmp_path: Path, template_id: str, owner: str, cast_size: int, capacity: int
) -> None:
    clock = ManualClock()

    def decide(state: dict[str, Any], options: list[str]) -> str:
        if state["npc_id"].endswith(":" + owner):
            proposal = next(
                (
                    code
                    for code in options
                    if code.startswith("propose_rule:") and code.endswith(":5000")
                ),
                None,
            )
            if proposal:
                return proposal
            authorization = next(
                (code for code in options if code.startswith("authorize_rule:")), None
            )
            if authorization:
                return authorization
        for prefix in ("vote_rule:", "request_seat:", "continue_queue:", "continue_seat:"):
            choice = next((code for code in options if code.startswith(prefix)), None)
            if choice:
                return choice
        bench = f"{state['event_id']}:bench"
        if "use:" + bench in options:
            return "wait"
        for suffix in ("bench", "common-table", "shared-table", "entry-table"):
            destination = f"move:{state['event_id']}:{suffix}"
            if destination in options:
                return destination
        return "wait"

    models = SocialModels(decide, lambda identity: [discussion_step(identity)])
    with TestClient(
        create_app(
            db_path=tmp_path / "social-template.sqlite3",
            session_token=TOKEN,
            providers=models.providers(max_requests_per_window=1000),
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        response = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": template_id, "request_id": "default-social-template"},
        )
        assert response.status_code == 201
        event_id = response.json()["event_id"]

        def progress_until(predicate: Callable[[dict[str, Any]], bool]) -> dict[str, Any]:
            for _ in range(80):
                state = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
                if predicate(state):
                    return dict(state)
                clock.advance(0.5)
                time.sleep(0.02)
            return snapshot_until(client, event_id, predicate)

        def assembled(state: dict[str, Any]) -> bool:
            bench = next(prop for prop in state["props"] if prop["id"].endswith(":bench"))
            return all(
                math.hypot(npc["x"] - bench["x"], npc["y"] - bench["y"]) <= 70
                for npc in state["npcs"]
            )

        waiting = progress_until(assembled)
        assert len(waiting["npcs"]) == cast_size
        posted = client.post(
            f"/v1/events/{event_id}/interventions",
            headers=AUTH,
            json={
                "request_id": "open-real-discussion",
                "text": "请从物资间送来公告，邀请大家讨论长椅轮换。",
            },
        )
        assert posted.status_code == 202
        nominated = progress_until(lambda value: len(value["social"]["proposals"]) == 1)
        assert nominated["social"]["rules"] == []
        voted = progress_until(lambda value: len(value["social"]["ballots"]) == cast_size)
        assert voted["social"]["rules"] == []
        assert {ballot["choice"] for ballot in voted["social"]["ballots"]} == {"support"}
        authorized = progress_until(lambda value: len(value["social"]["rules"]) == 1)
        rule = authorized["social"]["rules"][0]
        assert rule["authorized_by"] == f"{event_id}:{owner}"
        assert rule["turn_ms"] == 5000
        authorization = next(
            fact for fact in authorized["facts"] if fact["id"] == rule["authorization_fact_id"]
        )
        assert authorization["source"] == rule["authorized_by"]
        allocated = progress_until(
            lambda value: (
                sum(
                    claim["status"] in {"using", "queued"}
                    for claim in value["social"]["resource_use"]
                )
                == cast_size
            )
        )
        active = [
            claim
            for claim in allocated["social"]["resource_use"]
            if claim["status"] in {"using", "queued"}
        ]
        assert sum(claim["status"] == "using" for claim in active) == capacity
        assert sum(claim["status"] == "queued" for claim in active) == cast_size - capacity
        bench = next(prop for prop in allocated["props"] if prop["id"].endswith(":bench"))
        assert len(bench["occupants"]) == capacity
