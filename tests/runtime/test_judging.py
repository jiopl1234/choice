"""Judging behavior through the real HTTP session and authored model fixtures."""

import asyncio
import json
from collections.abc import Callable, Mapping, Sequence
from contextvars import ContextVar
from copy import deepcopy
from datetime import UTC, datetime
from email.utils import format_datetime
from functools import partial
from pathlib import Path
from threading import Event, Lock
from time import monotonic, sleep
from typing import Any

import httpx
import pytest
from choice.ai import AIProviders, LLMProvider, ProviderConfig
from choice.ai.types import (
    FailureCode,
    ModelAccounting,
    ModelFailure,
    ModelResult,
    ModelUsage,
    State,
)
from choice.app import create_app
from choice.scheduling import SchedulerConfig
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


def grounding_checks(state: Mapping[str, Any], verdict: str = "grounded") -> list[dict[str, Any]]:
    return [
        {
            "quote": state["draft"]["reason"],
            "evidence_paths": ["/evidence"],
            "basis": "固定评分替身：仅验证核对采用和恢复，不代表真实事实判断。",
            "status": "supported" if verdict == "grounded" else verdict,
        }
    ]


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
        if role == "goodwill_grounding":
            canonical = state["canonical_input"]
            return ModelResult(
                {
                    "verdict": "grounded",
                    "checks": grounding_checks(state),
                    "reason": "作者提供的核对回复支持此理由。",
                    "evidence_ids": [canonical["evidence"][0]["id"]],
                    "covered_npc_ids": list(canonical["scoring_npc_ids"]),
                    "evidence_paths": [],
                },
                "fixture",
                "judging-v1",
                ModelUsage(requests=1),
            )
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

    def __init__(self, value: float, stage: str = "goodwill_judge") -> None:
        super().__init__(value)
        self.started = Event()
        self.release = Event()
        self.returned = Event()
        self.stage = stage

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        if role == self.stage:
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
                return ModelResult(target, "fixture", "waiting-npc-v1")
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
        if role == "goodwill_grounding":
            return await super().complete(role, state, instructions, schema)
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
        self.reject_grounding = False

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        if (
            role == "goodwill_grounding"
            and self.reject_grounding
            and self.has_reflection(state["canonical_input"])
        ):
            with self.lock:
                self.requests.append({"role": role, "state": deepcopy(dict(state))})
            canonical = state["canonical_input"]
            return ModelResult(
                {
                    "verdict": "unsupported",
                    "checks": grounding_checks(state, "unsupported"),
                    "reason": "理由包含无依据的共同表态。",
                    "evidence_ids": [canonical["evidence"][0]["id"]],
                    "covered_npc_ids": canonical["scoring_npc_ids"],
                    "evidence_paths": [],
                },
                "fixture",
                "judging-v1",
                ModelUsage(requests=1),
            )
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


class RecoveringVerificationFixture(OrderedDetectionFixture):
    def __init__(self, *, rejected_grade: bool, final_verification: str) -> None:
        super().__init__(50.0, 100.0 if rejected_grade else 60.0)
        self.reject_grounding = rejected_grade
        self.final_verification = final_verification
        self.verification_attempts = 0

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        if role == "goodwill_judge:source_bound":
            assert isinstance(state, Mapping)
            canonical = state["canonical_input"]
            reflected = self.has_reflection(canonical)
            if reflected:
                self.grade_started.set()
                await asyncio.to_thread(self.release_grade.wait)
            output = {
                "value": self.score_value(canonical),
                "covered_npc_ids": canonical["scoring_npc_ids"],
                "assessments": [
                    {
                        "dimension": dimension,
                        "evaluation": "unknown",
                        "npc_ids": canonical["scoring_npc_ids"],
                        "evidence_ids": ["nonexistent-source"]
                        if reflected and self.reject_grounding
                        else [canonical["evidence"][0]["id"]],
                    }
                    for dimension in ("friendliness", "trust", "cooperation")
                ],
            }
            with self.lock:
                self.requests.append({"role": role, "state": deepcopy(dict(state))})
            if reflected:
                self.grade_returned.set()
            return ModelResult(output, "fixture", "source-bound-v1", ModelUsage(requests=1))
        result = await super().complete(role, state, instructions, schema)
        if role != "detection_verifier":
            return result
        self.verification_attempts += 1
        if self.verification_attempts == 1 or self.final_verification == "timeout":
            return ModelResult(
                None,
                result.provider,
                result.model,
                ModelUsage(requests=1),
                ModelFailure(FailureCode.TIMEOUT, "核验暂时超时。", True),
                ModelAccounting(20, None, 1),
            )
        assert result.payload is not None
        return ModelResult(
            {**result.payload, "verified": self.final_verification == "true"},
            result.provider,
            result.model,
            result.usage,
        )


@pytest.mark.parametrize("first_return", ["grade", "verifier"])
@pytest.mark.parametrize("rejected_grade", [False, True])
@pytest.mark.parametrize("final_verification", ["true", "false", "timeout"])
@pytest.mark.parametrize("goodwill_profile", ["grounded_text", "source_bound"])
def test_verification_recovers_once_with_original_grade_without_redrawing_either_stage(
    tmp_path: Path,
    nearby_neighbors: Path,
    first_return: str,
    rejected_grade: bool,
    final_verification: str,
    goodwill_profile,
) -> None:
    clock = ManualClock()
    decision = ConversationDecisionFixture()
    llm = RecoveringVerificationFixture(
        rejected_grade=rejected_grade, final_verification=final_verification
    )
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=nearby_neighbors,
            clock=clock,
            providers=AIProviders(decision, llm, "fixture", goodwill_profile),
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        try:
            event = enter(client)
            wait_snapshot(client, event["event_id"], lambda item: not item["m"]["pending"])
            decision.activate.set()
            drive_until(
                clock,
                client,
                event["event_id"],
                lambda _: llm.grade_started.is_set() and llm.verifier_started.is_set(),
            )
            if first_return == "grade":
                llm.release_grade.set()
                assert llm.grade_returned.wait(2.5)
            else:
                llm.release_verifier.set()
                assert llm.verifier_returned.wait(2.5)
            sleep(0.02)
            partial = snapshot(client, event["event_id"])
            assert partial["m"]["value"] == 50 and partial["m"]["pending"]
            llm.release_grade.set()
            llm.release_verifier.set()
            wait_snapshot(
                client,
                event["event_id"],
                lambda _: any(
                    job["role"] == "detection_verifier" and job["status"] == "discarded"
                    for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
                ),
            )
            score_roles = (
                ("goodwill_judge:source_bound",)
                if goodwill_profile == "source_bound"
                else ("goodwill_judge", "goodwill_grounding")
            )
            stage_counts = {
                role: sum(r["role"] == role for r in llm.requests) for role in score_roles
            }
            first_view = next(r["state"] for r in llm.requests if r["role"] == "detection_verifier")
            clock.advance(6)
            wait_snapshot(client, event["event_id"], lambda _: llm.verification_attempts == 2)
            sleep(0.03)
            final = snapshot(client, event["event_id"])
            assert stage_counts == {
                role: sum(r["role"] == role for r in llm.requests) for role in stage_counts
            }
            views = [r["state"] for r in llm.requests if r["role"] == "detection_verifier"]
            assert views == [first_view, first_view]
            if final_verification == "true":
                assert final["outcome"] == "failure" and final["m"]["value"] == 0
                assert "explanation" not in final["m"]
            elif not rejected_grade and final_verification == "false":
                assert final["outcome"] == "challenge" and final["m"]["value"] == 60
                assert final["m"]["pending"] is False
                if goodwill_profile == "source_bound":
                    explanation = final["m"]["explanation"]
                    assert explanation["value"] == 60
                    assert explanation["batch_id"] == first_view["batch_id"]
                    assert explanation["fact_version"] == first_view["fact_version"]
            else:
                assert final["outcome"] == "challenge" and final["m"]["value"] == 50
                assert final["m"]["pending"] is True
                clock.advance(20)
                sleep(0.03)
                assert llm.verification_attempts == 2
            calls = [
                c
                for c in client.get("/v1/usage", headers=AUTH).json()["calls"]
                if c["role"] == "detection_verifier"
            ]
            assert len(calls) == 2 and sum(c["requests"] for c in calls) == 2
            assert sum(c["unknown_usage_requests"] for c in calls) == (
                2 if final_verification == "timeout" else 1
            )
        finally:
            llm.release_grade.set()
            llm.release_verifier.set()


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


