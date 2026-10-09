"""Reproduce the v1 fixture through the exported old application's public HTTP API.

Export commit 1eba39b before running. This file never writes an event or table;
all fixture world content is created by that old application's ordinary APIs.
"""

from __future__ import annotations

import argparse
import asyncio
import hashlib
import json
import sys
import threading
import time
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

BASELINE = "1eba39b0e6a50de41df10fc6ce26f201f0ad2a6d"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, required=True)
    parser.add_argument("--destination", type=Path, required=True)
    arguments = parser.parse_args()
    if arguments.destination.exists():
        parser.error("The destination already exists; fixture generation never overwrites a save.")
    source = arguments.source.resolve()
    sys.path.insert(0, str(source / "backend"))
    from choice.ai import (
        AIProviders,
        FailureCode,
        ModelFailure,
        ModelResult,
        ScriptedDecisionProvider,
        ScriptedLLMProvider,
    )
    from choice.ai.types import State
    from choice.app import create_app
    from fastapi.testclient import TestClient

    class LegacyModels:
        def __init__(self) -> None:
            self.scores: dict[str, float] = {}
            self.ready = threading.Event()

        async def choose(
            self, state: State, question: str, options: Sequence[str]
        ) -> ModelResult[str]:
            return await ScriptedDecisionProvider(["wait"]).choose(state, question, options)

        async def complete(
            self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
        ) -> ModelResult[dict[str, Any]]:
            if role != "goodwill_judge" or not isinstance(state, Mapping):
                return ModelResult(
                    None,
                    "legacy-fixture",
                    "legacy-v1",
                    failure=ModelFailure(FailureCode.UNCONFIGURED, "旧版本样本未安排此角色响应。"),
                )
            event_id = str(state["event_id"])
            if event_id not in self.scores and not await asyncio.to_thread(self.ready.wait, 5):
                raise RuntimeError("Fixture judge was not released by the public entry response")
            evidence = [item["id"] for item in state["evidence"]]
            for member in state["members"]:
                evidence.extend(item["id"] for item in member["memories"])
            payload = {
                "value": self.scores[event_id],
                "reason": "旧版本离线档案样本：保留当时人物的实际经历与显式评价。",
                "evidence_ids": list(dict.fromkeys(evidence)),
                "covered_npc_ids": state["scoring_npc_ids"],
            }
            return await ScriptedLLMProvider([payload]).complete(role, state, instructions, schema)

        async def aclose(self) -> None:
            pass

    destination: Path = arguments.destination.resolve()
    destination.parent.mkdir(parents=True, exist_ok=True)
    models = LegacyModels()
    token = "legacy-fixture-local-token"
    app = create_app(
        db_path=destination,
        session_token=token,
        providers=AIProviders(models, models, "fixture"),
        tick_interval_seconds=0.01,
    )
    records: list[dict[str, Any]] = []
    with TestClient(app, headers={"Authorization": f"Bearer {token}"}) as client:
        catalog = client.get("/v1/catalog").json()["events"]
        for index, (score, outcome) in enumerate([(50.0, "challenge"), (20.0, "failure")]):
            models.ready.clear()
            response = client.post(
                "/v1/events",
                json={
                    "template_id": catalog[index]["template_id"],
                    "request_id": f"legacy-{index}",
                },
            )
            response.raise_for_status()
            identity = response.json()["event_id"]
            models.scores[identity] = score
            models.ready.set()
            deadline = time.monotonic() + 5
            while True:
                snapshot = client.get(f"/v1/events/{identity}/snapshot?view=full").json()
                if snapshot["outcome"] == outcome and not snapshot["m"]["pending"]:
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError(
                        "Old public application failed to produce the fixture outcome"
                    )
                time.sleep(0.01)
            records.append({"event_id": identity, "template_id": catalog[index]["template_id"]})
        client.post(
            "/v1/session/pause", json={"paused": True, "request_id": "legacy-pause"}
        ).raise_for_status()
        snapshots = [
            client.get(f"/v1/events/{record['event_id']}/snapshot?view=full").json()
            for record in records
        ]
        assert snapshots[0]["outcome"] == "challenge"
        assert snapshots[1]["outcome"] == "failure" and snapshots[1]["archive"] is not None
        assert all(all(npc["memories"] for npc in snapshot["npcs"]) for snapshot in snapshots)
        assert client.post("/v1/session/shutdown").json() == {"saved": True}
    manifest = {
        "source_commit": BASELINE,
        "database_sha256": hashlib.sha256(destination.read_bytes()).hexdigest(),
        "fixture_mode": "public_http_with_explicit_external_model_fixtures",
        "has_live_model_calls": False,
        "model_provenance_limit": "旧格式无提示/评价版本字段，迁移必须记为未知，不能补造。",
        "snapshots_before_shutdown": snapshots,
    }
    destination.with_suffix(".json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    print(
        json.dumps(
            {"fixture": str(destination), "events": len(snapshots), "source_commit": BASELINE}
        )
    )


if __name__ == "__main__":
    main()
