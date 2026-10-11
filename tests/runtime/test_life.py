"""Life systems are accepted through the player's real HTTP session."""

import asyncio
import copy
import json
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from time import perf_counter
from typing import Any

import httpx
import httpx2
import pytest
from choice.ai import AIProviders, JevDecisionProvider, LLMProvider, ProviderConfig
from choice.ai.types import State
from choice.app import create_app
from choice.templates import load_templates
from fastapi.testclient import TestClient
from test_social import AUTH as SOCIAL_AUTH
from test_social import TOKEN as SOCIAL_TOKEN
from test_social import (
    SocialModels,
    discussion_step,
    enter_social,
    post_opportunity,
    snapshot_until,
    social_scene,
)

from tests.support.grounding_fixture import grounded_payload

TOKEN = "life-fixture-local-credential"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class ManualClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def weather_scene(tmp_path: Path) -> Path:
    scene = load_templates()["ordinary-afternoon"].model_dump(mode="json")
    scene["template_id"] = "sheltered-courtyard"
    scene["npcs"] = scene["npcs"][:2]
    scene["npcs"][0].update(x=610.0, y=380.0)
    scene["npcs"][1].update(x=80.0, y=100.0)
    scene["modules"].append(
        {"name": "weather", "version": "1", "dependencies": ["movement", "facilities"]}
    )
    scene["capabilities"].append("transition_weather")
    scene["life"] = {
        "weather": {
            "initial": {
                "kind": "clear",
                "cloud": 0.1,
                "rain": 0.0,
                "warmth": 0.6,
                "source_id": "local-weather",
            },
            "zones": [
                {
                    "id": "closed-room",
                    "min_x": 0.0,
                    "min_y": 0.0,
                    "max_x": 200.0,
                    "max_y": 220.0,
                    "exposure": "indoor",
                    "sky_visible": False,
                },
                {
                    "id": "bench-roof",
                    "min_x": 350.0,
                    "min_y": 300.0,
                    "max_x": 520.0,
                    "max_y": 460.0,
                    "exposure": "roofed",
                    "sky_visible": True,
                },
            ],
            "shelters": [{"facility_id": "bench", "zone_id": "bench-roof"}],
            "sources": [
                {
                    "id": "local-weather",
                    "name": "本地云层系统",
                    "kind": "local_weather_system",
                    "allowed_profile_ids": ["clouds"],
                }
            ],
            "profiles": [
                {
                    "id": "clouds",
                    "from_kind": "clear",
                    "to_kind": "cloudy",
                    "precursor_ms": 1000,
                    "duration_ms": 6000,
                    "target_cloud": 0.8,
                    "target_rain": 0.0,
                    "target_warmth": 0.55,
                }
            ],
        }
    }
    path = tmp_path / "weather-scene.json"
    path.write_text(json.dumps({"events": [scene]}, ensure_ascii=False), encoding="utf-8")
    return path


def needs_scene(tmp_path: Path) -> Path:
    path = weather_scene(tmp_path)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    scene = catalog["events"][0]
    scene["template_id"] = "rest-courtyard"
    for npc in scene["npcs"]:
        npc.update(x=430.0, y=380.0, needs={"thirst": 60.0, "fatigue": 80.0, "comfort": 40.0})
    next(prop for prop in scene["props"] if prop["id"] == "bench")["capacity"] = 1
    scene["modules"].append(
        {
            "name": "needs",
            "version": "1",
            "dependencies": ["movement", "facilities", "conversation"],
        }
    )
    scene["capabilities"].append("rest")
    scene["life"]["needs"] = {
        "enabled": ["thirst", "fatigue", "comfort"],
        "idle": {
            "thirst_per_minute": 6.0,
            "fatigue_per_minute": 0.0,
            "comfort_per_minute": 0.0,
        },
        "rest_profiles": [
            {
                "id": "short-rest",
                "facility_ids": ["bench"],
                "duration_ms": 60000,
                "fatigue_recovery_per_minute": 30.0,
                "comfort_recovery_per_minute": 6.0,
            }
        ],
    }
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    return path


def drinks_scene(tmp_path: Path) -> Path:
    path = needs_scene(tmp_path)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    scene = catalog["events"][0]
    scene["template_id"] = "drinks-courtyard"
    for npc in scene["npcs"]:
        npc.update(x=700.0, y=260.0)
    next(prop for prop in scene["props"] if prop["id"] == "tea")["inventory"] = {
        "water": 1,
        "tea": 2,
    }
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    return path


