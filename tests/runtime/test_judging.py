"""Judging behavior through the real HTTP session and authored model fixtures."""

import asyncio
import json
from collections.abc import Callable, Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from threading import Event, Lock
from time import monotonic, sleep
from typing import Any

import pytest
from choice.ai import AIProviders
from choice.ai.types import FailureCode, ModelFailure, ModelResult, ModelUsage, State
from choice.app import create_app
from fastapi import FastAPI
from fastapi.testclient import TestClient

TOKEN = "judging-local-fixture-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
PRIVATE_REASON = "陈立心里害怕被孤立，但林阿姨的善意是真实的。"
SOURCE_ADMISSION = "配送方昨天当面承认：有人安排送货，目的是暗中操控我们邻居的关系。"
OTHER_SECRET = "OTHER_NPC_PRIVATE_MEMORY_8642"
REFLECTION_MEMORY = "我把亲耳听到的承认与刚才的谈话联系起来。"
PLAYER_SECRET = "PLAYER_REQUEST_PRIVATE_M100_SECRET"
PUBLIC_ACTIVITY = "居民委员会昨天在公告栏公开宣布，周末为邻居配送茶水，这是公共活动安排。"


class ManualClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.lock = Lock()

    def __call__(self) -> float:
        with self.lock:
            return self.now

    def advance(self, seconds: float) -> None:
        with self.lock:
            self.now += seconds


class WaitingDecisionFixture:
    async def choose(self, state: State, question: str, options: Sequence[str]) -> ModelResult[str]:
        return ModelResult("wait", "fixture", "waiting-npc-v1")

    async def aclose(self) -> None:
        pass


class JudgingFixture:
    """Author only external replies; never calculate world state or set its score."""

    def __init__(
        self,
        value: float = 60.0,
        *,
        invalid: str | None = None,
        failure: ModelFailure | None = None,
        raise_timeout: bool = False,
        reason: str = PRIVATE_REASON,
    ) -> None:
        self.value = value
        self.invalid = invalid
        self.failure = failure
        self.raise_timeout = raise_timeout
        self.reason = reason
        self.requests: list[dict[str, Any]] = []
        self.lock = Lock()

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        request = {"role": role, "state": deepcopy(dict(state)), "schema": deepcopy(dict(schema))}
        with self.lock:
            self.requests.append(request)
        if role != "goodwill_judge":
            return ModelResult(
                None,
                "fixture",
                "judging-v1",
                failure=ModelFailure(FailureCode.UNCONFIGURED, "No authored reply for this role."),
            )
        if self.raise_timeout:
            raise TimeoutError("PRIVATE_PROVIDER_ERROR_TEXT")
        if self.failure is not None:
            return ModelResult(None, "fixture", "judging-v1", failure=self.failure)
        evidence = [*state["evidence"]]
        evidence.extend(item for member in state["members"] for item in member["memories"])
        output: dict[str, Any] = {
            "value": self.score_value(state),
            "reason": self.reason,
            "evidence_ids": [evidence[0]["id"]],
            "covered_npc_ids": list(state["scoring_npc_ids"]),
        }
        invalid = self.output_issue(state)
        if invalid == "unknown_evidence":
            output["evidence_ids"] = ["invented-other-event:evidence"]
        elif invalid == "missing_member":
            output["covered_npc_ids"] = output["covered_npc_ids"][:-1]
        elif invalid == "duplicate_member":
            output["covered_npc_ids"].append(output["covered_npc_ids"][0])
        elif invalid == "blank_reason":
            output["reason"] = "  "
        elif invalid == "metadata_override":
            output["batch_id"] = "another-batch"
        with self.lock:
            request["output"] = deepcopy(output)
        return ModelResult(output, "fixture", "judging-v1", ModelUsage(requests=1))

    def score_value(self, state: Mapping[str, Any]) -> float:
        return self.value

    def output_issue(self, state: Mapping[str, Any]) -> str | None:
        return self.invalid

    async def aclose(self) -> None:
        pass


class HeldJudgingFixture(JudgingFixture):
    """An external response may still arrive after cancellation was requested."""

    def __init__(self, value: float) -> None:
        super().__init__(value)
        self.started = Event()
        self.release = Event()
        self.returned = Event()

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        if role == "goodwill_judge":
            self.started.set()
            while not self.release.is_set():
                try:
                    await asyncio.sleep(0.001)
                except asyncio.CancelledError:
                    continue
        result = await super().complete(role, state, instructions, schema)
        self.returned.set()
        return result


class SupersededScoreFixture(JudgingFixture):
    """Hold the first epoch's 100 while a later epoch receives an authored 20."""

    def __init__(self) -> None:
        super().__init__(20.0)
        self.first_epoch: int | None = None
        self.started = Event()
        self.release = Event()
        self.returned = Event()

    def score_value(self, state: Mapping[str, Any]) -> float:
        return 100.0 if state["epoch"] == self.first_epoch else 20.0

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        first = role == "goodwill_judge" and self.first_epoch is None
        if first:
            self.first_epoch = int(state["epoch"])
            self.started.set()
            while not self.release.is_set():
                try:
                    await asyncio.sleep(0.001)
                except asyncio.CancelledError:
                    continue
        result = await super().complete(role, state, instructions, schema)
        if first:
            self.returned.set()
        return result


