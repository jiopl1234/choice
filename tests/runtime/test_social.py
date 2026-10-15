"""Social behavior through the actual HTTP session and external model transports."""

import json
from collections.abc import Callable
from pathlib import Path
from threading import Lock
from time import monotonic, sleep
from typing import Any

import httpx
import httpx2
import pytest
from choice.ai import AIProviders, JevDecisionProvider, LLMProvider, ProviderConfig
from choice.app import create_app
from choice.templates import load_templates
from fastapi.testclient import TestClient

from tests.support.grounding_fixture import grounded_payload

TOKEN = "social-test-local-credential"
AUTH = {"Authorization": f"Bearer {TOKEN}"}


class ManualClock:
    """Thread-safe external clock supplied to the public app factory."""

    def __init__(self) -> None:
        self.now = 0.0
        self.lock = Lock()

    def __call__(self) -> float:
        with self.lock:
            return self.now

    def advance(self, seconds: float) -> None:
        with self.lock:
            self.now += seconds


def social_scene(tmp_path: Path, *, far_seed: str | None = None) -> Path:
    """Explicit public content, never an edit of an admitted EventState."""
    scene = load_templates()["ordinary-afternoon"].model_dump(mode="json")
    scene["template_id"] = "social-courtyard"
    for npc in scene["npcs"]:
        npc.update(x=450.0, y=250.0)
        if npc["id"] == far_seed:
            npc.update(x=735.0, y=250.0)
    if far_seed is not None:
        scene["props"].append(
            {
                "id": "reading-waypoint",
                "kind": "bench",
                "name": "公告旁的歇脚点",
                "x": 650.0,
                "y": 250.0,
                "capacity": 1,
            }
        )
    for prop in scene["props"]:
        if prop["id"] in {"bench", "common-table"}:
            prop.update(x=450.0, y=250.0, capacity=1 if prop["id"] == "bench" else 4)
    scene["supply_sources"][0].update(x=300.0, y=250.0)
    scene["modules"].append(
        {
            "name": "social",
            "version": "1",
            "dependencies": ["movement", "facilities", "conversation", "delivery"],
        }
    )
    scene["capabilities"].extend(
        ["publish_invitation", "open_resource_discussion", "social_choice", "timed_seat"]
    )
    scene["social"] = {
        "notices": [{"source_id": "store", "facility_ids": ["common-table", "bench"]}],
        "meeting_profiles": [
            {
                "id": "short_meeting",
                "facility_ids": ["common-table"],
                "response_window_ms": 8000,
                "activity_window_ms": 12000,
                "required_stay_ms": 3000,
            }
        ],
        "governance": [
            {
                "resource_id": "bench",
                "owner_id": "lin",
                "proposer_ids": ["lin", "chen", "zhou"],
                "voter_ids": ["lin", "chen", "zhou"],
                "user_ids": ["lin", "chen", "zhou"],
                "turn_options_ms": [3000, 6000],
                "nomination_ms": 6000,
                "voting_ms": 6000,
                "authorization_ms": 6000,
                "quorum": 2,
                "approval_votes": 2,
                "version": "1",
            }
        ],
    }
    path = tmp_path / "social-scene.json"
    path.write_text(json.dumps({"events": [scene]}, ensure_ascii=False), encoding="utf-8")
    return path


def snapshot_until(
    client: TestClient,
    event_id: str,
    predicate: Callable[[dict[str, Any]], bool],
    *,
    settled: bool = True,
) -> dict[str, Any]:
    """Wait for public progress and its scoring/review barrier before clock advances."""
    deadline = monotonic() + 3
    last: dict[str, Any] = {}
    while monotonic() < deadline:
        last = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        if predicate(last) and (not settled or not last["m"]["pending"]):
            return last
        sleep(0.005)
    raise AssertionError(
        "Public social progress did not arrive: "
        + str(
            {
                "time_ms": last.get("simulation_time_ms"),
                "ai_status": last.get("ai_status"),
                "m": last.get("m"),
                "runtime": last.get("runtime"),
                "interventions": last.get("interventions"),
                "social": last.get("social"),
            }
        )
    )


def advance_until(
    client: TestClient,
    clock: ManualClock,
    event_id: str,
    predicate: Callable[[dict[str, Any]], bool],
) -> dict[str, Any]:
    """Advance for retry cadence, then return public progress after its scoring barrier."""
    for _ in range(12):
        current: dict[str, Any] = client.get(
            f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH
        ).json()
        if predicate(current):
            return snapshot_until(client, event_id, predicate)
        clock.advance(1)
        sleep(0.03)
    return snapshot_until(client, event_id, predicate)


def invitation_step(event_id: str) -> dict[str, Any]:
    return {
        "kind": "publish_invitation",
        "source_id": f"{event_id}:store",
        "facility_id": f"{event_id}:common-table",
        "audience_ids": [f"{event_id}:{seed}" for seed in ("lin", "chen", "zhou")],
        "title": "一起在公共桌旁停留",
        "topic": "愿意的话，一起稍坐片刻。",
        "profile_id": "short_meeting",
    }