def garden_scene(tmp_path: Path, *, water: int = 2, tools: int = 1) -> Path:
    path = weather_scene(tmp_path)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    scene = catalog["events"][0]
    scene["template_id"] = "garden-courtyard"
    scene["npcs"][0].update(x=220.0, y=200.0)
    scene["npcs"][1].update(x=800.0, y=500.0)
    next(prop for prop in scene["props"] if prop["id"] == "flowerbed").update(
        capacity=1,
        inventory={"water": water, "watering_can": tools},
    )
    scene["modules"].append(
        {"name": "ecology", "version": "1", "dependencies": ["movement", "facilities", "delivery"]}
    )
    scene["capabilities"].append("water_plant")
    scene["life"]["ecology"] = {
        "plants": [
            {
                "id": "community-flowers",
                "facility_id": "flowerbed",
                "initial_moisture": 20.0,
                "water_loss_per_minute": 2.0,
                "rain_gain_per_minute": 3.0,
                "moisture_gain_per_water_unit": 40.0,
                "care_duration_ms": 60000,
                "seasonal_loss_multipliers": {"春": 1.0, "夏": 1.5, "秋": 2.0, "冬": 0.5},
            }
        ]
    }
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    return path


class LifeModels:
    """Deterministic policies delivered through the real providers' HTTP boundaries."""

    def __init__(self) -> None:
        self.decisions: list[dict[str, Any]] = []
        self.move_outside = False

    async def choose(self, state: State, question: str, options: Sequence[str]) -> str:
        assert isinstance(state, Mapping)
        self.decisions.append(copy.deepcopy(dict(state)))
        assert question.strip()
        choice = "wait"
        destination = f"move:{state['event_id']}:bench"
        if self.move_outside and str(state["npc_id"]).endswith(":lin") and destination in options:
            choice = destination
        assert choice in options
        return choice

    async def decision(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        state = body["state"]
        question = body["questions"]["decision"]
        options = list(question["criteria"])
        choice = await self.choose(state, question["instructions"], options)
        assert choice in options
        return httpx2.Response(
            200,
            json={
                "model": "life-decision",
                "usage": {"input_tokens": 10, "output_tokens": 1},
                "answers": {
                    "decision": {
                        "type": "choice",
                        "choice": choice,
                        "confidence": 1.0,
                        "probabilities": {item: float(item == choice) for item in options},
                    }
                },
            },
        )

    async def completion(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        assert isinstance(state, Mapping)
        assert body["response_format"]["json_schema"]["strict"] is True
        payload: dict[str, Any]
        if role == "administrator":
            identity = state["request"]["event_id"]
            payload = {
                "status": "accepted",
                "reason": "安排已有本地云层系统带来的普通渐变。",
                "alternative": "",
                "steps": [
                    {
                        "kind": "transition_weather",
                        "source_id": f"{identity}:local-weather",
                        "profile_id": f"{identity}:clouds",
                    }
                ],
            }
        elif role == "goodwill_judge":
            payload = {
                "value": 56.0,
                "reason": "邻居仍有各自的目标，也愿意相互了解。",
                "evidence_ids": [state["evidence"][0]["id"]],
                "covered_npc_ids": state["scoring_npc_ids"],
            }
        elif role == "goodwill_grounding":
            payload = grounded_payload(state)
        else:
            return httpx.Response(
                503,
                json={"error": {"message": "未安排其他模型角色响应。"}},
            )
        return httpx.Response(
            200,
            json={
                "model": "life-completion",
                "usage": {"prompt_tokens": 20, "completion_tokens": 10, "total_tokens": 30},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(payload, ensure_ascii=False)},
                    }
                ],
            },
        )

    def providers(self) -> AIProviders:
        return AIProviders(
            JevDecisionProvider(
                ProviderConfig(
                    "offline-key",
                    "https://life.invalid/v1",
                    "life-decision",
                    max_attempts=1,
                    max_tokens_per_window=2_000_000,
                    max_context_bytes=256_000,
                ),
                transport=httpx2.MockTransport(self.decision),
            ),
            LLMProvider(
                ProviderConfig(
                    "offline-key",
                    "https://life.invalid/v1",
                    "life-completion",
                    max_attempts=1,
                    max_tokens_per_window=2_000_000,
                    max_context_bytes=256_000,
                ),
                transport=httpx.MockTransport(self.completion),
            ),
            "fixture",
        )