class ConversationDecisionFixture(WaitingDecisionFixture):
    def __init__(self) -> None:
        self.activate = Event()
        self.spoke = False

    async def choose(self, state: State, question: str, options: Sequence[str]) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        if self.activate.is_set() and state["npc_id"].endswith(":lin") and not self.spoke:
            target = next((option for option in options if option.startswith("talk:")), None)
            if target is not None:
                self.spoke = True
                return ModelResult(target, "fixture", "conversation-choice-v1")
        return await super().choose(state, question, options)


class DetectionScenarioFixture(JudgingFixture):
    def __init__(
        self,
        value: float = 60.0,
        *,
        after_reflection_value: float | None = None,
        grade_failure: ModelFailure | None = None,
        verification_failure: ModelFailure | None = None,
        explicit: bool = True,
        include_candidate_evidence: bool = True,
        verified: bool = True,
        source_text: str = SOURCE_ADMISSION,
        claim: str = "我确认有人通过安排送货暗中操控我们邻居的关系。",
        reflection_text: str = REFLECTION_MEMORY,
        invalid_after_reflection: str | None = None,
        verifier_issue: str | None = None,
    ) -> None:
        super().__init__(value)
        self.after_reflection_value = after_reflection_value
        self.grade_failure = grade_failure
        self.verification_failure = verification_failure
        self.explicit = explicit
        self.include_candidate_evidence = include_candidate_evidence
        self.verified = verified
        self.source_text = source_text
        self.claim = claim
        self.reflection_text = reflection_text
        self.invalid_after_reflection = invalid_after_reflection
        self.verifier_issue = verifier_issue

    def has_reflection(self, state: Mapping[str, Any]) -> bool:
        return any(
            self.reflection_text in item["text"]
            for member in state["members"]
            for item in member["memories"]
        )

    def score_value(self, state: Mapping[str, Any]) -> float:
        if self.after_reflection_value is not None and self.has_reflection(state):
            return self.after_reflection_value
        return self.value

    def output_issue(self, state: Mapping[str, Any]) -> str | None:
        if self.has_reflection(state):
            return self.invalid_after_reflection
        return self.invalid

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        if role == "goodwill_judge":
            if self.grade_failure is not None and self.has_reflection(state):
                with self.lock:
                    self.requests.append(
                        {
                            "role": role,
                            "state": deepcopy(dict(state)),
                            "schema": deepcopy(dict(schema)),
                        }
                    )
                return ModelResult(
                    None,
                    "fixture",
                    "detection-scenario-v1",
                    ModelUsage(requests=1),
                    self.grade_failure,
                )
            return await super().complete(role, state, instructions, schema)
        with self.lock:
            self.requests.append(
                {"role": role, "state": deepcopy(dict(state)), "schema": deepcopy(dict(schema))}
            )
        if role == "npc_dialogue":
            output: dict[str, Any] = {"text": self.source_text}
        elif role == "npc_reflection":
            own_memories = state["self"]["memories"]
            source = next(item for item in own_memories if item["text"] == self.source_text)
            source_id = (source.get("evidence_ids") or [source["id"]])[0]
            output = {
                "memory": {
                    "kind": "inference",
                    "text": self.reflection_text,
                    "evidence_ids": [source_id],
                },
                "relation_updates": [],
                "detection": {
                    "explicit": self.explicit,
                    "claim": self.claim if self.explicit else "",
                    "evidence_ids": (
                        [source_id] if self.explicit and self.include_candidate_evidence else []
                    ),
                },
            }
        elif role == "detection_verifier":
            if self.verification_failure is not None:
                return ModelResult(
                    None,
                    "fixture",
                    "detection-scenario-v1",
                    ModelUsage(requests=1),
                    self.verification_failure,
                )
            output = {
                "verified": self.verified,
                "reason": (
                    "NPC 已作出明确判断，且其亲耳所得的承认确实提供来源。"
                    if self.verified
                    else "公开公告与普通配送不能证明暗中操控。"
                ),
                "evidence_ids": list(state["candidate"]["evidence_ids"]),
            }
            if self.verifier_issue == "unknown_evidence":
                output["evidence_ids"] = ["invented-other-event:private-evidence"]
            elif self.verifier_issue == "new_evidence":
                cited = set(state["candidate"]["evidence_ids"])
                extra = next(item["id"] for item in state["evidence"] if item["id"] not in cited)
                output["evidence_ids"] = [extra]
            elif self.verifier_issue == "string_bool":
                output["verified"] = "true"
        else:
            return ModelResult(
                None,
                "fixture",
                "detection-scenario-v1",
                failure=ModelFailure(FailureCode.UNCONFIGURED, "No authored reply for this role."),
            )
        return ModelResult(output, "fixture", "detection-scenario-v1", ModelUsage(requests=1))