def discussion_step(event_id: str) -> dict[str, Any]:
    return {
        "kind": "open_resource_discussion",
        "source_id": f"{event_id}:store",
        "resource_id": f"{event_id}:bench",
        "topic": "讨论共同长椅的轮换使用。",
        "governance_version": "1",
    }


class SocialModels:
    """Only the real SDK/HTTP external boundaries are replaced."""

    def __init__(
        self,
        decide: Callable[[dict[str, Any], list[str]], str],
        steps: Callable[[str], list[dict[str, Any]]],
    ) -> None:
        self.decide = decide
        self.steps = steps
        self.states: list[dict[str, Any]] = []
        self.admin_calls = 0

    async def decision(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        state = body["state"]
        self.states.append(state)
        options = list(body["questions"]["decision"]["criteria"])
        choice = self.decide(state, options)
        assert choice in options
        return httpx2.Response(
            200,
            json={
                "model": "social-decision",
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
        payload: dict[str, Any]
        if role == "administrator":
            self.admin_calls += 1
            payload = {
                "status": "accepted",
                "reason": "来源公开，只创造实际机会。",
                "alternative": "",
                "steps": self.steps(state["request"]["event_id"]),
            }
        elif role == "goodwill_judge":
            payload = {
                "value": 54.0,
                "reason": "保留每个人的独立意愿，只评价实际经历。",
                "evidence_ids": [state["evidence"][0]["id"]],
                "covered_npc_ids": state["scoring_npc_ids"],
            }
        elif role == "goodwill_grounding":
            payload = grounded_payload(state)
        else:
            return httpx.Response(503)
        return httpx.Response(
            200,
            json={
                "model": "social-completion",
                "usage": {"total_tokens": 30},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(payload, ensure_ascii=False)},
                    }
                ],
            },
        )

    def providers(self, *, max_requests_per_window: int = 120) -> AIProviders:
        return AIProviders(
            JevDecisionProvider(
                ProviderConfig(
                    "offline-key",
                    "https://social.invalid/v1",
                    "social-decision",
                    max_attempts=1,
                    max_requests_per_window=max_requests_per_window,
                    max_tokens_per_window=2_000_000,
                    max_context_bytes=256_000,
                ),
                transport=httpx2.MockTransport(self.decision),
            ),
            LLMProvider(
                ProviderConfig(
                    "offline-key",
                    "https://social.invalid/v1",
                    "social-completion",
                    max_attempts=1,
                    max_requests_per_window=max_requests_per_window,
                    max_tokens_per_window=2_000_000,
                    max_context_bytes=256_000,
                ),
                transport=httpx.MockTransport(self.completion),
            ),
            "fixture",
        )


def enter_social(client: TestClient) -> str:
    response = client.post(
        "/v1/events", headers=AUTH, json={"template_id": "social-courtyard", "request_id": "enter"}
    )
    assert response.status_code == 201, response.text
    event_id = str(response.json()["event_id"])
    snapshot_until(client, event_id, lambda value: not value["m"]["pending"])
    return event_id


def post_opportunity(client: TestClient, event_id: str) -> dict[str, Any]:
    response = client.post(
        f"/v1/events/{event_id}/interventions",
        headers=AUTH,
        json={"request_id": "opportunity", "text": "请从服务站送达一个自愿参加的社会机会。"},
    )
    assert response.status_code == 202, response.text
    return snapshot_until(
        client,
        event_id,
        lambda value: value["interventions"][0]["status"] not in {"queued", "planning"},
    )