class RestModels(LifeModels):
    def __init__(self) -> None:
        super().__init__()
        self.requested: set[str] = set()

    async def choose(self, state: State, question: str, options: Sequence[str]) -> str:
        assert isinstance(state, Mapping)
        self.decisions.append(copy.deepcopy(dict(state)))
        assert question.strip()
        npc_id = str(state["npc_id"])
        continue_rest = next((code for code in options if code.startswith("continue_rest:")), None)
        request_rest = next((code for code in options if code.startswith("rest:")), None)
        choice = "wait"
        if continue_rest is not None:
            choice = continue_rest
        elif request_rest is not None and npc_id not in self.requested:
            self.requested.add(npc_id)
            choice = request_rest
        return choice


class DrinkModels(LifeModels):
    async def choose(
        self,
        state: State,
        question: str,
        options: Sequence[str],
    ) -> str:
        assert isinstance(state, Mapping) and question.strip()
        self.decisions.append(copy.deepcopy(dict(state)))
        choice = next((code for code in options if code.startswith("drink_water:")), "wait")
        return choice


class GardenModels(LifeModels):
    def __init__(self) -> None:
        super().__init__()
        self.requested = False
        self.stop = False

    async def choose(
        self,
        state: State,
        question: str,
        options: Sequence[str],
    ) -> str:
        assert isinstance(state, Mapping) and question.strip()
        self.decisions.append(copy.deepcopy(dict(state)))
        choice = "wait"
        if str(state["npc_id"]).endswith(":lin"):
            care = next((code for code in options if code.startswith("continue_care:")), None)
            request = next((code for code in options if code.startswith("water_plant:")), None)
            if care is not None:
                choice = care.replace("continue_care:", "stop_care:") if self.stop else care
            elif request is not None and not self.requested:
                self.requested = True
                choice = request
        assert choice in options
        return choice