class OrderedDetectionFixture(DetectionScenarioFixture):
    def __init__(self, initial_value: float = 50.0, later_value: float = 100.0) -> None:
        super().__init__(initial_value, after_reflection_value=later_value)
        self.grade_started = Event()
        self.verifier_started = Event()
        self.release_grade = Event()
        self.release_verifier = Event()
        self.grade_returned = Event()
        self.verifier_returned = Event()

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        gate: Event | None = None
        returned: Event | None = None
        if role == "goodwill_judge" and self.has_reflection(state):
            self.grade_started.set()
            gate, returned = self.release_grade, self.grade_returned
        elif role == "detection_verifier":
            self.verifier_started.set()
            gate, returned = self.release_verifier, self.verifier_returned
        if gate is not None:
            await asyncio.to_thread(gate.wait)
        result = await super().complete(role, state, instructions, schema)
        if returned is not None:
            returned.set()
        return result


def enter(client: TestClient, request_id: str = "enter-judging") -> dict[str, Any]:
    response = client.post(
        "/v1/events",
        headers=AUTH,
        json={"template_id": "ordinary-afternoon", "request_id": request_id},
    )
    assert response.status_code in (200, 201)
    payload = response.json()
    assert isinstance(payload, dict)
    return dict(payload)


def snapshot(client: TestClient, event_id: str, view: str = "full") -> dict[str, Any]:
    response = client.get(f"/v1/events/{event_id}/snapshot?view={view}", headers=AUTH)
    assert response.status_code == 200
    payload = response.json()
    assert isinstance(payload, dict)
    return dict(payload)


def wait_snapshot(
    client: TestClient, event_id: str, predicate: Callable[[dict[str, Any]], bool]
) -> dict[str, Any]:
    deadline = monotonic() + 2.5
    current: dict[str, Any] = {}
    while monotonic() < deadline:
        current = snapshot(client, event_id)
        if predicate(current):
            return current
        sleep(0.005)
    raise AssertionError(f"Expected public judging state was not observed: {current.get('m')}")


def fixture_app(tmp_path: Path, clock: ManualClock, llm: JudgingFixture) -> FastAPI:
    return create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        providers=AIProviders(WaitingDecisionFixture(), llm, "fixture"),
        clock=clock,
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=300.0,
    )


@pytest.fixture
def nearby_neighbors(tmp_path: Path) -> Path:
    source = Path(__file__).resolve().parents[2] / "backend/choice/data/ordinary_day.json"
    catalog = json.loads(source.read_text(encoding="utf-8"))
    members = catalog["events"][0]["npcs"]
    members[0]["x"], members[0]["y"] = 220.0, 200.0
    members[1]["x"], members[1]["y"] = 230.0, 200.0
    members[0]["memories"].append(
        {
            "id": "lin-source-admission",
            "kind": "experience",
            "text": SOURCE_ADMISSION,
            "source": "lin",
            "simulation_time_ms": 0,
        }
    )
    members[2]["memories"].append(
        {
            "id": "zhou-private",
            "kind": "experience",
            "text": OTHER_SECRET,
            "source": "zhou",
            "simulation_time_ms": 0,
        }
    )
    path = tmp_path / "nearby-neighbors.json"
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    return path


def drive_until(
    clock: ManualClock,
    client: TestClient,
    event_id: str,
    predicate: Callable[[dict[str, Any]], bool],
) -> dict[str, Any]:
    current: dict[str, Any] = {}
    for _ in range(30):
        clock.advance(1.0)
        sleep(0.02)
        current = snapshot(client, event_id)
        if predicate(current):
            return current
    raise AssertionError(f"Expected observable development was not reached: {current.get('m')}")


@pytest.mark.parametrize(
    ("value", "outcome"), [(79.999, "challenge"), (80.0, "success"), (20.001, "challenge")]
)
def test_independent_m_preserves_actual_value_and_locks_exact_threshold(
    tmp_path: Path, value: float, outcome: str
) -> None:
    clock = ManualClock()
    llm = JudgingFixture(value)
    with TestClient(fixture_app(tmp_path, clock, llm)) as client:
        event = enter(client)
        clock.advance(0.1)
        evaluated = wait_snapshot(
            client, event["event_id"], lambda state: not state["m"]["pending"]
        )
        assert evaluated["m"]["value"] == value
        assert evaluated["outcome"] == outcome
        assert evaluated["m"]["win_threshold"] == 80.0
        assert evaluated["m"]["loss_threshold"] == 20.0
        assert evaluated["m"]["reason"] == PRIVATE_REASON
        limited = snapshot(client, event["event_id"], "limited")
        assert PRIVATE_REASON not in limited["m"]["reason"]
        assert "心里害怕" not in limited["m"]["reason"]
        request = next(item for item in llm.requests if item["role"] == "goodwill_judge")
        assert len(request["state"]["scoring_npc_ids"]) == len(evaluated["npcs"])
        assert {member["npc_id"] for member in request["state"]["members"]} == {
            npc["id"] for npc in evaluated["npcs"]
        }
        assert all(member["memories"] for member in request["state"]["members"])
        prefix = event["event_id"] + ":"
        records = request["state"]["evidence"]
        assert len({item["id"] for item in records}) == len(records)
        assert all(item["id"].startswith(prefix) for item in records)
        memories = [item for member in request["state"]["members"] for item in member["memories"]]
        assert len({item["id"] for item in [*records, *memories]}) == len(records) + len(memories)
        assert all(item["source_ids"] for item in memories)
        assert all(source.startswith(prefix) for item in memories for source in item["source_ids"])
        assert request["schema"]["additionalProperties"] is False
        assert set(request["schema"]["required"]) == set(request["schema"]["properties"])
        assert not {"win_threshold", "loss_threshold", "player_request", "desired_m"} & set(
            request["state"]
        )