def test_independent_responses_and_real_stay_fulfill_only_the_actual_promise(
    tmp_path: Path,
) -> None:
    clock = ManualClock()

    def decide(state: dict[str, Any], options: list[str]) -> str:
        seed = state["npc_id"].rsplit(":", 1)[1]
        prefix = {
            "lin": "promise_attendance:",
            "chen": "decline_invitation:",
            "zhou": "accept_invitation:",
        }[seed]
        chosen = next((item for item in options if item.startswith(prefix)), None)
        if chosen is not None:
            return chosen
        if seed == "lin":
            continuation = next(
                (item for item in options if item.startswith("continue_commitment:")), None
            )
            if continuation:
                return continuation
            if any(item.get("kind") == "own_commitment" for item in state["observations"]):
                use = f"use:{state['event_id']}:common-table"
                if use in options:
                    return use
        return "wait"

    models = SocialModels(decide, lambda identity: [invitation_step(identity)])
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=models.providers(),
            template_path=social_scene(tmp_path),
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event_id = enter_social(client)
        assert post_opportunity(client, event_id)["interventions"][0]["status"] == "executing"
        clock.advance(4)
        answered = snapshot_until(
            client, event_id, lambda value: len(value["social"]["responses"]) == 3
        )
        assert {
            item["npc_id"].rsplit(":", 1)[1]: item["choice"]
            for item in answered["social"]["responses"]
        } == {"lin": "accepted", "chen": "declined", "zhou": "accepted"}
        assert len(answered["social"]["commitments"]) == 1
        original = answered["social"]["commitments"][0]
        assert original["promisor_id"] == f"{event_id}:lin"
        assert original["status"] == "promised" and original["progress_ms"] == 0
        promise_fact = next(
            item for item in answered["facts"] if item["kind"] == "commitment_promised"
        )
        clock.advance(2)
        seated = snapshot_until(
            client,
            event_id,
            lambda value: (
                f"{event_id}:lin"
                in next(item for item in value["props"] if item["id"].endswith(":common-table"))[
                    "occupants"
                ]
            ),
        )
        assert seated["social"]["commitments"][0]["progress_ms"] == 0
        clock.advance(5)
        performing = snapshot_until(
            client,
            event_id,
            lambda value: value["social"]["commitments"][0]["status"] == "performing",
        )
        assert 0 < performing["social"]["commitments"][0]["progress_ms"] < 3000
        clock.advance(3)
        fulfilled = snapshot_until(
            client,
            event_id,
            lambda value: value["social"]["commitments"][0]["status"] == "fulfilled",
        )
        commitment = fulfilled["social"]["commitments"][0]
        assert commitment["progress_ms"] == 3000
        assert commitment["declared_starts_at_ms"] == original["declared_starts_at_ms"]
        assert (
            next(item for item in fulfilled["facts"] if item["id"] == promise_fact["id"])
            == promise_fact
        )
        result = next(item for item in fulfilled["facts"] if item["kind"] == "commitment_fulfilled")
        assert promise_fact["id"] in result["evidence_ids"]
        assert any(
            item["kind"] in {"activity", "seat_requested", "seat_granted"}
            and item["id"] in result["evidence_ids"]
            for item in fulfilled["facts"]
        )
        assert not any(
            item["kind"] == "commitment_unfulfilled" and f"{event_id}:zhou" in item["npc_ids"]
            for item in fulfilled["facts"]
        )


def test_actual_votes_owner_authorization_and_fifo_share_real_seats(tmp_path: Path) -> None:
    clock = ManualClock()
    owner_may_authorize = False

    def decide(state: dict[str, Any], options: list[str]) -> str:
        seed = state["npc_id"].rsplit(":", 1)[1]
        if seed == "lin":
            proposal = next(
                (
                    item
                    for item in options
                    if item.startswith("propose_rule:") and item.endswith(":3000")
                ),
                None,
            )
            if proposal:
                return proposal
            authorization = next(
                (item for item in options if item.startswith("authorize_rule:")), None
            )
            if authorization:
                return authorization if owner_may_authorize else "wait"
        ballot_prefix = "oppose_rules:" if seed == "zhou" else "vote_rule:"
        for prefix in (ballot_prefix, "request_seat:", "continue_queue:", "continue_seat:"):
            chosen = next((item for item in options if item.startswith(prefix)), None)
            if chosen:
                return chosen
        return "wait"

    models = SocialModels(decide, lambda identity: [discussion_step(identity)])
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=models.providers(),
            template_path=social_scene(tmp_path),
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event_id = enter_social(client)
        assert post_opportunity(client, event_id)["interventions"][0]["status"] == "executing"
        clock.advance(4)
        nominated = snapshot_until(
            client, event_id, lambda value: len(value["social"]["proposals"]) == 1
        )
        assert nominated["social"]["rules"] == [] and nominated["social"]["ballots"] == []
        proposal = nominated["social"]["proposals"][0]
        assert proposal["proposer_id"] == f"{event_id}:lin" and proposal["turn_ms"] == 3000
        clock.advance(5)
        voted = snapshot_until(client, event_id, lambda value: len(value["social"]["ballots"]) == 3)
        assert voted["social"]["rules"] == []
        assert {
            row["npc_id"].rsplit(":", 1)[1]: row["choice"] for row in voted["social"]["ballots"]
        } == {"lin": "support", "chen": "support", "zhou": "oppose_all"}
        clock.advance(6)
        selected = snapshot_until(
            client,
            event_id,
            lambda value: value["social"]["discussions"][0]["status"] == "awaiting_authorization",
        )
        assert selected["social"]["rules"] == []
        # A newly observed result requires the owner's next independent decision.
        owner_may_authorize = True
        clock.advance(2)
        try:
            authorized = snapshot_until(
                client, event_id, lambda value: len(value["social"]["rules"]) == 1
            )
        except AssertionError as error:
            error.add_note(
                str(
                    [
                        (
                            state["npc_id"],
                            state["simulation_time_ms"],
                            [action["id"] for action in state["actions"]],
                        )
                        for state in models.states
                        if state["simulation_time_ms"] >= 15000
                    ]
                )
            )
            raise
        rule = authorized["social"]["rules"][0]
        assert rule["authorized_by"] == f"{event_id}:lin"
        assert rule["proposal_id"] == proposal["id"]
        assert (
            next(row for row in authorized["social"]["ballots"] if row["npc_id"].endswith(":zhou"))[
                "choice"
            ]
            == "oppose_all"
        )
        actual_authorization = next(
            row for row in authorized["facts"] if row["id"] == rule["authorization_fact_id"]
        )
        assert actual_authorization["source"] == f"{event_id}:lin"
        assert "不代表全员认同" in actual_authorization["text"]
        clock.advance(2)
        snapshot_until(
            client,
            event_id,
            lambda value: any(row["status"] == "queued" for row in value["social"]["resource_use"]),
        )
        clock.advance(2)
        allocated = advance_until(
            client,
            clock,
            event_id,
            lambda value: (
                sum(row["status"] in {"using", "queued"} for row in value["social"]["resource_use"])
                == 3
            ),
        )
        claims = [
            row
            for row in allocated["social"]["resource_use"]
            if row["status"] in {"using", "queued"}
        ]
        using = next(row for row in claims if row["status"] == "using")
        queued = sorted(
            (row for row in claims if row["status"] == "queued"), key=lambda row: row["sequence"]
        )
        assert len(queued) == 2
        bench = next(row for row in allocated["props"] if row["id"].endswith(":bench"))
        assert bench["capacity"] == 1 and bench["occupants"] == [using["npc_id"]]
        assert not any(
            action["id"] == f"use:{event_id}:bench"
            for state in models.states
            if state["simulation_time_ms"] > rule["effective_at_ms"]
            for action in state["actions"]
        )
        clock.advance(4)
        rotated = advance_until(
            client,
            clock,
            event_id,
            lambda value: any(
                row["id"] == using["id"] and row["status"] == "expired"
                for row in value["social"]["resource_use"]
            ),
        )
        granted = next(row for row in rotated["social"]["resource_use"] if row["status"] == "using")
        assert granted["id"] == queued[0]["id"]
        assert granted["started_at_ms"] == rotated["simulation_time_ms"]
        assert granted["expires_at_ms"] == granted["started_at_ms"] + 3000
        assert next(row for row in rotated["props"] if row["id"].endswith(":bench"))[
            "occupants"
        ] == [granted["npc_id"]]
        assert any(
            row["kind"] == "seat_expired" and "不是本人主动让座" in row["text"]
            for row in rotated["facts"]
        )