class GatedGardenModels(GardenModels):
    def __init__(self) -> None:
        super().__init__()
        self.block_judge = False
        self.judge_started = asyncio.Event()
        self.release_judge = asyncio.Event()

    async def completion(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        if role == "goodwill_judge" and self.block_judge:
            self.judge_started.set()
            await self.release_judge.wait()
        return await super().completion(request)


async def wait_snapshot(
    client: httpx.AsyncClient, event_id: str, predicate: Callable[[dict[str, Any]], bool]
) -> dict[str, Any]:
    deadline = perf_counter() + 3.0
    snapshot: dict[str, Any] = {}
    while perf_counter() < deadline:
        response = await client.get(f"/v1/events/{event_id}/snapshot?view=full")
        assert response.status_code == 200, response.text
        snapshot = response.json()
        if predicate(snapshot):
            return snapshot
        await asyncio.sleep(0.005)
    raise AssertionError(f"Expected life state was not reached: {snapshot}")


async def test_weather_changes_gradually_and_only_visible_npcs_choose_a_shelter(
    tmp_path: Path,
) -> None:
    clock = ManualClock()
    models = LifeModels()
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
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
            entered = await client.post(
                "/v1/events",
                json={"template_id": "sheltered-courtyard", "request_id": "life-enter"},
            )
            assert entered.status_code == 201, entered.text
            event_id = entered.json()["event_id"]
            initial = await wait_snapshot(client, event_id, lambda row: not row["m"]["pending"])
            assert initial["life"]["weather"]["kind"] == "clear"
            requested = await client.post(
                f"/v1/events/{event_id}/interventions",
                json={"text": "安排本地云层逐渐变厚。", "request_id": "weather-transition"},
            )
            assert requested.status_code == 202, requested.text
            scheduled = await wait_snapshot(
                client,
                event_id,
                lambda row: row["life"]["transition"] is not None and not row["m"]["pending"],
            )
            assert scheduled["life"]["weather"]["cloud"] == 0.1
            clock.advance(1.0)
            await client.post("/v1/session/heartbeat")
            await wait_snapshot(
                client,
                event_id,
                lambda row: (
                    row["life"]["transition"]["status"] == "active" and not row["m"]["pending"]
                ),
            )
            clock.advance(3.0)
            await client.post("/v1/session/heartbeat")
            halfway = await wait_snapshot(client, event_id, lambda row: not row["m"]["pending"])
            assert 0.1 < halfway["life"]["weather"]["cloud"] < 0.8
            assert 0.55 < halfway["life"]["weather"]["warmth"] < 0.6
            assert halfway["npcs"][0]["x"] == 610.0
            models.move_outside = True
            clock.advance(2.0)
            await client.post("/v1/session/heartbeat")
            await wait_snapshot(
                client,
                event_id,
                lambda row: (
                    row["npcs"][0]["intent"] is not None
                    and row["npcs"][0]["intent"]["kind"] == "move"
                    and not row["m"]["pending"]
                ),
            )
            clock.advance(2.0)
            await client.post("/v1/session/heartbeat")
            sheltered = await wait_snapshot(
                client,
                event_id,
                lambda row: row["npcs"][0]["x"] == 430.0 and not row["m"]["pending"],
            )
            assert sheltered["life"]["weather"]["kind"] == "cloudy"
            outside = [row for row in models.decisions if row["npc_id"].endswith(":lin")]
            inside = [row for row in models.decisions if row["npc_id"].endswith(":chen")]
            assert any(row["life"]["weather"] is not None for row in outside)
            assert inside and all(row["life"]["weather"] is None for row in inside)
            assert all(row["npc_id"].endswith(":chen") for row in inside)


async def test_rest_recovers_only_one_actual_occupant_and_private_needs_follow_elapsed_time(
    tmp_path: Path,
) -> None:
    clock, models = ManualClock(), RestModels()
    app = create_app(
        db_path=tmp_path / "rest.sqlite3",
        session_token=TOKEN,
        template_path=needs_scene(tmp_path),
        clock=clock,
        providers=models.providers(),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=3600,
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app),
            base_url="http://localhost",
            headers=AUTH,
        ) as client:
            response = await client.post(
                "/v1/events",
                json={"template_id": "rest-courtyard", "request_id": "rest-enter"},
            )
            assert response.status_code == 201, response.text
            event_id = response.json()["event_id"]
            started = await wait_snapshot(
                client,
                event_id,
                lambda row: len(row["life"]["rest_actions"]) == 1 and not row["m"]["pending"],
            )
            action = started["life"]["rest_actions"][0]
            resting_id = action["npc_id"]
            bench = next(prop for prop in started["props"] if prop["id"].endswith(":bench"))
            assert bench["occupants"] == [resting_id]
            assert all(npc["needs"]["fatigue"] == 80.0 for npc in started["npcs"])
            clock.advance(30.0)
            await client.post("/v1/session/heartbeat")
            halfway = await wait_snapshot(
                client,
                event_id,
                lambda row: (
                    row["life"]["rest_actions"][0]["elapsed_ms"] == 30000
                    and not row["m"]["pending"]
                ),
            )
            resting = next(npc for npc in halfway["npcs"] if npc["id"] == resting_id)
            waiting = next(npc for npc in halfway["npcs"] if npc["id"] != resting_id)
            assert resting["needs"] == {"thirst": 63.0, "fatigue": 65.0, "comfort": 43.0}
            assert waiting["needs"] == {"thirst": 63.0, "fatigue": 80.0, "comfort": 40.0}
            experiences = [fact for fact in halfway["facts"] if fact["kind"] == "need_experience"]
            assert experiences and all(not fact["public"] for fact in experiences)
            assert all(fact["witnesses"] == [resting_id] for fact in experiences)
            assert not set(waiting["known_fact_ids"]) & {fact["id"] for fact in experiences}
            clock.advance(30.0)
            await client.post("/v1/session/heartbeat")
            finished = await wait_snapshot(
                client,
                event_id,
                lambda row: (
                    row["life"]["rest_actions"][0]["status"] == "completed"
                    and not row["m"]["pending"]
                ),
            )
            ended = finished["life"]["rest_actions"][0]
            assert ended["started_at_ms"] == action["started_at_ms"]
            assert ended["elapsed_ms"] == ended["duration_ms"] == 60000
            bench = next(prop for prop in finished["props"] if prop["id"].endswith(":bench"))
            assert bench["occupants"] == []
            assert len(finished["life"]["rest_actions"]) == 1
            assert finished["m"]["value"] == 56.0


