"""Provider access failures through the same public four-event game session."""

from collections import Counter
from dataclasses import replace
from pathlib import Path
from time import monotonic, sleep

import httpx
import httpx2
from choice.app import create_app
from choice.capacity_probe import OfflineModels
from fastapi.testclient import TestClient


class DeniedModels(OfflineModels):
    def __init__(self):
        super().__init__()
        self.sent = Counter()

    async def decision(self, request):
        self.sent["jev"] += 1
        return httpx2.Response(451)

    async def completion(self, request):
        self.sent["llm"] += 1
        return httpx.Response(451)


def test_four_events_keep_pending_m_and_save_when_providers_deny_access(tmp_path: Path):
    token = "rejection-test-local-token"
    auth = {"Authorization": f"Bearer {token}"}
    models = DeniedModels()
    database = tmp_path / "provider-rejection.sqlite3"
    providers = replace(models.providers(), goodwill_profile="source_reviewed")
    with TestClient(
        create_app(
            db_path=database, session_token=token, providers=providers, tick_interval_seconds=0.01
        )
    ) as client:
        client.post(
            "/v1/session/pause",
            headers=auth,
            json={"paused": True, "request_id": "prepare"},
        ).raise_for_status()
        initial = [
            client.post(
                "/v1/events",
                headers=auth,
                json={"template_id": template, "request_id": f"enter-{index}"},
            ).json()
            for index, template in enumerate(
                (
                    "street-tea-break",
                    "ordinary-afternoon",
                    "neighborhood-reading",
                    "park-evening",
                )
            )
        ]
        identities = {event["event_id"] for event in initial}
        client.post(
            "/v1/focus",
            headers=auth,
            json={"event_id": initial[0]["event_id"], "request_id": "focus"},
        ).raise_for_status()
        client.post(
            "/v1/session/pause",
            headers=auth,
            json={"paused": False, "request_id": "start"},
        ).raise_for_status()
        deadline = monotonic() + 5
        calls = []
        while monotonic() < deadline:
            calls = client.get("/v1/usage", headers=auth).json()["calls"]
            decisions = [c for c in calls if c["role"] == "npc_decision"]
            evaluated = {c["event_id"] for c in calls if c["role"].startswith("goodwill_judge")}
            if len(decisions) >= 33 and evaluated:
                break
            sleep(0.01)
        assert {c["event_id"] for c in decisions} == identities
        assert len(decisions) >= 33 and evaluated
        assert all(c["failure"] == "provider_error" and not c["adopted"] for c in calls)
        assert sum(c["requests"] for c in calls) == sum(models.sent.values())
        assert sum(c["unknown_usage_requests"] for c in calls) == sum(models.sent.values())
        assert all(1 <= models.sent[name] <= 4 for name in ("jev", "llm"))
        assert sum(c["requests"] == 0 for c in calls) >= 29
        for before in initial:
            state = client.get(
                f"/v1/events/{before['event_id']}/snapshot?view=full",
                headers=auth,
            ).json()
            assert state["m"]["value"] == before["m"]["value"]
            assert state["m"]["pending"] and state["outcome"] == "challenge"
            assert state["fact_version"] == 0 and not state["dialogue"]
        client.post(
            "/v1/session/pause",
            headers=auth,
            json={"paused": True, "request_id": "finish"},
        ).raise_for_status()
        assert client.post("/v1/session/shutdown", headers=auth).json() == {"saved": True}

    with TestClient(
        create_app(
            db_path=database,
            session_token=token,
            providers=replace(DeniedModels().providers(), goodwill_profile="source_reviewed"),
        )
    ) as client:
        for before in initial:
            state = client.get(
                f"/v1/events/{before['event_id']}/snapshot?view=full",
                headers=auth,
            ).json()
            assert state["paused"] and state["outcome"] == "challenge"
            assert state["m"]["pending"] and state["m"]["value"] == before["m"]["value"]
            assert state["fact_version"] == 0 and not state["dialogue"]