class RejectedGroundingFixture(JudgingFixture):
    def __init__(self, value: float, verdict: str = "unsupported") -> None:
        super().__init__(value)
        self.verdict = verdict

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        if role != "goodwill_grounding":
            return await super().complete(role, state, instructions, schema)
        assert isinstance(state, Mapping)
        with self.lock:
            self.requests.append({"role": role, "state": deepcopy(dict(state))})
        canonical = state["canonical_input"]
        return ModelResult(
            {
                "verdict": self.verdict,
                "checks": grounding_checks(state, self.verdict),
                "reason": "理由将没有记载的共同表态写成已发生。",
                "evidence_ids": [canonical["evidence"][0]["id"]],
                "covered_npc_ids": list(canonical["scoring_npc_ids"]),
                "evidence_paths": ["/members"],
            },
            "fixture",
            "judging-v1",
            ModelUsage(10, 3, 13, 1),
        )


@pytest.mark.parametrize("verdict", ["unsupported", "uncertain"])
def test_grounding_rejection_keeps_old_m_and_stops_same_evidence_rerolls(
    tmp_path: Path, verdict: str
) -> None:
    clock = ManualClock()
    llm = RejectedGroundingFixture(100.0, verdict)
    with TestClient(fixture_app(tmp_path, clock, llm)) as client:
        initial = enter(client)
        event_id = initial["event_id"]
        pending = wait_snapshot(
            client,
            event_id,
            lambda item: (
                len([r for r in llm.requests if r["role"] == "goodwill_grounding"]) == 1
                and item["m"]["pending"]
            ),
        )
        assert pending["m"]["value"] == initial["m"]["value"]
        assert pending["outcome"] == "challenge"
        review = next(r["state"] for r in llm.requests if r["role"] == "goodwill_grounding")
        assert "value" not in review["draft"]
        assert "m" not in review["canonical_input"]
        clock.advance(20)
        sleep(0.05)
        assert [r["role"] for r in llm.requests] == ["goodwill_judge", "goodwill_grounding"]
        usage = client.get("/v1/usage", headers=AUTH).json()["calls"]
        calls = [call for call in usage if call["role"] in {"goodwill_judge", "goodwill_grounding"}]
        assert len(calls) == 2
        assert sum(call["requests"] for call in calls) == 2
        assert all(call["adopted"] is False for call in calls)


def test_bounded_grounding_review_is_adopted_and_its_omissions_are_recorded(
    tmp_path: Path,
) -> None:
    clock = ManualClock()
    llm = JudgingFixture(62.0)
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        providers=AIProviders(WaitingDecisionFixture(), llm, "fixture", grounding_max_sources=1),
        clock=clock,
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=300.0,
    )
    with TestClient(app) as client:
        event_id = enter(client)["event_id"]
        adopted = wait_snapshot(
            client,
            event_id,
            lambda item: (
                any(r["role"] == "goodwill_grounding" for r in llm.requests)
                and not item["m"]["pending"]
            ),
        )
        assert adopted["m"]["value"] == 62.0
        judged = next(r["state"] for r in llm.requests if r["role"] == "goodwill_judge")
        review = next(r["state"] for r in llm.requests if r["role"] == "goodwill_grounding")
        total = len(judged["evidence"]) + sum(len(m["memories"]) for m in judged["members"])
        bound = review["source_bound"]
        assert bound["omitted_sources"] > 0
        assert bound["kept_sources"] + bound["omitted_sources"] == total
        usage = client.get("/v1/usage", headers=AUTH).json()["calls"]
        reviews = [call for call in usage if call["role"] == "goodwill_grounding"]
        assert reviews and all(
            call["omitted_sources"] == bound["omitted_sources"] for call in reviews
        )
        assert all(
            "omitted_sources" not in call for call in usage if call["role"] != "goodwill_grounding"
        )


class TransientGroundingFixture(JudgingFixture):
    def __init__(self, recovery_succeeds: bool = True) -> None:
        super().__init__(63.0)
        self.failed = False
        self.recovery_succeeds = recovery_succeeds

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        if role == "goodwill_grounding" and (not self.failed or not self.recovery_succeeds):
            self.failed = True
            assert isinstance(state, Mapping)
            with self.lock:
                self.requests.append({"role": role, "state": deepcopy(dict(state))})
            return ModelResult(
                None,
                "fixture",
                "judging-v1",
                ModelUsage(requests=1),
                ModelFailure(FailureCode.TIMEOUT, "暂时超时。", True),
                ModelAccounting(30, None, 1),
            )
        return await super().complete(role, state, instructions, schema)