async def test_watering_and_needs_hold_during_judge_pause_and_offline_reopen(
    tmp_path: Path,
) -> None:
    clock, models = ManualClock(), GatedGardenModels()
    path = garden_scene(tmp_path)
    catalog: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    scene = catalog["events"][0]
    for npc in scene["npcs"]:
        npc["needs"] = {"thirst": 60.0, "fatigue": 80.0, "comfort": 40.0}
    scene["modules"].append(
        {
            "name": "needs",
            "version": "1",
            "dependencies": ["movement", "facilities", "conversation"],
        }
    )
    scene["capabilities"].append("rest")
    scene["life"]["needs"] = {
        "enabled": ["thirst", "fatigue", "comfort"],
        "rest_profiles": [
            {
                "id": "short-rest",
                "facility_ids": ["bench"],
                "duration_ms": 60000,
                "fatigue_recovery_per_minute": 30.0,
                "comfort_recovery_per_minute": 6.0,
            }
        ],
    }
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    database = tmp_path / "life-reopen.sqlite3"
    app = create_app(
        db_path=database,
        session_token=TOKEN,
        template_path=path,
        clock=clock,
        providers=models.providers(),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=7200,
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app),
            base_url="http://localhost",
            headers=AUTH,
        ) as client:
            response = await client.post(
                "/v1/events",
                json={"template_id": "garden-courtyard", "request_id": "enter"},
            )
            assert response.status_code == 201, response.text
            event_id = response.json()["event_id"]
            started = await wait_snapshot(
                client,
                event_id,
                lambda row: len(row["life"]["care_actions"]) == 1 and not row["m"]["pending"],
            )
            original = started["life"]["care_actions"][0]
            consumed = next(
                fact for fact in started["facts"] if fact["kind"] == "watering_water_consumed"
            )
            models.block_judge = True
            clock.advance(30.0)
            await client.post("/v1/session/heartbeat")
            await asyncio.wait_for(models.judge_started.wait(), timeout=3)
            halfway = await wait_snapshot(
                client,
                event_id,
                lambda row: (
                    row["life"]["care_actions"][0]["elapsed_ms"] == 30000 and row["m"]["pending"]
                ),
            )
            assert halfway["life"]["plants"][0]["moisture"] == 38.0
            assert halfway["npcs"][0]["needs"] != started["npcs"][0]["needs"]
            clock.advance(60.0)
            await client.post("/v1/session/heartbeat")
            held = await wait_snapshot(
                client,
                event_id,
                lambda row: row["simulation_time_ms"] == 90000,
            )
            action = held["life"]["care_actions"][0]
            assert action["elapsed_ms"] == 30000 and action["held_ms"] == 60000
            assert action["started_at_ms"] == original["started_at_ms"]
            assert held["life"]["plants"][0]["moisture"] == 38.0
            assert [npc["needs"] for npc in held["npcs"]] == [
                npc["needs"] for npc in halfway["npcs"]
            ]
            assert next(fact for fact in held["facts"] if fact["id"] == consumed["id"]) == consumed
            models.release_judge.set()
            await wait_snapshot(client, event_id, lambda row: not row["m"]["pending"])
            response = await client.post(
                "/v1/session/pause",
                json={"paused": True, "request_id": "pause-life"},
            )
            assert response.json() == {"paused": True}
            clock.advance(120.0)
            await client.post("/v1/session/heartbeat")
            paused = await wait_snapshot(client, event_id, lambda row: row["paused"])
            assert paused["simulation_time_ms"] == 90000
            assert paused["life"] == held["life"]
            assert [npc["needs"] for npc in paused["npcs"]] == [
                npc["needs"] for npc in held["npcs"]
            ]
            assert (await client.post("/v1/session/shutdown")).json() == {"saved": True}

    clock.advance(3600.0)
    reopened_models = GardenModels()
    reopened_models.requested = True
    reopened = create_app(
        db_path=database,
        session_token=TOKEN,
        template_path=path,
        clock=clock,
        providers=reopened_models.providers(),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=7200,
    )
    async with reopened.router.lifespan_context(reopened):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(reopened),
            base_url="http://localhost",
            headers=AUTH,
        ) as client:
            response = await client.post(
                "/v1/focus",
                json={"event_id": event_id, "request_id": "reopen-life"},
            )
            assert response.status_code == 200, response.text
            restored = await wait_snapshot(client, event_id, lambda row: row["paused"])
            assert restored["simulation_time_ms"] == 90000
            assert restored["life"] == paused["life"]
            assert [npc["needs"] for npc in restored["npcs"]] == [
                npc["needs"] for npc in paused["npcs"]
            ]
            assert (
                next(fact for fact in restored["facts"] if fact["id"] == consumed["id"]) == consumed
            )
            response = await client.post(
                "/v1/session/pause",
                json={"paused": False, "request_id": "resume-life"},
            )
            assert response.json() == {"paused": False}
            clock.advance(30.0)
            await client.post("/v1/session/heartbeat")
            finished = await wait_snapshot(
                client,
                event_id,
                lambda row: (
                    row["life"]["care_actions"][0]["status"] == "completed"
                    and not row["m"]["pending"]
                ),
            )
            action = finished["life"]["care_actions"][0]
            assert action["elapsed_ms"] == 60000 and action["held_ms"] == 60000
            assert action["started_at_ms"] == original["started_at_ms"]
            assert finished["life"]["plants"][0]["moisture"] == 56.0
            flowerbed = next(
                prop for prop in finished["props"] if prop["id"].endswith(":flowerbed")
            )
            assert flowerbed["inventory"] == {"water": 1, "watering_can": 1}
            assert flowerbed["occupants"] == []
            assert (
                len(
                    [
                        fact
                        for fact in finished["facts"]
                        if fact["kind"] == "watering_water_consumed"
                    ]
                )
                == 1
            )