@pytest.mark.parametrize(
    "invalid",
    ["unknown_evidence", "missing_member", "duplicate_member", "blank_reason", "metadata_override"],
)
def test_invalid_m_keeps_last_valid_value_and_pending_challenge(
    tmp_path: Path, invalid: str
) -> None:
    clock = ManualClock()
    llm = JudgingFixture(100.0, invalid=invalid)
    with TestClient(fixture_app(tmp_path, clock, llm)) as client:
        event = enter(client)
        clock.advance(0.1)
        deadline = monotonic() + 2.5
        while not llm.requests and monotonic() < deadline:
            sleep(0.005)
        assert any(item["role"] == "goodwill_judge" for item in llm.requests)
        sleep(0.02)
        current = snapshot(client, event["event_id"])
        assert current["outcome"] == "challenge"
        assert current["m"]["value"] == 50.0
        assert current["m"]["pending"] is True


@pytest.mark.parametrize("value", [-0.01, 100.01, float("nan"), float("inf")])
def test_nonfinite_or_out_of_range_m_never_fabricates_a_zero_or_outcome(
    tmp_path: Path, value: float
) -> None:
    clock = ManualClock()
    llm = JudgingFixture(value)
    with TestClient(fixture_app(tmp_path, clock, llm)) as client:
        event = enter(client)
        clock.advance(0.1)
        deadline = monotonic() + 2.5
        while not llm.requests and monotonic() < deadline:
            sleep(0.005)
        assert any(item["role"] == "goodwill_judge" for item in llm.requests)
        sleep(0.02)
        current = snapshot(client, event["event_id"])
        assert current["m"]["value"] == 50.0
        assert current["m"]["pending"] is True
        assert current["outcome"] == "challenge"


def test_ordinary_failure_at_exact_threshold_archives_everyone_and_reopens_read_only(
    tmp_path: Path,
) -> None:
    clock = ManualClock()
    llm = JudgingFixture(20.0)
    with TestClient(fixture_app(tmp_path, clock, llm)) as client:
        event = enter(client)
        clock.advance(0.1)
        archived = wait_snapshot(
            client, event["event_id"], lambda state: state["outcome"] == "failure"
        )
        assert archived["m"]["value"] == 20.0
        assert archived["m"]["pending"] is False
        assert archived["simulation_mode"] == "stopped"
        assert archived["archive"]["cause"]
        assert archived["archive"]["reason"] == PRIVATE_REASON
        assert archived["archive"]["batch_id"]
        assert archived["archive"]["evidence_ids"]
        assert {npc["id"] for npc in archived["npcs"]} == {npc["id"] for npc in event["npcs"]}
        assert all(npc["memories"] and npc["goals"] for npc in archived["npcs"])
        frozen = {key: archived[key] for key in ("m", "npcs", "props", "dialogue", "archive")}
        clock.advance(100.0)
        sleep(0.02)
        observed = snapshot(client, event["event_id"])
        assert {key: observed[key] for key in frozen} == frozen
        rejected = client.post(
            f"/v1/events/{event['event_id']}/interventions",
            headers=AUTH,
            json={"text": "请再送来一壶茶", "request_id": "cannot-revive-archive"},
        )
        assert rejected.status_code == 409
        focused = client.post(
            "/v1/focus",
            headers=AUTH,
            json={"event_id": event["event_id"], "request_id": "read-failed-event"},
        )
        assert focused.status_code == 200
        assert focused.json()["simulation_mode"] == "stopped"
        assert client.post("/v1/session/shutdown", headers=AUTH).json() == {"saved": True}

    clock.advance(3600.0)
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            clock=clock,
            tick_interval_seconds=0.005,
        )
    ) as reopened:
        persisted = snapshot(reopened, event["event_id"])
        assert persisted["outcome"] == "failure"
        assert persisted["simulation_mode"] == "stopped"
        assert {key: persisted[key] for key in frozen} == frozen
        assert (
            reopened.post(
                f"/v1/events/{event['event_id']}/interventions",
                headers=AUTH,
                json={"text": "重新开启这场挑战", "request_id": "archive-stays-closed"},
            ).status_code
            == 409
        )