class RetryAfterHTTPFixture(DetectionScenarioFixture):
    """Exercise actual adapter headers without sleeping or editing the world."""

    def __init__(
        self,
        wall: ManualClock,
        delays: dict[str, int],
        *,
        date_header: bool = False,
        repeat_failure: bool = False,
        after_reflection_only: bool = False,
        rejected_grade: bool = False,
        provider_config: ProviderConfig | None = None,
    ) -> None:
        super().__init__(50.0, after_reflection_value=63.0)
        self.wall = wall
        self.delays = delays
        self.date_header = date_header
        self.repeat_failure = repeat_failure
        self.after_reflection_only = after_reflection_only
        self.rejected_grade = rejected_grade
        self.http_requests: list[dict[str, Any]] = []
        self.failures: dict[str, int] = {}
        self.failure_barriers: dict[int, asyncio.Event] = {}
        self.review_returned = asyncio.Event()
        self.http = LLMProvider(
            provider_config
            or ProviderConfig(
                "fixture", "https://test.invalid/v1", "retry-wall-v1", max_attempts=1
            ),
            transport=httpx.MockTransport(self.reply),
        )

    async def reply(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        with self.lock:
            self.http_requests.append({"role": role, "state": state, "wall": self.wall()})
        canonical = state.get("canonical_input", state)
        eligible = (
            not self.after_reflection_only
            or role == "detection_verifier"
            or self.has_reflection(canonical)
        )
        if (
            role in self.delays
            and eligible
            and (self.repeat_failure or not self.failures.get(role))
        ):
            self.failures[role] = self.failures.get(role, 0) + 1
            if len(self.delays) > 1:
                attempt = self.failures[role]
                barrier = self.failure_barriers.setdefault(attempt, asyncio.Event())
                if all(self.failures.get(item, 0) >= attempt for item in self.delays):
                    barrier.set()
                await barrier.wait()
            elif self.after_reflection_only and role == "detection_verifier":
                # Return the existing grade before the verifier's HTTP failure.
                await self.review_returned.wait()
            delay = self.delays[role]
            header = (
                format_datetime(datetime.fromtimestamp(self.wall() + delay, UTC), usegmt=True)
                if self.date_header
                else str(delay)
            )
            return httpx.Response(429, headers={"Retry-After": header}, json={})
        authored = await super().complete(role, state, "", {})
        payload = authored.payload
        if role == "goodwill_grounding" and self.rejected_grade and self.has_reflection(canonical):
            assert payload is not None
            payload = {
                **payload,
                "verdict": "unsupported",
                "checks": grounding_checks(state, "unsupported"),
            }
        if role == "goodwill_grounding" and self.has_reflection(canonical):
            self.review_returned.set()
        return httpx.Response(
            200,
            json={
                "model": "retry-wall-v1",
                "usage": {"total_tokens": 7},
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
            },
        )

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        if role in {"goodwill_judge", "goodwill_grounding", "detection_verifier"}:
            return await self.http.complete(role, state, instructions, schema)
        return await super().complete(role, state, instructions, schema)

    async def aclose(self) -> None:
        await self.http.aclose()


@pytest.mark.parametrize("role", ["goodwill_judge", "goodwill_grounding"])
@pytest.mark.parametrize("date_header", [False, True])
@pytest.mark.parametrize("repeat_failure", [False, True])
def test_retry_after_uses_real_time_before_the_only_http_recovery(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    role: str,
    date_header: bool,
    repeat_failure: bool,
) -> None:
    clock, wall = ManualClock(), ManualClock()
    wall.advance(1_800_000_000)
    monkeypatch.setattr(
        "choice.settlement._wall_time_ms", lambda: int(wall() * 1000), raising=False
    )
    monkeypatch.setattr("choice.ai._calls.time.time", wall)
    llm = RetryAfterHTTPFixture(
        wall, {role: 10}, date_header=date_header, repeat_failure=repeat_failure
    )
    with TestClient(fixture_app(tmp_path, clock, llm)) as client:
        event = enter(client)
        event_id = event["event_id"]
        wait_snapshot(
            client,
            event_id,
            lambda _: any(
                job["failure"] == "rate_limit" and job["status"] == "discarded"
                for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
            ),
        )
        first = deepcopy(llm.http_requests)
        clock.advance(60)
        sleep(0.03)
        assert llm.http_requests == first
        wall.advance(9)
        sleep(0.03)
        assert llm.http_requests == first
        assert snapshot(client, event_id)["m"]["pending"]
        wall.advance(1)
        wait_snapshot(
            client,
            event_id,
            lambda _: (
                llm.failures[role] == 2
                if repeat_failure
                else not snapshot(client, event_id)["m"]["pending"]
            ),
        )
        if repeat_failure:
            wall.advance(100)
            clock.advance(100)
            sleep(0.03)
            assert snapshot(client, event_id)["m"]["pending"]
        attempts = [item for item in llm.http_requests if item["role"] == role]
        assert len(attempts) == 2 and attempts[1]["wall"] - attempts[0]["wall"] >= 10
        assert attempts[0]["state"] == attempts[1]["state"]
        if role == "goodwill_grounding":
            assert sum(item["role"] == "goodwill_judge" for item in llm.http_requests) == 1
        calls = [
            c
            for c in client.get("/v1/usage", headers=AUTH).json()["calls"]
            if c["role"] in {"goodwill_judge", "goodwill_grounding"}
        ]
        assert sum(c["requests"] for c in calls) == len(llm.http_requests)
        assert sum(c["unknown_usage_requests"] for c in calls) == (2 if repeat_failure else 1)


def test_retry_after_still_requires_the_existing_simulation_cooldown(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock, wall = ManualClock(), ManualClock()
    wall.advance(1_800_000_000)
    monkeypatch.setattr("choice.settlement._wall_time_ms", lambda: int(wall() * 1000))
    llm = RetryAfterHTTPFixture(wall, {"goodwill_grounding": 10})
    with TestClient(fixture_app(tmp_path, clock, llm)) as client:
        event = enter(client)
        wait_snapshot(
            client, event["event_id"], lambda _: llm.failures.get("goodwill_grounding") == 1
        )
        sleep(0.02)
        first = deepcopy(llm.http_requests)
        wall.advance(10)
        sleep(0.03)
        assert llm.http_requests == first
        clock.advance(6)
        wait_snapshot(client, event["event_id"], lambda item: not item["m"]["pending"])
        assert [item["role"] for item in llm.http_requests] == [
            "goodwill_judge",
            "goodwill_grounding",
            "goodwill_grounding",
        ]


@pytest.mark.parametrize("review_limited", [False, True])
@pytest.mark.parametrize("repeat_failure", [False, True])
@pytest.mark.parametrize("configured_attempts", [1, 3])
def test_verification_and_review_share_the_latest_real_retry_after_without_redraw(
    tmp_path: Path,
    nearby_neighbors: Path,
    monkeypatch: pytest.MonkeyPatch,
    review_limited: bool,
    repeat_failure: bool,
    configured_attempts: int,
) -> None:
    clock, wall = ManualClock(), ManualClock()
    wall.advance(1_800_000_000)
    monkeypatch.setattr("choice.settlement._wall_time_ms", lambda: int(wall() * 1000))
    delays = {"detection_verifier": 20}
    if review_limited:
        delays["goodwill_grounding"] = 10
    llm = RetryAfterHTTPFixture(
        wall,
        delays,
        repeat_failure=repeat_failure,
        after_reflection_only=True,
        rejected_grade=not review_limited,
        provider_config=ProviderConfig(
            "fixture",
            "https://test.invalid/v1",
            "retry-wall-v1",
            max_attempts=configured_attempts,
        ),
    )
    decision = ConversationDecisionFixture()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=nearby_neighbors,
            clock=clock,
            providers=AIProviders(decision, llm, "fixture"),
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event = enter(client)
        event_id = event["event_id"]
        wait_snapshot(client, event_id, lambda item: not item["m"]["pending"])
        decision.activate.set()
        drive_until(clock, client, event_id, lambda _: llm.failures.get("detection_verifier") == 1)
        wait_snapshot(
            client,
            event_id,
            lambda _: any(
                job["role"] == "detection_verifier" and job["status"] == "discarded"
                for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
            ),
        )
        first = deepcopy(llm.http_requests)
        clock.advance(60)
        sleep(0.03)
        assert llm.http_requests == first
        wall.advance(10)
        sleep(0.03)
        assert llm.http_requests == first
        wall.advance(10)
        wait_snapshot(
            client,
            event_id,
            lambda _: sum(item["role"] == "detection_verifier" for item in llm.http_requests) == 2,
        )
        sleep(0.03)
        final = snapshot(client, event_id)
        if repeat_failure:
            assert final["m"]["value"] == 50 and final["m"]["pending"]
            wall.advance(100)
            clock.advance(100)
            sleep(0.03)
        else:
            assert final["outcome"] == "failure" and final["m"]["value"] == 0
        assert sum(item["role"] == "goodwill_judge" for item in llm.http_requests) == 2
        assert sum(item["role"] == "goodwill_grounding" for item in llm.http_requests) == (
            3 if review_limited else 2
        )
        views = [
            item["state"] for item in llm.http_requests if item["role"] == "detection_verifier"
        ]
        assert len(views) == 2 and views[0] == views[1]
        if review_limited:
            reviews = [
                item["state"] for item in llm.http_requests if item["role"] == "goodwill_grounding"
            ]
            assert reviews[1] == reviews[2]
        calls = [
            c
            for c in client.get("/v1/usage", headers=AUTH).json()["calls"]
            if c["role"] in {"goodwill_judge", "goodwill_grounding", "detection_verifier"}
        ]
        assert sum(c["requests"] for c in calls) == len(llm.http_requests)
        verification_calls = [c for c in calls if c["role"] == "detection_verifier"]
        assert len(verification_calls) == 2
        assert all(c["provider"] == "llm" and c["requests"] == 1 for c in verification_calls)
        assert sum(c["unknown_usage_requests"] for c in verification_calls) == (
            2 if repeat_failure else 1
        )
        assert verification_calls[0]["failure"] == "rate_limit"
        if repeat_failure:
            assert verification_calls[1]["failure"] == "rate_limit"
        assert sum(c["unknown_usage_requests"] for c in calls) == (
            (2 if repeat_failure else 1) * (2 if review_limited else 1)
        )


def test_retry_after_survives_reopen_and_switching_events_without_offline_world_advance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    clock, wall = ManualClock(), ManualClock()
    wall.advance(1_800_000_000)
    monkeypatch.setattr("choice.settlement._wall_time_ms", lambda: int(wall() * 1000))
    definition = json.loads(
        (Path(__file__).parents[2] / "backend/choice/data/ordinary_day.json").read_text(
            encoding="utf-8"
        )
    )
    other = deepcopy(definition["events"][0])
    other["template_id"] = "retry-after-evening"
    definition["events"].append(other)
    template = tmp_path / "two-events.json"
    template.write_text(json.dumps(definition, ensure_ascii=False), encoding="utf-8")
    settings: dict[str, Any] = dict(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        template_path=template,
        clock=clock,
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=300,
    )
    llm = RetryAfterHTTPFixture(wall, {"goodwill_grounding": 10})
    with TestClient(
        create_app(**settings, providers=AIProviders(WaitingDecisionFixture(), llm, "fixture"))
    ) as client:
        first = enter(client)
        wait_snapshot(
            client,
            first["event_id"],
            lambda _: any(
                job["failure"] == "rate_limit" and job["status"] == "discarded"
                for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
            ),
        )
        second_response = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "retry-after-evening", "request_id": "enter-during-wall-wait"},
        )
        second_response.raise_for_status()
        second = second_response.json()
        clock.advance(60)
        sleep(0.03)
        assert len(llm.http_requests) == 2
        first_time = snapshot(client, first["event_id"])["simulation_time_ms"]
        second_time = snapshot(client, second["event_id"])["simulation_time_ms"]
    wall.advance(9)
    clock.advance(3600)
    reopened_llm = RetryAfterHTTPFixture(wall, {})
    with TestClient(
        create_app(
            **settings, providers=AIProviders(WaitingDecisionFixture(), reopened_llm, "fixture")
        )
    ) as client:
        assert snapshot(client, first["event_id"])["simulation_time_ms"] == first_time
        assert snapshot(client, second["event_id"])["simulation_time_ms"] == second_time
        client.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": False, "request_id": "resume-real-wait"},
        ).raise_for_status()
        clock.advance(60)
        sleep(0.03)
        assert reopened_llm.http_requests == []
        wall.advance(1)
        wait_snapshot(client, second["event_id"], lambda item: not item["m"]["pending"])
        assert len(reopened_llm.http_requests) == 2
        assert snapshot(client, first["event_id"])["m"]["pending"]
        assert all(item["wall"] >= 1_800_000_010 for item in reopened_llm.http_requests)
        assert "retry_not_before_unix_ms" not in json.dumps(snapshot(client, first["event_id"]))