def test_fifo_rest_recovers_only_until_expiry_and_queued_rest_starts_on_actual_grant(
    tmp_path: Path,
) -> None:
    clock = ManualClock()
    path = social_scene(tmp_path)
    catalog: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    scene = catalog["events"][0]
    for npc in scene["npcs"]:
        npc["needs"] = {"thirst": 60.0, "fatigue": 80.0, "comfort": 40.0}
    scene["modules"].append(
        {
            "name": "needs",
            "version": "1",
            "dependencies": ["movement", "facilities", "conversation"],
        }
    )
    scene["capabilities"].append("rest")
    scene["life"] = {
        "needs": {
            "enabled": ["thirst", "fatigue", "comfort"],
            "idle": {
                "thirst_per_minute": 0.0,
                "fatigue_per_minute": 0.0,
                "comfort_per_minute": 0.0,
            },
            "rest_profiles": [
                {
                    "id": "long-rest",
                    "facility_ids": ["bench"],
                    "duration_ms": 60000,
                    "fatigue_recovery_per_minute": 30.0,
                    "comfort_recovery_per_minute": 0.0,
                }
            ],
        }
    }
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    rest_enabled = False

    def decide(state: dict[str, Any], options: list[str]) -> str:
        seed = state["npc_id"].rsplit(":", 1)[1]
        if seed == "lin":
            proposal = next(
                (
                    code
                    for code in options
                    if code.startswith("propose_rule:") and code.endswith(":3000")
                ),
                None,
            )
            if proposal is not None:
                return proposal
            authorization = next(
                (code for code in options if code.startswith("authorize_rule:")), None
            )
            if authorization is not None:
                return authorization
        prefixes = ["vote_rule:"]
        if rest_enabled and seed in {"lin", "chen"}:
            prefixes.extend(["continue_rest:", "continue_queue:", "rest:"])
        return next(
            (code for prefix in prefixes for code in options if code.startswith(prefix)), "wait"
        )

    models = SocialModels(decide, lambda identity: [discussion_step(identity)])
    with TestClient(
        create_app(
            db_path=tmp_path / "fifo-rest.sqlite3",
            session_token=SOCIAL_TOKEN,
            template_path=path,
            clock=clock,
            providers=models.providers(),
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=3600,
        )
    ) as client:
        event_id = enter_social(client)
        post_opportunity(client, event_id)
        clock.advance(4.0)
        snapshot_until(
            client,
            event_id,
            lambda row: len(row["social"]["proposals"]) == 1 and not row["m"]["pending"],
        )
        clock.advance(5.0)
        snapshot_until(
            client,
            event_id,
            lambda row: len(row["social"]["ballots"]) == 3 and not row["m"]["pending"],
        )
        clock.advance(6.0)
        snapshot_until(
            client,
            event_id,
            lambda row: (
                row["social"]["discussions"][0]["status"] in {"awaiting_authorization", "active"}
                and not row["m"]["pending"]
            ),
        )
        clock.advance(2.0)
        authorized = snapshot_until(
            client,
            event_id,
            lambda row: len(row["social"]["rules"]) == 1 and not row["m"]["pending"],
        )
        assert authorized["social"]["rules"][0]["turn_ms"] == 3000
        rest_enabled = True
        clock.advance(2.0)
        allocated = snapshot_until(
            client,
            event_id,
            lambda row: (
                any(claim["status"] == "queued" for claim in row["social"]["resource_use"])
                and len(row["life"]["rest_actions"]) == 1
                and not row["m"]["pending"]
            ),
        )
        claim = next(
            claim for claim in allocated["social"]["resource_use"] if claim["status"] == "using"
        )
        queue = next(
            claim for claim in allocated["social"]["resource_use"] if claim["status"] == "queued"
        )
        assert claim["purpose"] == queue["purpose"] == "rest"
        first = allocated["life"]["rest_actions"][0]
        clock.advance(4.0)
        rotated = snapshot_until(
            client,
            event_id,
            lambda row: len(row["life"]["rest_actions"]) == 2 and not row["m"]["pending"],
        )
        old = next(
            action for action in rotated["life"]["rest_actions"] if action["id"] == first["id"]
        )
        granted = next(
            action for action in rotated["life"]["rest_actions"] if action["id"] != first["id"]
        )
        assert old["status"] == "interrupted" and old["elapsed_ms"] == 3000
        assert old["started_at_ms"] == first["started_at_ms"]
        assert old["ended_at_ms"] == claim["expires_at_ms"]
        assert granted["occupancy_claim_id"] == queue["id"] and granted["elapsed_ms"] == 0
        assert granted["started_at_ms"] == rotated["simulation_time_ms"]
        people = {npc["id"]: npc for npc in rotated["npcs"]}
        assert people[old["npc_id"]]["needs"]["fatigue"] == 78.5
        assert people[granted["npc_id"]]["needs"]["fatigue"] == 80.0
        assert any(
            row["id"] == claim["id"] and row["status"] == "expired"
            for row in rotated["social"]["resource_use"]
        )
        assert client.get(f"/v1/events/{event_id}/snapshot", headers=SOCIAL_AUTH).status_code == 200