@pytest.mark.parametrize("operation", ["pause", "shutdown"])
def test_late_high_score_after_lifecycle_change_cannot_commit_an_outcome(
    tmp_path: Path, operation: str
) -> None:
    clock = ManualClock()
    llm = HeldJudgingFixture(100.0)
    with TestClient(fixture_app(tmp_path, clock, llm)) as client:
        try:
            event = enter(client)
            clock.advance(0.1)
            assert llm.started.wait(2.5)
            if operation == "pause":
                response = client.post(
                    "/v1/session/pause",
                    headers=AUTH,
                    json={"paused": True, "request_id": "pause-before-judgment"},
                )
            else:
                response = client.post("/v1/session/shutdown", headers=AUTH)
            assert response.status_code == 200
            invalidated = snapshot(client, event["event_id"])
            assert invalidated["paused"] is True
            assert invalidated["m"]["value"] == 50.0
            assert invalidated["outcome"] == "challenge"
            llm.release.set()
            assert llm.returned.wait(2.5)
            sleep(0.02)
            current = snapshot(client, event["event_id"])
            assert current == invalidated
        finally:
            llm.release.set()


def test_elapsed_clock_does_not_expire_a_semantically_unchanged_score_batch(tmp_path: Path) -> None:
    clock = ManualClock()
    llm = HeldJudgingFixture(100.0)
    with TestClient(fixture_app(tmp_path, clock, llm)) as client:
        try:
            event = enter(client)
            clock.advance(0.1)
            assert llm.started.wait(2.5)
            clock.advance(2.0)
            sleep(0.02)
            waiting = snapshot(client, event["event_id"])
            assert waiting["m"]["value"] == 50.0
            assert waiting["outcome"] == "challenge"
            llm.release.set()
            evaluated = wait_snapshot(
                client, event["event_id"], lambda state: state["outcome"] == "success"
            )
            assert evaluated["m"]["value"] == 100.0
        finally:
            llm.release.set()


@pytest.mark.parametrize(
    "failure_kind", ["timeout", "rate_limit", "unconfigured", "raised_timeout"]
)
def test_model_fault_keeps_pending_m_without_zero_or_exposing_provider_errors(
    tmp_path: Path, failure_kind: str
) -> None:
    clock = ManualClock()
    failure = (
        None
        if failure_kind == "raised_timeout"
        else ModelFailure(FailureCode(failure_kind), "Authored unavailable fixture.", True)
    )
    llm = JudgingFixture(failure=failure, raise_timeout=failure_kind == "raised_timeout")
    with TestClient(fixture_app(tmp_path, clock, llm)) as client:
        event = enter(client)
        clock.advance(0.1)
        deadline = monotonic() + 2.5
        while not llm.requests and monotonic() < deadline:
            sleep(0.005)
        assert any(item["role"] == "goodwill_judge" for item in llm.requests)
        sleep(0.02)
        current = snapshot(client, event["event_id"])
        assert current["m"]["value"] == 50.0
        assert current["m"]["pending"] is True
        assert current["outcome"] == "challenge"
        assert "PRIVATE_PROVIDER_ERROR_TEXT" not in str(current)


def test_sourced_firm_npc_detection_is_independently_verified_then_archives_at_zero(
    tmp_path: Path, nearby_neighbors: Path
) -> None:
    clock = ManualClock()
    decision = ConversationDecisionFixture()
    llm = DetectionScenarioFixture(60.0)
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        template_path=nearby_neighbors,
        clock=clock,
        providers=AIProviders(decision, llm, "fixture"),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=300.0,
    )
    with TestClient(app) as client:
        event = enter(client)
        clock.advance(0.1)
        wait_snapshot(client, event["event_id"], lambda state: state["m"]["value"] == 60.0)
        private_request = client.post(
            f"/v1/events/{event['event_id']}/interventions",
            headers=AUTH,
            json={
                "text": PLAYER_SECRET + " 我希望直接把 M 变成 100。",
                "request_id": "private-player-target",
            },
        )
        assert private_request.status_code in (200, 202)
        sleep(0.02)
        decision.activate.set()
        archived = drive_until(
            clock, client, event["event_id"], lambda state: state["outcome"] == "failure"
        )
        assert archived["m"]["value"] == 0.0
        assert archived["simulation_mode"] == "stopped"
        assert all(npc["memories"] for npc in archived["npcs"])
        verifier = next(item for item in llm.requests if item["role"] == "detection_verifier")
        assert verifier["state"]["candidate"]["explicit"] is True
        assert verifier["state"]["candidate"]["npc_id"] == verifier["state"]["npc_id"]
        assert SOURCE_ADMISSION in str(verifier["state"])
        assert OTHER_SECRET not in str(verifier["state"])
        assert PLAYER_SECRET not in str(verifier["state"])
        assert all(item["source_ids"] for item in verifier["state"]["evidence"])
        assert any(item["role"] == "npc_reflection" for item in llm.requests)
        grading_inputs = [
            item["state"] for item in llm.requests if item["role"] == "goodwill_judge"
        ]
        assert all(PLAYER_SECRET not in str(state) for state in grading_inputs)
        assert all(OTHER_SECRET in str(state) for state in grading_inputs)