class QueuedCooldownHTTPFixture(RetryAfterHTTPFixture):
    def __init__(
        self,
        wall: ManualClock,
        *,
        defer_grounding: bool = False,
        provider_config: ProviderConfig | None = None,
    ) -> None:
        super().__init__(wall, {}, provider_config=provider_config)
        self.defer_grounding = defer_grounding
        self.draft_count = 0
        self.paired_drafts = asyncio.Event()
        self.canonical_requests: list[dict[str, Any]] = []
        self.call_state: ContextVar[Mapping[str, Any]] = ContextVar("queued_http_state")

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        if role not in {"goodwill_judge", "goodwill_grounding", "detection_verifier"}:
            return await super().complete(role, state, instructions, schema)
        self.canonical_requests.append({"role": role, "state": deepcopy(dict(state))})
        token = self.call_state.set(state)
        try:
            return await super().complete(role, state, instructions, schema)
        finally:
            self.call_state.reset(token)

    async def reply(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        if role == "goodwill_judge":
            self.draft_count += 1
            if self.defer_grounding and self.draft_count == 1:
                await self.paired_drafts.wait()
            elif self.draft_count == (2 if self.defer_grounding else 1):
                self.http_requests.append(
                    {
                        "role": role,
                        "state": json.loads(body["messages"][1]["content"]),
                        "wall": self.wall(),
                    }
                )
                self.paired_drafts.set()
                return httpx.Response(429, headers={"Retry-After": "10"}, json={})
        return await super().reply(request)


class QueuedRecoveryHTTPFixture(QueuedCooldownHTTPFixture):
    def __init__(
        self,
        wall: ManualClock,
        recovery_role: str,
        *,
        provider_config: ProviderConfig | None = None,
    ) -> None:
        super().__init__(wall, provider_config=provider_config)
        self.recovery_role = recovery_role
        self.victim_event_id: str | None = None
        self.initial_failure = False
        self.blocked = Event()
        self.release_blocker = Event()
        self.blocker_failed = False
        self.rejected_grade = recovery_role == "detection_verifier"

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        if role == "npc_reflection" and not any(
            memory["text"] == SOURCE_ADMISSION for memory in state["self"]["memories"]
        ):
            memory = state["self"]["memories"][-1]
            return ModelResult(
                {
                    "memory": {
                        "kind": "inference",
                        "text": "我记得刚才看到的取茶动作。",
                        "evidence_ids": (memory.get("evidence_ids") or [memory["id"]]),
                    },
                    "relation_updates": [],
                    "detection": {"explicit": False, "claim": "", "evidence_ids": []},
                },
                "fixture",
                "detection-scenario-v1",
                ModelUsage(requests=1),
            )
        return await super().complete(role, state, instructions, schema)

    async def reply(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = self.call_state.get()
        canonical = state.get("canonical_input", state)
        event_id = canonical["event_id"]
        if self.victim_event_id is None:
            self.victim_event_id = event_id
        failure_status: int | None = None
        if (
            event_id != self.victim_event_id
            and role == "goodwill_judge"
            and not self.blocker_failed
        ):
            self.blocked.set()
            await asyncio.to_thread(self.release_blocker.wait)
            self.blocker_failed = True
            failure_status = 429
        elif (
            event_id == self.victim_event_id
            and role == self.recovery_role
            and not self.initial_failure
        ):
            self.initial_failure = True
            failure_status = 408
        if failure_status is not None:
            self.http_requests.append(
                {
                    "role": role,
                    "state": json.loads(body["messages"][1]["content"]),
                    "wall": self.wall(),
                }
            )
            return httpx.Response(
                failure_status,
                headers={"Retry-After": "10"} if failure_status == 429 else {},
                json={},
            )
        return await RetryAfterHTTPFixture.reply(self, request)


class DrinkOnceDecisionFixture(WaitingDecisionFixture):
    """A legal facility action supplies new knowledge without an open dialogue."""

    def __init__(self) -> None:
        self.used = False

    async def choose(self, state: State, question: str, options: Sequence[str]) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        if state["npc_id"].endswith(":lin") and not self.used:
            target = next((option for option in options if option.startswith("drink:")), None)
            if target is not None:
                self.used = True
                return ModelResult(target, "fixture", "waiting-npc-v1")
        return await super().choose(state, question, options)


def internally_waiting_config(wait_kind: str) -> ProviderConfig:
    return ProviderConfig(
        "fixture",
        "https://test.invalid/v1",
        "retry-wall-v1",
        max_attempts=1,
        max_concurrency=1 if wait_kind == "concurrency" else 2,
        max_requests_per_window=1 if wait_kind == "quota" else 100,
        quota_window_seconds=0.1,
    )


class InternallyWaitingHTTPFixture(QueuedCooldownHTTPFixture):
    def __init__(self, wall: ManualClock, wait_kind: str) -> None:
        super().__init__(wall, provider_config=internally_waiting_config(wait_kind))
        self.first_started, self.release_first = Event(), Event()
        self.held = False

    async def reply(self, request: httpx.Request) -> httpx.Response:
        role = json.loads(json.loads(request.content)["messages"][0]["content"])["role"]
        if role == "goodwill_judge" and not self.held:
            self.held = True
            self.first_started.set()
            await asyncio.to_thread(self.release_first.wait)
        return await super().reply(request)


def deferred_events_template(tmp_path: Path) -> Path:
    definition = json.loads(
        (Path(__file__).parents[2] / "backend/choice/data/ordinary_day.json").read_text(
            encoding="utf-8"
        )
    )
    for npc in definition["events"][0]["npcs"]:
        npc["memories"] = []
    other = deepcopy(definition["events"][0])
    other["template_id"] = "deferred-evening"
    definition["events"].append(other)
    path = tmp_path / "deferred-events.json"
    path.write_text(json.dumps(definition, ensure_ascii=False), encoding="utf-8")
    return path


@pytest.mark.parametrize("wait_kind", ["quota", "concurrency"])
def test_provider_internal_wait_rechecks_shared_retry_after_before_http_send(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, wait_kind: str
) -> None:
    clock, wall = ManualClock(), ManualClock()
    wall.advance(1_800_000_000)
    monkeypatch.setattr("choice.settlement._wall_time_ms", lambda: int(wall() * 1000))
    llm = InternallyWaitingHTTPFixture(wall, wait_kind)
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=deferred_events_template(tmp_path),
            clock=clock,
            providers=AIProviders(WaitingDecisionFixture(), llm, "fixture"),
            scheduler_config=SchedulerConfig(max_active=2),
            tick_interval_seconds=0.1,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        try:
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": True, "request_id": "hold-internal-events"},
            ).raise_for_status()
            first = enter(client)
            response = client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": "deferred-evening", "request_id": "second-internal-wait"},
            )
            response.raise_for_status()
            second = response.json()
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"paused": False, "request_id": "start-internal-events"},
            ).raise_for_status()
            assert llm.first_started.wait(2.5)
            wait_snapshot(
                client,
                first["event_id"],
                lambda _: (
                    llm.http.limits_snapshot().waiting_for_quota == 1
                    if wait_kind == "quota"
                    else llm.http.limits_snapshot().queued == 1
                ),
            )
            llm.release_first.set()
            wait_snapshot(
                client,
                first["event_id"],
                lambda _: any(
                    call["failure"] == "rate_limit"
                    for call in client.get("/v1/usage", headers=AUTH).json()["calls"]
                ),
            )
            sleep(0.15)
            assert len(llm.http_requests) == 1
            assert all(item["wall"] == 1_800_000_000 for item in llm.http_requests)
            limits = llm.http.limits_snapshot()
            assert (
                limits.active_calls
                == limits.in_flight
                == limits.queued
                == limits.waiting_for_quota
                == 0
            )
            assert limits.window_requests == limits.window_tokens == limits.estimated_tokens == 0
            clock.advance(6)
            sleep(0.03)
            assert len(llm.http_requests) == 1
            wall.advance(10)
            for event in (first, second):
                wait_snapshot(client, event["event_id"], lambda item: not item["m"]["pending"])
            calls = [
                c
                for c in client.get("/v1/usage", headers=AUTH).json()["calls"]
                if c["role"] in {"goodwill_judge", "goodwill_grounding"}
            ]
            assert len(llm.http_requests) == len(calls) == sum(c["requests"] for c in calls) == 5
            assert sum(c["unknown_usage_requests"] for c in calls) == 1
            clock.advance(100)
            wall.advance(100)
            sleep(0.03)
            assert len(llm.http_requests) == 5
        finally:
            llm.release_first.set()