@pytest.mark.parametrize("active", [False, True], ids=["not-started", "natural-source-started"])
async def test_cancel_weather_stops_only_a_process_that_has_not_started(
    tmp_path: Path,
    active: bool,
) -> None:
    clock, models = ManualClock(), LifeModels()
    app = create_app(
        db_path=tmp_path / "cancel-weather.sqlite3",
        session_token=TOKEN,
        template_path=weather_scene(tmp_path),
        clock=clock,
        providers=models.providers(),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=3600,
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app),
            base_url="http://localhost",
            headers=AUTH,
        ) as client:
            response = await client.post(
                "/v1/events",
                json={"template_id": "sheltered-courtyard", "request_id": "enter"},
            )
            event_id = response.json()["event_id"]
            await wait_snapshot(client, event_id, lambda row: not row["m"]["pending"])
            response = await client.post(
                f"/v1/events/{event_id}/interventions",
                json={"text": "安排本地云层逐渐变厚。", "request_id": "cloud-request"},
            )
            assert response.status_code == 202
            scheduled = await wait_snapshot(
                client,
                event_id,
                lambda row: row["life"]["transition"] is not None and not row["m"]["pending"],
            )
            if active:
                clock.advance(2.0)
                await client.post("/v1/session/heartbeat")
                scheduled = await wait_snapshot(
                    client,
                    event_id,
                    lambda row: (
                        row["life"]["transition"]["status"] == "active"
                        and row["life"]["transition"]["elapsed_ms"] == 1000
                        and not row["m"]["pending"]
                    ),
                )
            cancelled = await client.post(
                f"/v1/events/{event_id}/interventions/cloud-request/cancel",
                json={"request_id": "cancel-cloud-request"},
            )
            assert cancelled.status_code == 200, cancelled.text
            if active:
                assert "继续" in cancelled.json()["message"]
            clock.advance(10.0)
            await client.post("/v1/session/heartbeat")
            final = await wait_snapshot(
                client,
                event_id,
                lambda row: (
                    row["life"]["transition"]["status"] == ("completed" if active else "cancelled")
                    and not row["m"]["pending"]
                ),
            )
            transition = final["life"]["transition"]
            assert (
                transition["scheduled_at_ms"] == scheduled["life"]["transition"]["scheduled_at_ms"]
            )
            if active:
                assert final["life"]["weather"]["cloud"] == 0.8
                assert (
                    transition["started_at_ms"] == scheduled["life"]["transition"]["started_at_ms"]
                )
                assert transition["elapsed_ms"] == 6000
            else:
                assert final["life"]["weather"]["cloud"] == 0.1
                assert transition["started_at_ms"] is None
                assert transition["elapsed_ms"] == 0