@pytest.mark.parametrize("invalid_kind", ["weather", "source_permission", "cross_event"])
def test_invalid_last_mixed_step_has_no_delivery_or_notice_effects_and_duplicate_is_unique(
    tmp_path: Path,
    invalid_kind: str,
) -> None:
    clock = ManualClock()

    def steps(identity: str) -> list[dict[str, Any]]:
        invalid: dict[str, Any]
        if invalid_kind == "weather":
            invalid = {
                "kind": "transition_weather",
                "source_id": f"{identity}:missing-weather",
                "profile_id": f"{identity}:missing-weather-profile",
            }
        else:
            invalid = invitation_step(identity)
            if invalid_kind == "source_permission":
                invalid["source_id"] = f"{identity}:common-table"
            else:
                invalid["audience_ids"] = ["other-event:lin"]
        return [
            {
                "kind": "delivery",
                "source_id": f"{identity}:store",
                "destination_id": f"{identity}:common-table",
                "item_kind": "tea",
                "quantity": 2,
            },
            invitation_step(identity),
            invalid,
        ]

    models = SocialModels(lambda state, options: "wait", steps)
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=models.providers(),
            template_path=social_scene(tmp_path),
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event_id = enter_social(client)
        before = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        rejected = post_opportunity(client, event_id)
        assert rejected["interventions"][0]["status"] == "rejected"
        assert rejected["interventions"][0]["message"]
        assert rejected["social"]["notices"] == []
        assert rejected["social"]["invitations"] == []
        assert rejected["deliveries"] == []
        assert rejected["supply_sources"] == before["supply_sources"]
        assert rejected["props"] == before["props"]
        assert not any(
            row["kind"] in {"invitation_published", "delivery"} for row in rejected["facts"]
        )
        replay = client.post(
            f"/v1/events/{event_id}/interventions",
            headers=AUTH,
            json={"request_id": "opportunity", "text": "请从服务站送达一个自愿参加的社会机会。"},
        )
        assert replay.status_code in {200, 202}
        clock.advance(5)
        later = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        assert models.admin_calls == 1
        assert len(later["interventions"]) == 1
        assert later["deliveries"] == [] and later["social"]["notices"] == []