@pytest.mark.parametrize("defer_grounding", [False, True])
def test_unstarted_queued_draft_or_grounding_resumes_without_spending_recovery(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, defer_grounding: bool
) -> None:
    clock, wall = ManualClock(), ManualClock()
    wall.advance(1_800_000_000)
    monkeypatch.setattr("choice.settlement._wall_time_ms", lambda: int(wall() * 1000))
    llm = QueuedCooldownHTTPFixture(wall, defer_grounding=defer_grounding)
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=deferred_events_template(tmp_path),
            clock=clock,
            providers=AIProviders(WaitingDecisionFixture(), llm, "fixture"),
            scheduler_config=SchedulerConfig(max_active=2 if defer_grounding else 1),
            tick_interval_seconds=0.1,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        client.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": True, "request_id": "enter-both-paused"},
        ).raise_for_status()
        first = enter(client)
        response = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "deferred-evening", "request_id": "second-queued"},
        )
        response.raise_for_status()
        second = response.json()
        client.post(
            "/v1/session/pause", headers=AUTH, json={"paused": False, "request_id": "start-both"}
        ).raise_for_status()
        wait_snapshot(
            client,
            first["event_id"],
            lambda _: any(
                c["role"] == "goodwill_judge" and c["failure"] == "rate_limit"
                for c in client.get("/v1/usage", headers=AUTH).json()["calls"]
            ),
        )
        sleep(0.05)
        calls_before = deepcopy(llm.canonical_requests)
        facts_before = {
            item["event_id"]: snapshot(client, item["event_id"])["fact_version"]
            for item in (first, second)
        }
        clock.advance(6)
        sleep(0.05)
        assert llm.canonical_requests == calls_before
        wall.advance(10)
        for item in (first, second):
            wait_snapshot(client, item["event_id"], lambda current: not current["m"]["pending"])
            assert (
                snapshot(client, item["event_id"])["fact_version"] == facts_before[item["event_id"]]
            )
        assert len(llm.http_requests) == 5
        calls = [
            c
            for c in client.get("/v1/usage", headers=AUTH).json()["calls"]
            if c["role"] in {"goodwill_judge", "goodwill_grounding"}
        ]
        assert len(calls) == 5 and sum(c["requests"] for c in calls) == 5
        assert sum(c["unknown_usage_requests"] for c in calls) == 1
        assert all(c["provider"] != "local" for c in calls)
        if defer_grounding:
            reviewed_event = next(
                r["state"]["canonical_input"]["event_id"]
                for r in llm.canonical_requests
                if r["role"] == "goodwill_grounding"
            )
            drafts = [
                r
                for r in llm.canonical_requests
                if r["role"] == "goodwill_judge" and r["state"]["event_id"] == reviewed_event
            ]
            assert len(drafts) == 1
        clock.advance(100)
        wall.advance(100)
        sleep(0.05)
        assert len(llm.http_requests) == 5