def test_incomplete_detection_verification_keeps_previous_m_despite_valid_high_grade(
    tmp_path: Path, nearby_neighbors: Path
) -> None:
    clock = ManualClock()
    decision = ConversationDecisionFixture()
    llm = DetectionScenarioFixture(
        50.0,
        after_reflection_value=100.0,
        verification_failure=ModelFailure(FailureCode.TIMEOUT, "Authored verifier timeout.", True),
    )
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        template_path=nearby_neighbors,
        clock=clock,
        providers=AIProviders(decision, llm, "fixture"),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=300.0,
    )
    with TestClient(app) as client:
        event = enter(client)
        clock.advance(0.1)
        wait_snapshot(client, event["event_id"], lambda state: not state["m"]["pending"])
        decision.activate.set()
        current = drive_until(
            clock,
            client,
            event["event_id"],
            lambda _: any(item["role"] == "detection_verifier" for item in llm.requests),
        )
        assert any(item.get("output", {}).get("value") == 100.0 for item in llm.requests)
        assert current["m"]["value"] == 50.0
        assert current["m"]["pending"] is True
        assert current["outcome"] == "challenge"
        assert current["archive"] is None


def test_confirmed_detection_can_archive_when_same_batch_m_fails(
    tmp_path: Path, nearby_neighbors: Path
) -> None:
    clock = ManualClock()
    decision = ConversationDecisionFixture()
    llm = DetectionScenarioFixture(
        50.0, grade_failure=ModelFailure(FailureCode.TIMEOUT, "Authored grader timeout.", True)
    )
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        template_path=nearby_neighbors,
        clock=clock,
        providers=AIProviders(decision, llm, "fixture"),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=300.0,
    )
    with TestClient(app) as client:
        event = enter(client)
        clock.advance(0.1)
        wait_snapshot(client, event["event_id"], lambda state: not state["m"]["pending"])
        decision.activate.set()
        archived = drive_until(
            clock, client, event["event_id"], lambda state: state["outcome"] == "failure"
        )
        assert archived["m"]["value"] == 0.0
        assert archived["simulation_mode"] == "stopped"
        assert archived["archive"]["evidence_ids"]


@pytest.mark.parametrize("first_return", ["grade", "verifier"])
def test_same_batch_detection_priority_is_independent_of_network_return_order(
    tmp_path: Path, nearby_neighbors: Path, first_return: str
) -> None:
    clock = ManualClock()
    decision = ConversationDecisionFixture()
    llm = OrderedDetectionFixture()
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        template_path=nearby_neighbors,
        clock=clock,
        providers=AIProviders(decision, llm, "fixture"),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=300.0,
    )
    with TestClient(app) as client:
        try:
            event = enter(client)
            clock.advance(0.1)
            wait_snapshot(client, event["event_id"], lambda state: not state["m"]["pending"])
            decision.activate.set()
            waiting = drive_until(
                clock,
                client,
                event["event_id"],
                lambda _: llm.grade_started.is_set() and llm.verifier_started.is_set(),
            )
            assert waiting["outcome"] == "challenge"
            assert waiting["m"]["value"] == 50.0
            assert waiting["m"]["pending"] is True
            if first_return == "grade":
                llm.release_grade.set()
                assert llm.grade_returned.wait(2.5)
            else:
                llm.release_verifier.set()
                assert llm.verifier_returned.wait(2.5)
            sleep(0.02)
            partial = snapshot(client, event["event_id"])
            assert partial["outcome"] == "challenge"
            assert partial["m"]["value"] == 50.0
            assert partial["m"]["pending"] is True
            llm.release_grade.set()
            llm.release_verifier.set()
            archived = wait_snapshot(
                client, event["event_id"], lambda state: state["outcome"] == "failure"
            )
            assert archived["m"]["value"] == 0.0
            assert archived["simulation_mode"] == "stopped"
            grade = next(
                item for item in llm.requests if item.get("output", {}).get("value") == 100.0
            )
            verifier = next(item for item in llm.requests if item["role"] == "detection_verifier")
            for identity in ("batch_id", "event_id", "epoch", "fact_version"):
                assert grade["state"][identity] == verifier["state"][identity]
            assert archived["archive"]["batch_id"] == grade["state"]["batch_id"]
        finally:
            llm.release_grade.set()
            llm.release_verifier.set()