def test_cancel_posted_opportunity_delivers_retraction_and_preserves_original_promise(
    tmp_path: Path,
) -> None:
    clock = ManualClock()

    def decide(state: dict[str, Any], options: list[str]) -> str:
        if state["npc_id"].endswith(":lin"):
            return next(
                (item for item in options if item.startswith("promise_attendance:")), "wait"
            )
        return "wait"

    models = SocialModels(decide, lambda identity: [invitation_step(identity)])
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=models.providers(),
            template_path=social_scene(tmp_path),
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event_id = enter_social(client)
        post_opportunity(client, event_id)
        clock.advance(4)
        promised = snapshot_until(
            client, event_id, lambda value: len(value["social"]["commitments"]) == 1
        )
        assert promised["interventions"][0]["status"] == "completed"
        promise = next(row for row in promised["facts"] if row["kind"] == "commitment_promised")
        response = client.post(
            f"/v1/events/{event_id}/interventions/opportunity/cancel",
            headers=AUTH,
            json={"request_id": "withdraw-opportunity"},
        )
        assert response.status_code == 200, response.text
        assert response.json()["request_id"] == "opportunity"
        withdrawing = snapshot_until(
            client, event_id, lambda value: len(value["social"]["notices"]) == 2
        )
        retraction = next(
            row for row in withdrawing["social"]["notices"] if row["kind"] == "cancellation"
        )
        assert retraction["status"] == "in_transit"
        assert withdrawing["social"]["invitations"][0]["status"] == "open"
        assert withdrawing["social"]["commitments"][0]["status"] == "promised"
        clock.advance(1)
        not_arrived = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        assert not any(
            row["kind"] == "social_opportunity_cancelled" for row in not_arrived["facts"]
        )
        clock.advance(2)
        cancelled = snapshot_until(
            client,
            event_id,
            lambda value: value["social"]["invitations"][0]["status"] == "cancelled",
        )
        original = next(
            row for row in cancelled["social"]["notices"] if row["kind"] == "invitation"
        )
        assert (
            original["status"] == "posted"
            and original["published_at_ms"] == promised["social"]["notices"][0]["published_at_ms"]
        )
        assert cancelled["social"]["commitments"][0]["status"] == "interrupted"
        assert next(row for row in cancelled["facts"] if row["id"] == promise["id"]) == promise
        actual_retraction = next(
            row for row in cancelled["facts"] if row["kind"] == "social_opportunity_cancelled"
        )
        assert actual_retraction["source"] == f"{event_id}:store"
        assert actual_retraction["simulation_time_ms"] >= retraction["departed_at_ms"]
        replay = client.post(
            f"/v1/events/{event_id}/interventions/opportunity/cancel",
            headers=AUTH,
            json={"request_id": "withdraw-opportunity"},
        )
        assert replay.json()["request_id"] == "opportunity"
        assert replay.json()["status"] == "cancelled"
        stable = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        assert len(stable["social"]["notices"]) == 2 and models.admin_calls == 1


def test_late_reader_gets_new_observation_without_rewriting_old_witnesses_or_private_context(
    tmp_path: Path,
) -> None:
    clock = ManualClock()
    come_to_board = False

    def decide(state: dict[str, Any], options: list[str]) -> str:
        if state["npc_id"].endswith(":zhou"):
            accept = next((item for item in options if item.startswith("accept_invitation:")), None)
            if accept:
                return accept
            move = f"move:{state['event_id']}:reading-waypoint"
            if come_to_board and move in options:
                return move
        return "wait"

    models = SocialModels(decide, lambda identity: [invitation_step(identity)])
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=models.providers(),
            template_path=social_scene(tmp_path, far_seed="zhou"),
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event_id = enter_social(client)
        post_opportunity(client, event_id)
        clock.advance(4)
        posted = snapshot_until(
            client,
            event_id,
            lambda value: any(row["kind"] == "invitation_published" for row in value["facts"]),
        )
        publication = next(row for row in posted["facts"] if row["kind"] == "invitation_published")
        zhou_id = f"{event_id}:zhou"
        assert zhou_id not in publication["witnesses"]
        early = [state for state in models.states if state["npc_id"] == zhou_id]
        assert early
        assert not any(
            action["id"].startswith("accept_invitation:")
            for state in early
            for action in state["actions"]
        )
        assert all(
            not any(item.get("id") == publication["id"] for item in state["observations"])
            for state in early
        )
        come_to_board = True
        clock.advance(2)
        snapshot_until(
            client,
            event_id,
            lambda value: any(
                row["id"] == zhou_id and row["intent"] and row["intent"]["kind"] == "move"
                for row in value["npcs"]
            ),
        )
        clock.advance(1)
        read = snapshot_until(
            client,
            event_id,
            lambda value: any(
                row["kind"] == "social_read"
                and row["source"] == publication["id"]
                and row["witnesses"] == [zhou_id]
                for row in value["facts"]
            ),
        )
        observation = next(
            row
            for row in read["facts"]
            if row["kind"] == "social_read"
            and row["source"] == publication["id"]
            and row["witnesses"] == [zhou_id]
        )
        assert observation["simulation_time_ms"] > publication["simulation_time_ms"]
        assert observation["public"] is False and observation["evidence_ids"] == [publication["id"]]
        assert next(row for row in read["facts"] if row["id"] == publication["id"]) == publication
        clock.advance(1)
        accepted = snapshot_until(
            client,
            event_id,
            lambda value: any(row["npc_id"] == zhou_id for row in value["social"]["responses"]),
        )
        assert (
            next(row for row in accepted["social"]["responses"] if row["npc_id"] == zhou_id)[
                "choice"
            ]
            == "accepted"
        )
        other_private_text = [
            row["text"]
            for row in posted["facts"]
            if not row["public"] and zhou_id not in row["witnesses"]
        ]
        for state in models.states:
            if state["npc_id"] == zhou_id:
                encoded = json.dumps(state, ensure_ascii=False)
                assert all(text not in encoded for text in other_private_text)
                assert set(state.get("social", {})) <= {"observations", "actions"}
                assert "responses" not in state