@pytest.mark.parametrize("recovery_role", ["goodwill_judge", "detection_verifier"])
@pytest.mark.parametrize("wait_kind", ["scheduler", "quota", "concurrency"])
def test_already_reserved_recovery_waits_without_closing_or_recharging_its_stage(
    tmp_path: Path,
    nearby_neighbors: Path,
    monkeypatch: pytest.MonkeyPatch,
    recovery_role: str,
    wait_kind: str,
) -> None:
    clock, wall = ManualClock(), ManualClock()
    wall.advance(1_800_000_000)
    monkeypatch.setattr("choice.settlement._wall_time_ms", lambda: int(wall() * 1000))
    definition = json.loads(nearby_neighbors.read_text(encoding="utf-8"))
    if recovery_role == "detection_verifier":
        tea = next(prop for prop in definition["events"][0]["props"] if prop["id"] == "tea")
        tea["x"], tea["y"] = 220.0, 200.0
        tea["inventory"] = {"tea": 1}
    other = deepcopy(definition["events"][0])
    other["template_id"] = "deferred-evening"
    for npc in other["npcs"]:
        npc["memories"] = []
    definition["events"].append(other)
    nearby_neighbors.write_text(json.dumps(definition, ensure_ascii=False), encoding="utf-8")
    llm = QueuedRecoveryHTTPFixture(
        wall,
        recovery_role,
        provider_config=(
            internally_waiting_config(wait_kind) if wait_kind != "scheduler" else None
        ),
    )
    decision = (
        DrinkOnceDecisionFixture()
        if recovery_role == "detection_verifier"
        else WaitingDecisionFixture()
    )
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=nearby_neighbors,
            clock=clock,
            providers=AIProviders(decision, llm, "fixture"),
            scheduler_config=SchedulerConfig(max_active=1 if wait_kind == "scheduler" else 2),
            tick_interval_seconds=0.01,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        try:
            victim = enter(client)
            initial_wait = (
                partial(drive_until, clock)
                if recovery_role == "detection_verifier"
                else wait_snapshot
            )
            initial_wait(
                client,
                victim["event_id"],
                lambda _: (
                    any(
                        job["event_id"] == victim["event_id"]
                        and job["role"] == recovery_role
                        and job["status"] == "discarded"
                        for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
                    )
                    and (
                        recovery_role == "goodwill_judge"
                        or any(
                            job["event_id"] == victim["event_id"]
                            and job["role"] == "goodwill_judge"
                            and job["failure"] == "ungrounded_response"
                            and job["status"] == "discarded"
                            for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
                        )
                    )
                ),
            )
            response = client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": "deferred-evening", "request_id": "queue-blocker-event"},
            )
            response.raise_for_status()
            assert llm.blocked.wait(2.5)
            clock.advance(6)
            wait_snapshot(
                client,
                victim["event_id"],
                lambda _: any(
                    job["event_id"] == victim["event_id"]
                    and job["role"] == recovery_role
                    and job["status"] == ("queued" if wait_kind == "scheduler" else "active")
                    for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
                ),
            )
            if wait_kind != "scheduler":
                wait_snapshot(
                    client,
                    victim["event_id"],
                    lambda _: (
                        llm.http.limits_snapshot().waiting_for_quota == 1
                        if wait_kind == "quota"
                        else llm.http.limits_snapshot().queued == 1
                    ),
                )
            before = deepcopy(llm.canonical_requests)
            sent_before = deepcopy(llm.http_requests)
            llm.release_blocker.set()
            wait_snapshot(
                client,
                victim["event_id"],
                lambda _: any(
                    call["event_id"] != victim["event_id"] and call["failure"] == "rate_limit"
                    for call in client.get("/v1/usage", headers=AUTH).json()["calls"]
                ),
            )
            sleep(0.15 if wait_kind != "scheduler" else 0.03)
            assert llm.canonical_requests == before
            assert llm.http_requests[:-1] == sent_before
            assert len(llm.http_requests) == len(sent_before) + 1  # The released blocker's 429.
            wall.advance(10)
            final = wait_snapshot(
                client,
                victim["event_id"],
                lambda item: (
                    item["outcome"] == "failure"
                    if recovery_role == "detection_verifier"
                    else not item["m"]["pending"]
                ),
            )
            if recovery_role == "detection_verifier":
                assert final["outcome"] == "failure" and final["m"]["value"] == 0
            else:
                assert final["outcome"] == "challenge" and final["m"]["value"] == 50
            victim_requests = [
                r
                for r in llm.canonical_requests
                if r["state"].get("canonical_input", r["state"])["event_id"] == victim["event_id"]
            ]
            retried = [r["state"] for r in victim_requests if r["role"] == recovery_role]
            assert len(retried) == (2 if wait_kind == "scheduler" else 3)
            assert all(state == retried[0] for state in retried)
            if recovery_role == "detection_verifier":
                assert sum(r["role"] == "goodwill_judge" for r in victim_requests) == 1
                assert sum(r["role"] == "goodwill_grounding" for r in victim_requests) == 1
            calls = [
                call
                for call in client.get("/v1/usage", headers=AUTH).json()["calls"]
                if call["event_id"] == victim["event_id"]
                and call["role"] in {"goodwill_judge", "goodwill_grounding", "detection_verifier"}
            ]
            actual_requests = len(victim_requests) - (0 if wait_kind == "scheduler" else 1)
            assert len(calls) == sum(call["requests"] for call in calls) == actual_requests
            assert sum(call["unknown_usage_requests"] for call in calls) == 1
            clock.advance(100)
            wall.advance(100)
            sleep(0.03)
            assert [
                r
                for r in llm.canonical_requests
                if r["state"].get("canonical_input", r["state"])["event_id"] == victim["event_id"]
            ] == victim_requests
        finally:
            llm.release_blocker.set()


@pytest.mark.parametrize("recovery_succeeds", [True, False])
def test_one_technical_recovery_reuses_the_exact_frozen_draft_and_input(
    tmp_path: Path, recovery_succeeds: bool
) -> None:
    clock = ManualClock()
    llm = TransientGroundingFixture(recovery_succeeds)
    with TestClient(fixture_app(tmp_path, clock, llm)) as client:
        event = enter(client)
        event_id = event["event_id"]
        wait_snapshot(
            client,
            event_id,
            lambda item: any(
                job["failure"] == "timeout" and job["status"] == "discarded"
                for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
            ),
        )
        clock.advance(6)
        result = wait_snapshot(
            client,
            event_id,
            lambda item: (
                len([r for r in llm.requests if r["role"] == "goodwill_grounding"]) == 2
                and any(
                    job["status"] in {"adopted", "discarded"}
                    for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
                )
            ),
        )
        if recovery_succeeds:
            result = wait_snapshot(client, event_id, lambda item: not item["m"]["pending"])
            assert result["m"]["value"] == 63
        else:
            clock.advance(20)
            sleep(0.03)
            result = snapshot(client, event_id)
            assert result["m"]["value"] == event["m"]["value"] and result["m"]["pending"]
        assert [r["role"] for r in llm.requests] == [
            "goodwill_judge",
            "goodwill_grounding",
            "goodwill_grounding",
        ]
        reviews = [r["state"] for r in llm.requests if r["role"] == "goodwill_grounding"]
        assert reviews[0] == reviews[1]
        calls = [
            c
            for c in client.get("/v1/usage", headers=AUTH).json()["calls"]
            if c["role"] in {"goodwill_judge", "goodwill_grounding"}
        ]
        assert len(calls) == 3 and sum(c["requests"] for c in calls) == 3
        assert sum(c["unknown_usage_requests"] for c in calls) == (1 if recovery_succeeds else 2)
        assert sum(c["adopted"] is True for c in calls) == (1 if recovery_succeeds else 0)


