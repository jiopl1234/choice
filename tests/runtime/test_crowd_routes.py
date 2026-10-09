"""Every person in the shipped twenty-person scene can choose a reachable activity."""

import time
from pathlib import Path
from typing import Any

from choice.app import create_app
from fastapi.testclient import TestClient
from test_social import AUTH, TOKEN, SocialModels


def test_every_crowd_npc_has_a_real_observable_destination_or_nearby_activity(
    tmp_path: Path,
) -> None:
    opportunities: dict[str, list[str]] = {}

    def decide(state: dict[str, Any], options: list[str]) -> str:
        opportunities.setdefault(state["npc_id"], list(options))
        return "wait"

    models = SocialModels(decide, lambda _: [])
    with TestClient(
        create_app(
            db_path=tmp_path / "crowd.sqlite3",
            session_token=TOKEN,
            providers=models.providers(),
            tick_interval_seconds=0.01,
        )
    ) as client:
        entered = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "street-tea-break", "request_id": "whole-cast"},
        )
        assert entered.status_code == 201
        people = {npc["id"] for npc in entered.json()["npcs"]}
        deadline = time.monotonic() + 5
        while set(opportunities) != people and time.monotonic() < deadline:
            time.sleep(0.01)
        assert len(people) == 20 and set(opportunities) == people
        stranded = [
            identity
            for identity, options in opportunities.items()
            if not any(code.startswith(("move:", "use:", "talk:", "drink:")) for code in options)
        ]
        assert stranded == [], "A person must not be confined to waiting by inaccessible scenery"