async def test_two_npcs_can_consume_the_last_water_only_once_from_the_shared_inventory(
    tmp_path: Path,
) -> None:
    clock, models = ManualClock(), DrinkModels()
    app = create_app(
        db_path=tmp_path / "drinks.sqlite3",
        session_token=TOKEN,
        template_path=drinks_scene(tmp_path),
        clock=clock,
        providers=models.providers(),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=3600,
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app),
            base_url="http://localhost",
            headers=AUTH,
        ) as client:
            response = await client.post(
                "/v1/events",
                json={"template_id": "drinks-courtyard", "request_id": "water-enter"},
            )
            assert response.status_code == 201, response.text
            event_id = response.json()["event_id"]
            consumed = await wait_snapshot(
                client,
                event_id,
                lambda row: (
                    any(fact["kind"] == "drink_consumed" for fact in row["facts"])
                    and not row["m"]["pending"]
                ),
            )
            table = next(prop for prop in consumed["props"] if prop["id"].endswith(":tea"))
            assert table["inventory"] == {"water": 0, "tea": 2}
            assert sorted(npc["needs"]["thirst"] for npc in consumed["npcs"]) == [30.0, 60.0]
            assert (
                len([fact for fact in consumed["facts"] if fact["kind"] == "drink_consumed"]) == 1
            )
            assert consumed["m"]["value"] == 56.0
            limited = (await client.get(f"/v1/events/{event_id}/snapshot?view=limited")).json()
            assert all("needs" not in npc for npc in limited["npcs"])
            assert "need_experiences" not in limited["life"]


async def test_actual_watering_changes_soil_gradually_and_distant_npc_has_no_plant_context(
    tmp_path: Path,
) -> None:
    clock, models = ManualClock(), GardenModels()
    app = create_app(
        db_path=tmp_path / "garden.sqlite3",
        session_token=TOKEN,
        template_path=garden_scene(tmp_path),
        clock=clock,
        providers=models.providers(),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=3600,
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app),
            base_url="http://localhost",
            headers=AUTH,
        ) as client:
            response = await client.post(
                "/v1/events",
                json={"template_id": "garden-courtyard", "request_id": "garden-enter"},
            )
            assert response.status_code == 201, response.text
            event_id = response.json()["event_id"]
            started = await wait_snapshot(
                client,
                event_id,
                lambda row: len(row["life"]["care_actions"]) == 1 and not row["m"]["pending"],
            )
            flowerbed = next(prop for prop in started["props"] if prop["id"].endswith(":flowerbed"))
            assert flowerbed["inventory"] == {"water": 1, "watering_can": 1}
            assert flowerbed["occupants"] == [f"{event_id}:lin"]
            assert started["life"]["plants"][0]["moisture"] == 20.0
            clock.advance(30.0)
            await client.post("/v1/session/heartbeat")
            halfway = await wait_snapshot(
                client,
                event_id,
                lambda row: (
                    row["life"]["care_actions"][0]["elapsed_ms"] == 30000
                    and not row["m"]["pending"]
                ),
            )
            assert halfway["life"]["plants"][0]["moisture"] == 38.0
            assert halfway["life"]["plants"][0]["appearance"] == "balanced"
            assert halfway["life"]["care_actions"][0]["applied_moisture"] == 20.0
            clock.advance(30.0)
            await client.post("/v1/session/heartbeat")
            finished = await wait_snapshot(
                client,
                event_id,
                lambda row: (
                    row["life"]["care_actions"][0]["status"] == "completed"
                    and not row["m"]["pending"]
                ),
            )
            assert finished["life"]["plants"][0]["moisture"] == 56.0
            assert finished["life"]["care_actions"][0]["water_units_taken"] == 1
            flowerbed = next(
                prop for prop in finished["props"] if prop["id"].endswith(":flowerbed")
            )
            assert flowerbed["inventory"] == {"water": 1, "watering_can": 1}
            assert flowerbed["occupants"] == []
            assert (
                len(
                    [
                        fact
                        for fact in finished["facts"]
                        if fact["kind"] == "watering_water_consumed"
                    ]
                )
                == 1
            )
            distant = [row for row in models.decisions if str(row["npc_id"]).endswith(":chen")]
            assert distant and all(row["life"]["plants"] == [] for row in distant)
            close = [row for row in models.decisions if str(row["npc_id"]).endswith(":lin")]
            assert any(row["life"]["plants"] for row in close)
            assert all("moisture" not in plant for row in close for plant in row["life"]["plants"])
            assert finished["m"]["value"] == 56.0