class NewFactsAfterRejectionFixture(DetectionScenarioFixture):
    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        if role == "goodwill_grounding" and state["canonical_input"]["fact_version"] == 0:
            canonical = state["canonical_input"]
            with self.lock:
                self.requests.append({"role": role, "state": deepcopy(dict(state))})
            return ModelResult(
                {
                    "verdict": "unsupported",
                    "checks": grounding_checks(state, "unsupported"),
                    "reason": "初稿有未被材料支持的断言。",
                    "evidence_ids": [canonical["evidence"][0]["id"]],
                    "covered_npc_ids": canonical["scoring_npc_ids"],
                    "evidence_paths": [],
                },
                "fixture",
                "judging-v1",
                ModelUsage(requests=1),
            )
        return await super().complete(role, state, instructions, schema)


def test_rejected_grade_releases_world_and_real_npc_evidence_unlocks_new_work(
    tmp_path: Path, nearby_neighbors: Path
) -> None:
    clock = ManualClock()
    decision = ConversationDecisionFixture()
    llm = NewFactsAfterRejectionFixture(60.0, explicit=False, verified=False)
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=nearby_neighbors,
            clock=clock,
            providers=AIProviders(decision, llm, "fixture"),
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event = enter(client)
        wait_snapshot(
            client,
            event["event_id"],
            lambda _: any(
                job["failure"] == "ungrounded_response" and job["status"] == "discarded"
                for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
            ),
        )
        decision.activate.set()
        developed = drive_until(
            clock,
            client,
            event["event_id"],
            lambda item: item["fact_version"] > 0 and not item["m"]["pending"],
        )
        assert developed["dialogue_turns"] and developed["m"]["value"] == 60
        reviews = [
            r["state"]["canonical_input"] for r in llm.requests if r["role"] == "goodwill_grounding"
        ]
        assert reviews[0]["fact_version"] == 0
        assert any(r["fact_version"] > 0 for r in reviews[1:])
        assert "evaluation_gate" not in json.dumps(developed)


def test_sent_grounding_cancellation_keeps_both_calls_once_and_no_pause_reroll(
    tmp_path: Path,
) -> None:
    sent = Event()
    roles: list[str] = []

    async def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        roles.append(role)
        state = json.loads(body["messages"][1]["content"])
        if role == "goodwill_grounding":
            sent.set()
            await asyncio.Event().wait()
        return httpx.Response(
            200,
            json={
                "model": "accounting-grounding-test",
                "usage": {"total_tokens": 7},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "value": 100.0,
                                    "reason": "待独立核对的作者回复。",
                                    "evidence_ids": [state["evidence"][0]["id"]],
                                    "covered_npc_ids": state["scoring_npc_ids"],
                                }
                            )
                        },
                    }
                ],
            },
        )

    provider = LLMProvider(
        ProviderConfig("fixture", "https://test.invalid/v1", "grounding-test"),
        transport=httpx.MockTransport(reply),
    )
    clock = ManualClock()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            clock=clock,
            providers=AIProviders(WaitingDecisionFixture(), provider, "fixture"),
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event = enter(client)
        assert sent.wait(2.5)
        client.post(
            "/v1/session/pause", headers=AUTH, json={"paused": True, "request_id": "pause-audit"}
        ).raise_for_status()
        wait_snapshot(
            client,
            event["event_id"],
            lambda _: (
                len(
                    [
                        c
                        for c in client.get("/v1/usage", headers=AUTH).json()["calls"]
                        if c["role"] in {"goodwill_judge", "goodwill_grounding"}
                    ]
                )
                == 2
            ),
        )
        calls = [
            c
            for c in client.get("/v1/usage", headers=AUTH).json()["calls"]
            if c["role"] in {"goodwill_judge", "goodwill_grounding"}
        ]
        assert len(calls) == 2 and sum(c["requests"] for c in calls) == 2
        assert sum(c["unknown_usage_requests"] for c in calls) == 1
        assert all(c["adopted"] is False for c in calls)
        assert {c["role"] for c in calls} == {"goodwill_judge", "goodwill_grounding"}
        assert "judge_audit" not in json.dumps(calls)
        client.post(
            "/v1/session/pause", headers=AUTH, json={"paused": False, "request_id": "resume-audit"}
        ).raise_for_status()
        clock.advance(10)
        sleep(0.03)
        result = snapshot(client, event["event_id"])
        assert result["m"]["value"] == event["m"]["value"] and result["m"]["pending"]
        assert roles == ["goodwill_judge", "goodwill_grounding"]
    reopened_provider = LLMProvider(
        ProviderConfig("fixture", "https://test.invalid/v1", "grounding-test"),
        transport=httpx.MockTransport(reply),
    )
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            clock=clock,
            providers=AIProviders(WaitingDecisionFixture(), reopened_provider, "fixture"),
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as reopened:
        reopened.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": False, "request_id": "reconnect-audit"},
        ).raise_for_status()
        clock.advance(10)
        sleep(0.04)
        result = snapshot(reopened, event["event_id"])
        assert result["archive_versioning"]["continuation_status"] == "ready"
        assert result["m"]["value"] == event["m"]["value"] and result["m"]["pending"]
        assert roles == ["goodwill_judge", "goodwill_grounding"]


class InvalidGroundingFixture(RejectedGroundingFixture):
    def __init__(self, issue: str) -> None:
        super().__init__(100.0, "grounded")
        self.issue = issue

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        result = await super().complete(role, state, instructions, schema)
        if role == "goodwill_grounding":
            assert result.payload is not None
            if self.issue == "extra_score":
                result.payload["value"] = 100.0
            elif self.issue == "foreign_pointer":
                result.payload["evidence_paths"] = ["/members/999/name"]
            elif self.issue == "foreign_evidence":
                result.payload["evidence_ids"] = ["other-event:secret"]
            else:
                result.payload["covered_npc_ids"] = result.payload["covered_npc_ids"][:-1]
        return result


@pytest.mark.parametrize(
    "issue", ["extra_score", "foreign_pointer", "foreign_evidence", "missing_member"]
)
def test_invalid_review_closes_safely_without_losing_actual_usage(
    tmp_path: Path, issue: str
) -> None:
    clock = ManualClock()
    llm = InvalidGroundingFixture(issue)
    with TestClient(fixture_app(tmp_path, clock, llm)) as client:
        event = enter(client)
        wait_snapshot(
            client,
            event["event_id"],
            lambda _: any(
                job["failure"] == "invalid_response" and job["status"] == "discarded"
                for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
            ),
        )
        clock.advance(20)
        sleep(0.03)
        result = snapshot(client, event["event_id"])
        assert result["outcome"] == "challenge" and result["m"]["pending"]
        assert result["m"]["value"] == event["m"]["value"]
        assert [r["role"] for r in llm.requests] == ["goodwill_judge", "goodwill_grounding"]
        calls = [
            c
            for c in client.get("/v1/usage", headers=AUTH).json()["calls"]
            if c["role"] in {"goodwill_judge", "goodwill_grounding"}
        ]
        assert len(calls) == 2 and sum(c["requests"] for c in calls) == 2
        assert next(c for c in calls if c["role"] == "goodwill_grounding")["total_tokens"] == 13


