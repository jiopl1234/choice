"""Sent calls remain visible in the technical ledger after cooperative cancellation."""

import asyncio
import json
from pathlib import Path
from threading import Event
from time import monotonic, sleep

import httpx
from choice.ai import AIProviders, LLMProvider, ProviderConfig, UnconfiguredDecisionProvider
from choice.app import create_app
from fastapi.testclient import TestClient

TOKEN = "cancelled-accounting-session"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def test_pausing_a_sent_call_preserves_unknown_usage_after_reopen(tmp_path: Path) -> None:
    sent = Event()

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        if role != "administrator":
            return httpx.Response(503)
        sent.set()
        await asyncio.Event().wait()
        raise AssertionError("The paused call must be cancelled, not completed.")

    provider = LLMProvider(
        ProviderConfig(
            api_key="cancel-test-key",
            base_url="https://cancel.invalid/v1",
            model="cancel-test-model",
            max_attempts=1,
        ),
        transport=httpx.MockTransport(respond),
    )
    database = tmp_path / "world.sqlite3"
    with TestClient(
        create_app(
            db_path=database,
            session_token=TOKEN,
            clock=lambda: 0.0,
            tick_interval_seconds=0.005,
            providers=AIProviders(UnconfiguredDecisionProvider(), provider, "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "enter"},
        ).json()
        event_id = event["event_id"]
        assert (
            client.post(
                f"/v1/events/{event_id}/interventions",
                headers=AUTH,
                json={"request_id": "bring-tea", "text": "请给公共长椅配送茶水。"},
            ).status_code
            == 202
        )
        assert sent.wait(2)
        assert (
            client.post(
                "/v1/session/pause", headers=AUTH, json={"request_id": "pause", "paused": True}
            ).status_code
            == 200
        )
        deadline = monotonic() + 2
        calls = []
        while monotonic() < deadline:
            calls = [
                call
                for call in client.get("/v1/usage", headers=AUTH).json()["calls"]
                if call["role"] == "administrator"
            ]
            if calls and calls[0]["adopted"] is False:
                break
            sleep(0.005)
        assert len(calls) == 1, "A sent but cancelled call must not disappear from usage."
        call = calls[0]
        assert call["event_id"] == event_id and call["requests"] == 1
        assert call["total_tokens"] is None and call["reported_tokens"] is None
        assert call["estimated_tokens"] > 0 and call["unknown_usage_requests"] == 1
        assert call["adopted"] is False and call["discarded"] == "cancelled"
        paused = client.get(f"/v1/events/{event_id}/snapshot", headers=AUTH).json()
        assert paused["paused"] and paused["deliveries"] == []
        assert paused["supply_sources"] == event["supply_sources"]

    with TestClient(create_app(db_path=database, session_token=TOKEN)) as reopened:
        restored = reopened.get("/v1/usage", headers=AUTH).json()["calls"]
        assert next(row for row in restored if row["call_id"] == call["call_id"]) == call