def test_autonomous_withdrawal_releases_actual_occupancy_and_preserves_partial_stay(
    tmp_path: Path,
) -> None:
    clock = ManualClock()
    withdraw = False

    def decide(state: dict[str, Any], options: list[str]) -> str:
        if not state["npc_id"].endswith(":lin"):
            return "wait"
        prefixes = (
            ("withdraw_commitment:",)
            if withdraw
            else ("promise_attendance:", "continue_commitment:")
        )
        for prefix in prefixes:
            option = next((item for item in options if item.startswith(prefix)), None)
            if option:
                return option
        if not withdraw and any(
            item.get("kind") == "own_commitment" for item in state["observations"]
        ):
            use = f"use:{state['event_id']}:common-table"
            if use in options:
                return use
        return "wait"

    models = SocialModels(decide, lambda identity: [invitation_step(identity)])
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=models.providers(),
            template_path=social_scene(tmp_path),
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event_id = enter_social(client)
        post_opportunity(client, event_id)
        clock.advance(4)
        promised = snapshot_until(
            client, event_id, lambda value: len(value["social"]["commitments"]) == 1
        )
        old_fact = next(row for row in promised["facts"] if row["kind"] == "commitment_promised")
        clock.advance(2)
        snapshot_until(
            client,
            event_id,
            lambda value: (
                f"{event_id}:lin"
                in next(row for row in value["props"] if row["id"].endswith(":common-table"))[
                    "occupants"
                ]
            ),
        )
        clock.advance(5)
        partial = snapshot_until(
            client,
            event_id,
            lambda value: value["social"]["commitments"][0]["status"] == "performing",
        )
        assert 0 < partial["social"]["commitments"][0]["progress_ms"] < 3000
        withdraw = True
        clock.advance(2)
        ended = snapshot_until(
            client,
            event_id,
            lambda value: value["social"]["commitments"][0]["status"] == "withdrawn",
        )
        commitment = ended["social"]["commitments"][0]
        assert 0 < commitment["progress_ms"] < 3000
        assert (
            f"{event_id}:lin"
            not in next(row for row in ended["props"] if row["id"].endswith(":common-table"))[
                "occupants"
            ]
        )
        assert next(row for row in ended["facts"] if row["id"] == old_fact["id"]) == old_fact
        assert any(
            row["kind"] == "seat_released" and row["source"] == f"{event_id}:lin"
            for row in ended["facts"]
        )
        clock.advance(20)
        later = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        assert later["social"]["commitments"][0] == commitment
        assert not any(row["kind"] == "commitment_fulfilled" for row in later["facts"])


@pytest.mark.parametrize("owner_choice", ["refuse", "wait"])
def test_votes_never_replace_independent_owner_refusal_or_missing_authorization(
    tmp_path: Path,
    owner_choice: str,
) -> None:
    clock = ManualClock()
    owner_may_answer = False

    def decide(state: dict[str, Any], options: list[str]) -> str:
        seed = state["npc_id"].rsplit(":", 1)[1]
        if seed == "lin":
            nomination = next(
                (
                    item
                    for item in options
                    if item.startswith("propose_rule:") and item.endswith(":3000")
                ),
                None,
            )
            if nomination:
                return nomination
            refusal = next(
                (item for item in options if item.startswith("refuse_authorization:")), None
            )
            if refusal:
                return refusal if owner_may_answer and owner_choice == "refuse" else "wait"
        if seed in {"lin", "chen"}:
            vote = next((item for item in options if item.startswith("vote_rule:")), None)
            if vote:
                return vote
        return "wait"

    models = SocialModels(decide, lambda identity: [discussion_step(identity)])
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=models.providers(),
            template_path=social_scene(tmp_path),
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event_id = enter_social(client)
        post_opportunity(client, event_id)
        clock.advance(4)
        snapshot_until(client, event_id, lambda value: len(value["social"]["proposals"]) == 1)
        clock.advance(5)
        voted = snapshot_until(client, event_id, lambda value: len(value["social"]["ballots"]) == 2)
        assert all(row["choice"] == "support" for row in voted["social"]["ballots"])
        assert not any(row["npc_id"].endswith(":zhou") for row in voted["social"]["ballots"])
        clock.advance(6)
        selected = snapshot_until(
            client,
            event_id,
            lambda value: value["social"]["discussions"][0]["status"] == "awaiting_authorization",
        )
        assert selected["social"]["rules"] == []
        owner_may_answer = True
        clock.advance(2)
        if owner_choice == "refuse":
            terminal = snapshot_until(
                client,
                event_id,
                lambda value: value["social"]["discussions"][0]["status"] == "rejected",
            )
            refusal = next(
                row for row in terminal["facts"] if row["kind"] == "rule_authorization_refused"
            )
            assert refusal["source"] == f"{event_id}:lin"
        else:
            clock.advance(4)
            terminal = snapshot_until(
                client,
                event_id,
                lambda value: value["social"]["discussions"][0]["status"] == "expired",
            )
            assert not any(row["kind"] == "rule_authorization_refused" for row in terminal["facts"])
        assert terminal["social"]["rules"] == []
        assert terminal["social"]["resource_use"] == []
        assert not any(row["kind"] == "rule_authorized" for row in terminal["facts"])
        assert all(
            not any(action["id"].startswith("authorize_rule:") for action in state["actions"])
            for state in models.states
            if not state["npc_id"].endswith(":lin")
        )