def test_scheduler_allows_two_separately_bounded_provider_stages(tmp_path: Path) -> None:
    async def reply(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        await asyncio.sleep(0.09)
        if role == "goodwill_grounding":
            canonical = state["canonical_input"]
            output = {
                "verdict": "grounded",
                "checks": grounding_checks(state),
                "reason": "核对的作者回复。",
                "evidence_ids": [canonical["evidence"][0]["id"]],
                "covered_npc_ids": canonical["scoring_npc_ids"],
                "evidence_paths": [],
            }
        else:
            output = {
                "value": 61.0,
                "reason": "初稿的作者回复。",
                "evidence_ids": [state["evidence"][0]["id"]],
                "covered_npc_ids": state["scoring_npc_ids"],
            }
        return httpx.Response(
            200,
            json={
                "model": "two-stage-test",
                "usage": {"total_tokens": 7},
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(output)}}],
            },
        )

    provider = LLMProvider(
        ProviderConfig(
            "fixture", "https://test.invalid/v1", "two-stage-test", timeout_seconds=0.15
        ),
        transport=httpx.MockTransport(reply),
    )
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            clock=ManualClock(),
            providers=AIProviders(WaitingDecisionFixture(), provider, "fixture"),
            tick_interval_seconds=0.005,
        )
    ) as client:
        event = enter(client)
        result = wait_snapshot(client, event["event_id"], lambda item: not item["m"]["pending"])
        assert result["m"]["value"] == 61
        jobs = client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
        assert next(j for j in jobs if j["role"] == "goodwill_judge")["latency_ms"] > 150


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
@pytest.mark.parametrize("stage", ["goodwill_judge", "goodwill_grounding"])
def test_late_high_score_after_lifecycle_change_cannot_commit_an_outcome(
    tmp_path: Path, operation: str, stage: str
) -> None:
    clock = ManualClock()
    llm = HeldJudgingFixture(100.0, stage)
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


@pytest.mark.parametrize("grade_failure", ["timeout", "invalid_response"])
def test_confirmed_detection_can_archive_when_same_batch_m_fails(
    tmp_path: Path, nearby_neighbors: Path, grade_failure: str
) -> None:
    clock = ManualClock()
    decision = ConversationDecisionFixture()
    llm = DetectionScenarioFixture(
        50.0,
        grade_failure=ModelFailure(FailureCode.TIMEOUT, "Authored grader timeout.", True)
        if grade_failure == "timeout"
        else None,
        invalid_after_reflection="unknown_evidence"
        if grade_failure == "invalid_response"
        else None,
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
        saved_views = {
            view: snapshot(client, event["event_id"], view) for view in ("full", "limited")
        }
        for observed in saved_views.values():
            assert observed["m"]["value"] == 0.0
            assert observed["m"]["pending"] is False
            assert observed["outcome"] == "failure"
            assert observed["simulation_mode"] == "stopped"
            assert observed["archive"]["cause"] == "manipulation_detected"
            assert observed["runtime"]["waiting"] is False
        calls = client.get("/v1/usage", headers=AUTH).json()["calls"]
        failed_grades = [
            call
            for call in calls
            if call["role"] == "goodwill_judge"
            and call["batch_id"] == archived["archive"]["batch_id"]
        ]
        assert failed_grades
        assert all(call["adopted"] is False and call["requests"] == 1 for call in failed_grades)
        assert all(
            call["failure"] == ("timeout" if grade_failure == "timeout" else None)
            for call in failed_grades
        )
        assert any(
            job["event_id"] == event["event_id"]
            and job["role"] == "goodwill_judge"
            and job["failure"] == grade_failure
            and job["status"] == "discarded"
            for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
        )
        verifications = [call for call in calls if call["role"] == "detection_verifier"]
        assert len(verifications) == 1
        assert verifications[0]["failure"] is None
        assert verifications[0]["adopted"] is True
        assert verifications[0]["requests"] == 1
        assert client.post("/v1/session/shutdown", headers=AUTH).json() == {"saved": True}

    clock.advance(3600.0)
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=nearby_neighbors,
            clock=clock,
        )
    ) as reopened:
        reentry = enter(reopened, "reopen-detected-archive")
        assert reentry["event_id"] == event["event_id"]
        for view, saved in saved_views.items():
            persisted = snapshot(reopened, event["event_id"], view)
            assert persisted["m"]["value"] == 0.0
            assert persisted["m"]["pending"] is False
            assert persisted["outcome"] == "failure"
            assert persisted["simulation_mode"] == "stopped"
            assert persisted["archive"]["cause"] == "manipulation_detected"
            assert persisted["runtime"]["waiting"] is False
            for key in ("m", "npcs", "facts", "props", "dialogue", "archive"):
                assert persisted[key] == saved[key]
        assert reopened.get("/v1/usage", headers=AUTH).json()["calls"] == calls


@pytest.mark.parametrize("first_return", ["grade", "verifier"])
@pytest.mark.parametrize("reject_grounding", [False, True])
def test_same_batch_detection_priority_is_independent_of_network_return_order(
    tmp_path: Path, nearby_neighbors: Path, first_return: str, reject_grounding: bool
) -> None:
    clock = ManualClock()
    decision = ConversationDecisionFixture()
    llm = OrderedDetectionFixture()
    llm.reject_grounding = reject_grounding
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
            clock.advance(10)
            sleep(0.02)
            assert snapshot(client, event["event_id"])["fact_version"] == partial["fact_version"]
            assert partial["outcome"] == "challenge"
            assert partial["m"]["value"] == 50.0
            assert partial["m"]["pending"] is True
            llm.release_grade.set()
            llm.release_verifier.set()
            archived = wait_snapshot(
                client, event["event_id"], lambda state: state["outcome"] == "failure"
            )
            assert archived["m"]["value"] == 0.0
            assert archived["m"]["pending"] is False
            assert snapshot(client, event["event_id"], "limited")["m"]["pending"] is False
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
            assert partial["m"]["pending"] is True
            assert snapshot(client, event["event_id"], "limited")["m"]["pending"] is True
            assert partial["runtime"]["cadence"] == "success"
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
            clock.advance(10)
            sleep(0.03)
            assert snapshot(client, event["event_id"])["m"]["pending"] is True
            assert (
                client.post(
                    f"/v1/events/{event['event_id']}/version-policy",
                    headers=AUTH,
                    json={"request_id": "explicit-future-policy", "decision": "use_current_models"},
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
            lambda _: (
                any(item.get("output", {}).get("value") == 100.0 for item in llm.requests)
                and any(
                    job["role"] == "goodwill_judge" and job["status"] == "discarded"
                    for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
                )
                and any(
                    call["role"] == "detection_verifier" and call["failure"] == "invalid_response"
                    for call in client.get("/v1/usage", headers=AUTH).json()["calls"]
                )
            ),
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
