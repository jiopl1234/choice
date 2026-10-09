"""Combined mechanisms are observed through the public session authority."""

import json
from pathlib import Path

import httpx
from choice.app import create_app
from fastapi.testclient import TestClient
from test_life import AUTH, TOKEN, LifeModels, ManualClock, wait_snapshot, weather_scene
from test_social import AUTH as SOCIAL_AUTH
from test_social import TOKEN as SOCIAL_TOKEN
from test_social import (
    SocialModels,
    enter_social,
    invitation_step,
    post_opportunity,
    snapshot_until,
    social_scene,
)


class DeliveryAndWeather(LifeModels):
    async def completion(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        if role != "administrator":
            return await super().completion(request)
        state = json.loads(body["messages"][1]["content"])
        assert body["response_format"]["json_schema"]["strict"] is True
        identity = state["request"]["event_id"]
        payload = {
            "status": "accepted",
            "reason": "分别安排有来源的茶和渐变天气。",
            "alternative": "",
            "steps": [
                {
                    "kind": "delivery",
                    "source_id": f"{identity}:store",
                    "destination_id": f"{identity}:bench",
                    "item_kind": "tea",
                    "quantity": 1,
                },
                {
                    "kind": "transition_weather",
                    "source_id": f"{identity}:local-weather",
                    "profile_id": f"{identity}:clouds",
                },
            ],
        }
        return httpx.Response(
            200,
            json={
                "model": "mixed-completion",
                "usage": {"total_tokens": 30},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(payload, ensure_ascii=False)},
                    }
                ],
            },
        )


async def test_mixed_plan_completes_only_after_every_real_step_has_finished(tmp_path: Path) -> None:
    clock, models = ManualClock(), DeliveryAndWeather()
    app = create_app(
        db_path=tmp_path / "mixed.sqlite3",
        session_token=TOKEN,
        template_path=weather_scene(tmp_path),
        clock=clock,
        providers=models.providers(),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=3600,
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://localhost", headers=AUTH
        ) as client:
            created = await client.post(
                "/v1/events",
                json={"template_id": "sheltered-courtyard", "request_id": "enter"},
            )
            assert created.status_code == 201, created.text
            identity = created.json()["event_id"]
            await wait_snapshot(client, identity, lambda row: not row["m"]["pending"])
            response = await client.post(
                f"/v1/events/{identity}/interventions",
                json={"text": "送一份茶，并安排云层逐渐变化。", "request_id": "two-processes"},
            )
            assert response.status_code == 202
            await wait_snapshot(
                client,
                identity,
                lambda row: (
                    row["interventions"][0]["status"] == "executing" and not row["m"]["pending"]
                ),
            )
            clock.advance(3)
            halfway = await wait_snapshot(
                client,
                identity,
                lambda row: (
                    row["deliveries"][0]["status"] == "delivered" and not row["m"]["pending"]
                ),
            )
            assert halfway["life"]["transition"]["status"] == "active"
            assert halfway["interventions"][0]["completed_steps"] == 1
            assert halfway["interventions"][0]["status"] == "executing"
            clock.advance(4)
            completed = await wait_snapshot(
                client,
                identity,
                lambda row: (
                    row["life"]["transition"]["status"] == "completed" and not row["m"]["pending"]
                ),
            )
            assert completed["interventions"][0]["completed_steps"] == 2
            assert completed["interventions"][0]["status"] == "completed"
            assert len(completed["deliveries"]) == 1


def test_published_opportunity_remains_cancellable_after_its_notice_step_completes(
    tmp_path: Path,
) -> None:
    clock = ManualClock()
    models = SocialModels(
        lambda state, options: "wait", lambda identity: [invitation_step(identity)]
    )
    with TestClient(
        create_app(
            db_path=tmp_path / "cancellable.sqlite3",
            session_token=SOCIAL_TOKEN,
            template_path=social_scene(tmp_path),
            clock=clock,
            providers=models.providers(),
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        identity = enter_social(client)
        executing = post_opportunity(client, identity)
        assert executing["interventions"][0]["can_cancel"] is True
        clock.advance(4)
        published = snapshot_until(
            client,
            identity,
            lambda row: row["interventions"][0]["status"] == "completed",
        )
        assert published["social"]["invitations"][0]["status"] == "open"
        assert published["interventions"][0]["can_cancel"] is True
        cancelled = client.post(
            f"/v1/events/{identity}/interventions/opportunity/cancel",
            headers=SOCIAL_AUTH,
            json={"request_id": "cancel-published"},
        )
        assert cancelled.status_code == 200
        assert cancelled.json()["can_cancel"] is False
        withdrawing = client.get(
            f"/v1/events/{identity}/snapshot?view=limited", headers=SOCIAL_AUTH
        ).json()
        assert withdrawing["interventions"][0]["can_cancel"] is False
        assert withdrawing["social"]["invitations"][0]["status"] == "open"
        clock.advance(4)
        retracted = snapshot_until(
            client,
            identity,
            lambda row: row["interventions"][0]["status"] == "cancelled",
        )
        assert "已送达" in retracted["interventions"][0]["message"]
        assert "运输" not in retracted["interventions"][0]["message"]