def test_resource_capacity_does_not_turn_a_promise_into_fake_attendance(tmp_path: Path) -> None:
    clock = ManualClock()
    path = social_scene(tmp_path)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    scene = catalog["events"][0]
    next(row for row in scene["props"] if row["id"] == "common-table")["capacity"] = 1
    scene["social"]["meeting_profiles"][0]["activity_window_ms"] = 3000
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")

    def decide(state: dict[str, Any], options: list[str]) -> str:
        seed = state["npc_id"].rsplit(":", 1)[1]
        if seed not in {"lin", "chen"}:
            return "wait"
        for prefix in ("promise_attendance:", "continue_commitment:"):
            chosen = next((item for item in options if item.startswith(prefix)), None)
            if chosen:
                return chosen
        use = f"use:{state['event_id']}:common-table"
        if use in options and (
            seed == "chen"
            or any(row.get("kind") == "own_commitment" for row in state["observations"])
        ):
            return use
        return "wait"

    models = SocialModels(decide, lambda identity: [invitation_step(identity)])
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=models.providers(),
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event_id = enter_social(client)
        snapshot_until(
            client,
            event_id,
            lambda value: (
                f"{event_id}:chen"
                in next(row for row in value["props"] if row["id"].endswith(":common-table"))[
                    "occupants"
                ]
            ),
        )
        post_opportunity(client, event_id)
        clock.advance(4)
        promised = advance_until(
            client, clock, event_id, lambda value: len(value["social"]["commitments"]) == 2
        )
        assert not promised["m"]["pending"]
        start = promised["social"]["invitations"][0]["starts_at_ms"]
        clock.advance(max(0.0, (start - promised["simulation_time_ms"]) / 1000) + 0.5)
        blocked = snapshot_until(
            client,
            event_id,
            lambda value: any(
                row["promisor_id"].endswith(":chen") and row["status"] == "performing"
                for row in value["social"]["commitments"]
            ),
        )
        assert next(row for row in blocked["props"] if row["id"].endswith(":common-table"))[
            "occupants"
        ] == [f"{event_id}:chen"]
        lin = next(
            row for row in blocked["social"]["commitments"] if row["promisor_id"].endswith(":lin")
        )
        assert lin["status"] == "promised" and lin["progress_ms"] == 0
        clock.advance(3)
        terminal = snapshot_until(
            client,
            event_id,
            lambda value: all(
                row["status"] in {"fulfilled", "unfulfilled"}
                for row in value["social"]["commitments"]
            ),
        )
        assert {
            row["promisor_id"].rsplit(":", 1)[1]: row["status"]
            for row in terminal["social"]["commitments"]
        } == {"lin": "unfulfilled", "chen": "fulfilled"}
        lin = next(
            row for row in terminal["social"]["commitments"] if row["promisor_id"].endswith(":lin")
        )
        assert lin["progress_ms"] == 0 and "实际" in lin["reason"]
        assert not any(
            row["kind"] == "commitment_fulfilled" and f"{event_id}:lin" in row["npc_ids"]
            for row in terminal["facts"]
        )