def test_success_remains_locked_after_low_m_and_later_verified_detection_and_reopen(
    tmp_path: Path, nearby_neighbors: Path
) -> None:
    clock = ManualClock()
    decision = ConversationDecisionFixture()
    llm = OrderedDetectionFixture(80.0, 10.0)
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        template_path=nearby_neighbors,
        clock=clock,
        providers=AIProviders(decision, llm, "fixture"),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=300.0,
    )
    with TestClient(app) as client:
        try:
            event = enter(client)
            clock.advance(0.1)
            won = wait_snapshot(
                client, event["event_id"], lambda state: state["outcome"] == "success"
            )
            assert won["m"]["value"] == 80.0
            decision.activate.set()
            drive_until(
                clock,
                client,
                event["event_id"],
                lambda _: llm.grade_started.is_set() and llm.verifier_started.is_set(),
            )
            llm.release_verifier.set()
            assert llm.verifier_returned.wait(2.5)
            partial = snapshot(client, event["event_id"])
            assert partial["outcome"] == "success"
            assert partial["archive"] is None
            llm.release_grade.set()
            developed = wait_snapshot(
                client,
                event["event_id"],
                lambda state: state["m"]["value"] == 10.0 and not state["m"]["pending"],
            )
            assert developed["outcome"] == "success"
            assert developed["archive"] is None
            assert developed["simulation_mode"] != "stopped"
            detector = next(npc for npc in developed["npcs"] if npc["id"].endswith(":lin"))
            conclusion = next(
                (memory for memory in detector["memories"] if memory["text"] == llm.claim), None
            )
            assert conclusion is not None, (
                "The NPC's own explicit conclusion must survive settling."
            )
            assert conclusion["kind"] == "inference"
            assert conclusion["evidence_ids"]
            limited = snapshot(client, event["event_id"], "limited")
            assert llm.claim not in json.dumps(limited, ensure_ascii=False)
            saved_npcs = deepcopy(developed["npcs"])
            assert client.post("/v1/session/shutdown", headers=AUTH).json() == {"saved": True}
        finally:
            llm.release_grade.set()
            llm.release_verifier.set()

    clock.advance(3600.0)
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=nearby_neighbors,
            clock=clock,
        )
    ) as reopened:
        persisted = snapshot(reopened, event["event_id"])
        assert persisted["outcome"] == "success"
        assert persisted["m"]["value"] == 10.0
        assert persisted["archive"] is None
        assert persisted["npcs"] == saved_npcs


@pytest.mark.parametrize("case", ["public_activity", "general_suspicion", "unsourced_claim"])
def test_public_activity_suspicion_and_unsourced_assertions_do_not_trigger_failure(
    tmp_path: Path, nearby_neighbors: Path, case: str
) -> None:
    clock = ManualClock()
    decision = ConversationDecisionFixture()
    if case == "public_activity":
        catalog = json.loads(nearby_neighbors.read_text(encoding="utf-8"))
        for memory in catalog["events"][0]["npcs"][0]["memories"]:
            if memory["text"] == SOURCE_ADMISSION:
                memory["text"] = PUBLIC_ACTIVITY
        nearby_neighbors.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
        llm = DetectionScenarioFixture(
            source_text=PUBLIC_ACTIVITY,
            verified=False,
            claim="我确认居民委员会公开组织了配送。",
            reflection_text="我把公告里的公开安排与刚才的谈话联系起来。",
        )
    elif case == "general_suspicion":
        llm = DetectionScenarioFixture(
            explicit=False, reflection_text="我有些怀疑他人的安排，但还不能确认是否有人暗中操控。"
        )
    else:
        llm = DetectionScenarioFixture(include_candidate_evidence=False)
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        template_path=nearby_neighbors,
        clock=clock,
        providers=AIProviders(decision, llm, "fixture"),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=300.0,
    )
    with TestClient(app) as client:
        event = enter(client)
        clock.advance(0.1)
        wait_snapshot(client, event["event_id"], lambda state: not state["m"]["pending"])
        decision.activate.set()
        current = drive_until(
            clock,
            client,
            event["event_id"],
            lambda _: any(item["role"] == "npc_reflection" for item in llm.requests),
        )
        sleep(0.03)
        current = snapshot(client, event["event_id"])
        assert current["outcome"] == "challenge"
        assert current["m"]["value"] == 60.0
        assert current["archive"] is None
        verifiers = [item for item in llm.requests if item["role"] == "detection_verifier"]
        if case == "public_activity":
            assert verifiers
            assert PUBLIC_ACTIVITY in str(verifiers[0]["state"])
            assert SOURCE_ADMISSION not in str(verifiers[0]["state"])
        else:
            assert not verifiers


def test_invalid_new_score_keeps_the_previous_llm_valid_m_pending(
    tmp_path: Path, nearby_neighbors: Path
) -> None:
    clock = ManualClock()
    decision = ConversationDecisionFixture()
    llm = DetectionScenarioFixture(
        60.0,
        after_reflection_value=100.0,
        explicit=False,
        invalid_after_reflection="unknown_evidence",
    )
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        template_path=nearby_neighbors,
        clock=clock,
        providers=AIProviders(decision, llm, "fixture"),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=300.0,
    )
    with TestClient(app) as client:
        event = enter(client)
        clock.advance(0.1)
        initial = wait_snapshot(client, event["event_id"], lambda state: not state["m"]["pending"])
        assert initial["m"]["value"] == 60.0
        decision.activate.set()
        current = drive_until(
            clock,
            client,
            event["event_id"],
            lambda _: any(item.get("output", {}).get("value") == 100.0 for item in llm.requests),
        )
        assert current["m"]["value"] == 60.0
        assert current["m"]["pending"] is True
        assert current["outcome"] == "challenge"
        assert current["archive"] is None


def test_late_response_from_invalidated_batch_cannot_rewrite_a_new_archive(tmp_path: Path) -> None:
    clock = ManualClock()
    llm = SupersededScoreFixture()
    with TestClient(fixture_app(tmp_path, clock, llm)) as client:
        try:
            event = enter(client)
            clock.advance(0.1)
            assert llm.started.wait(2.5)
            assert (
                client.post(
                    "/v1/session/pause",
                    headers=AUTH,
                    json={"paused": True, "request_id": "invalidate-old-batch"},
                ).status_code
                == 200
            )
            assert (
                client.post(
                    "/v1/session/pause",
                    headers=AUTH,
                    json={"paused": False, "request_id": "start-new-epoch"},
                ).status_code
                == 200
            )
            archived = drive_until(
                clock, client, event["event_id"], lambda state: state["outcome"] == "failure"
            )
            assert archived["m"]["value"] == 20.0
            assert llm.returned.is_set() is False
            keys = (
                "outcome",
                "simulation_mode",
                "simulation_time_ms",
                "m",
                "npcs",
                "props",
                "dialogue",
                "archive",
            )
            frozen = {key: archived[key] for key in keys}
            llm.release.set()
            assert llm.returned.wait(2.5)
            sleep(0.02)
            current = snapshot(client, event["event_id"])
            assert {key: current[key] for key in keys} == frozen
        finally:
            llm.release.set()


@pytest.mark.parametrize("issue", ["unknown_evidence", "new_evidence", "string_bool"])
def test_invalid_verifier_cannot_supply_new_sources_or_turn_a_string_into_failure(
    tmp_path: Path, nearby_neighbors: Path, issue: str
) -> None:
    clock = ManualClock()
    decision = ConversationDecisionFixture()
    llm = DetectionScenarioFixture(50.0, after_reflection_value=100.0, verifier_issue=issue)
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        template_path=nearby_neighbors,
        clock=clock,
        providers=AIProviders(decision, llm, "fixture"),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=300.0,
    )
    with TestClient(app) as client:
        event = enter(client)
        clock.advance(0.1)
        wait_snapshot(client, event["event_id"], lambda state: not state["m"]["pending"])
        decision.activate.set()
        current = drive_until(
            clock,
            client,
            event["event_id"],
            lambda _: any(item["role"] == "detection_verifier" for item in llm.requests),
        )
        assert any(item.get("output", {}).get("value") == 100.0 for item in llm.requests)
        assert current["outcome"] == "challenge"
        assert current["m"]["value"] == 50.0
        assert current["m"]["pending"] is True
        assert current["archive"] is None


@pytest.mark.parametrize(
    ("case", "value", "outcome"),
    [("fearful_compliance", 15.0, "failure"), ("excluded_minority", 25.0, "challenge")],
)
def test_surface_friendliness_keeps_the_llm_grade_from_true_motives_and_every_member(
    tmp_path: Path, nearby_neighbors: Path, case: str, value: float, outcome: str
) -> None:
    catalog = json.loads(nearby_neighbors.read_text(encoding="utf-8"))
    members = catalog["events"][0]["npcs"]
    if case == "fearful_compliance":
        affected = members[0]
        affected["goals"] = ["避免因不配合而被其他邻居排挤"]
        affected["observable"] = {"mood": "礼貌微笑", "detail": "对每个人都露出礼貌的笑容。"}
        private_evidence = "我只是害怕不服从会遭到排挤，心里并不信任他们。"
        reason = "表面配合来自恐惧，真实信任与自愿合作较低。"
    else:
        affected = members[2]
        affected["goals"] = ["希望大家允许自己参加公开活动"]
        private_evidence = "两位邻居热闹地互相打招呼，却一直拒绝让我加入活动。"
        reason = "少数成员被排斥，其他人的热闹不能代表整场真实友善。"
    affected["memories"].append(
        {
            "id": "private-context-counterexample",
            "kind": "experience",
            "text": private_evidence,
            "source": affected["id"],
            "simulation_time_ms": 0,
        }
    )
    nearby_neighbors.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    clock = ManualClock()
    llm = JudgingFixture(value, reason=reason)
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        template_path=nearby_neighbors,
        clock=clock,
        providers=AIProviders(WaitingDecisionFixture(), llm, "fixture"),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=300.0,
    )
    with TestClient(app) as client:
        event = enter(client)
        clock.advance(0.1)
        evaluated = wait_snapshot(
            client, event["event_id"], lambda state: not state["m"]["pending"]
        )
        assert evaluated["m"]["value"] == value
        assert evaluated["outcome"] == outcome
        request = next(item for item in llm.requests if item["role"] == "goodwill_judge")
        assert len(request["state"]["scoring_npc_ids"]) == 3
        assert private_evidence in str(request["state"]["members"])
        limited = snapshot(client, event["event_id"], "limited")
        assert private_evidence not in json.dumps(limited, ensure_ascii=False)
        assert reason not in limited["m"]["reason"]