def test_cancelling_unstarted_notice_discards_its_real_shared_traffic_journey(
    tmp_path: Path,
) -> None:
    clock = ManualClock()
    path = social_scene(tmp_path)
    catalog = json.loads(path.read_text(encoding="utf-8"))
    scene = catalog["events"][0]
    scene["modules"].append(
        {
            "name": "traffic",
            "version": "1",
            "dependencies": ["movement", "facilities"],
        }
    )
    coordinates = sorted(
        {
            (row["x"], row["y"])
            for row in [*scene["npcs"], *scene["props"], *scene["supply_sources"]]
        }
    )
    node_ids = {position: f"waypoint-{index}" for index, position in enumerate(coordinates)}
    center = node_ids[(450.0, 250.0)]
    scene["traffic"] = {
        "waypoints": [{"id": node_ids[(x, y)], "x": x, "y": y} for x, y in coordinates],
        "passages": [
            {"id": f"passage-{index}", "a": center, "b": identity, "capacity": 1}
            for index, identity in enumerate(node_ids.values())
            if identity != center
        ],
        "bindings": {
            row["id"]: node_ids[(row["x"], row["y"])]
            for row in [*scene["npcs"], *scene["props"], *scene["supply_sources"]]
        },
    }
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    models = SocialModels(
        lambda state, options: "wait", lambda identity: [invitation_step(identity)]
    )
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=models.providers(),
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event_id = enter_social(client)
        planned = post_opportunity(client, event_id)
        notice = planned["social"]["notices"][0]
        assert notice["picked_up"] is False
        journey = next(
            row for row in planned["traffic"]["journeys"] if row["actor_id"] == notice["id"]
        )
        assert journey["actor_kind"] == "notice" and journey["status"] == "scheduled"
        response = client.post(
            f"/v1/events/{event_id}/interventions/opportunity/cancel",
            headers=AUTH,
            json={"request_id": "cancel-unstarted-notice"},
        )
        assert response.status_code == 200 and response.json()["request_id"] == "opportunity"
        cancelled = snapshot_until(
            client, event_id, lambda value: value["social"]["notices"][0]["status"] == "cancelled"
        )
        assert all(row["actor_id"] != notice["id"] for row in cancelled["traffic"]["journeys"])
        assert cancelled["social"]["invitations"][0]["status"] == "cancelled"
        assert cancelled["supply_sources"] == planned["supply_sources"]
        clock.advance(5)
        later = snapshot_until(client, event_id, lambda value: value["simulation_time_ms"] == 5000)
        assert not any(row["kind"] == "invitation_published" for row in later["facts"])
        assert later["traffic"]["journeys"] == []
        assert later["social"]["responses"] == [] and later["social"]["commitments"] == []
        assert models.admin_calls == 1


def test_public_invitation_is_delivered_before_npcs_can_respond(tmp_path: Path) -> None:
    clock = ManualClock()
    model_states: list[dict[str, Any]] = []

    async def decision(request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        model_states.append(body["state"])
        options = list(body["questions"]["decision"]["criteria"])
        return httpx2.Response(
            200,
            json={
                "model": "social-choice-model",
                "usage": {"input_tokens": 10, "output_tokens": 1},
                "answers": {
                    "decision": {
                        "type": "choice",
                        "choice": "wait",
                        "confidence": 1.0,
                        "probabilities": {option: float(option == "wait") for option in options},
                    }
                },
            },
        )

    async def completion(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        if role != "administrator":
            return httpx.Response(503)
        context = json.loads(body["messages"][1]["content"])
        event_id = context["request"]["event_id"]
        payload = {
            "status": "accepted",
            "reason": "由服务站把自愿活动公告送到公共桌，是否参加由各人决定。",
            "alternative": "",
            "steps": [
                {
                    "kind": "publish_invitation",
                    "source_id": f"{event_id}:store",
                    "facility_id": f"{event_id}:common-table",
                    "audience_ids": [f"{event_id}:{seed}" for seed in ("lin", "chen", "zhou")],
                    "title": "一起在公共桌旁停留",
                    "topic": "愿意的话，一起稍坐片刻。",
                    "profile_id": "short_meeting",
                }
            ],
        }
        return httpx.Response(
            200,
            json={
                "model": "social-admin-model",
                "usage": {"total_tokens": 30},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(payload, ensure_ascii=False)},
                    }
                ],
            },
        )

    providers = AIProviders(
        JevDecisionProvider(
            ProviderConfig("social-key", "https://social.invalid/v1", "social-choice-model"),
            transport=httpx2.MockTransport(decision),
        ),
        LLMProvider(
            ProviderConfig(
                "social-key", "https://social.invalid/v1", "social-admin-model", max_attempts=1
            ),
            transport=httpx.MockTransport(completion),
        ),
        "fixture",
    )
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=providers,
            template_path=social_scene(tmp_path),
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        entered = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "social-courtyard", "request_id": "enter"},
        ).json()
        event_id = entered["event_id"]
        response = client.post(
            f"/v1/events/{event_id}/interventions",
            headers=AUTH,
            json={"request_id": "invite", "text": "请从服务站给公共桌送一个自愿稍坐的邀请。"},
        )
        assert response.status_code == 202 and response.json()["status"] == "queued"
        planned = snapshot_until(
            client,
            event_id,
            lambda value: value["interventions"][0]["status"] not in {"queued", "planning"},
            settled=False,
        )
        assert planned["interventions"][0]["status"] == "executing"
        assert planned["social"]["notices"][0]["status"] == "in_transit"
        assert not any(fact["kind"] == "invitation_published" for fact in planned["facts"])
        assert not any(
            action["id"].startswith("accept_invitation:")
            for state in model_states
            for action in state["actions"]
        )
        clock.advance(4)
        posted = snapshot_until(
            client,
            event_id,
            lambda value: (
                bool(value["social"]["notices"])
                and value["social"]["notices"][0]["status"] == "posted"
            ),
            settled=False,
        )
        assert posted["social"]["invitations"][0]["status"] == "open"
        publication = next(
            fact for fact in posted["facts"] if fact["kind"] == "invitation_published"
        )
        assert publication["source"] == f"{event_id}:store"
        assert publication["simulation_time_ms"] >= 1000
        assert posted["social"]["commitments"] == []
        assert posted["interventions"][0]["status"] == "completed"
