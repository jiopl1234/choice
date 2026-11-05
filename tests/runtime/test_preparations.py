"""Players prepare bounded AI candidates through the real HTTP application."""

import asyncio
import copy
from collections.abc import AsyncIterator, Mapping
from contextlib import asynccontextmanager
from pathlib import Path
from time import perf_counter
from typing import Any

import httpx
import pytest
from choice.ai import AIProviders, ScriptedLLMProvider
from choice.ai.providers import UnconfiguredDecisionProvider
from choice.ai.types import (
    CompletionProvider,
    FailureCode,
    ModelAccounting,
    ModelFailure,
    ModelResult,
    ModelUsage,
    State,
)
from choice.app import create_app
from choice.templates import load_templates

TOKEN = "preparation-fixture-local-credential"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
CANDIDATE = "generated-courtyard"


class ManualClock:
    def __init__(self) -> None:
        self.now = 0.0

    def __call__(self) -> float:
        return self.now


def ordinary_details() -> dict[str, Any]:
    template = load_templates()[CANDIDATE]
    return {
        "title": "庭院里的新茶歇",
        "description": "邻居们谈起早上的小事，各自想找到舒服的相处方式。",
        "association_tags": ["邻里", "茶歇"],
        "npcs": [
            {
                "slot_id": npc.id,
                "name": npc.name,
                "activity": "在原来的位置整理茶杯",
                "observable": {"mood": "平静", "detail": "在等待别人说完。"},
                "goals": ["在茶歇中了解邻居的近况"],
                "traits": ["珍惜自己的时间", "愿意听完别人说话"],
                "memories": [
                    {
                        "id": f"prepared-{npc.id}-memory",
                        "kind": "experience",
                        "text": "早上在庭院见过邻居，互相问了好。",
                        "source": npc.id,
                        "simulation_time_ms": 0,
                        "evidence_ids": [],
                    }
                ],
                "relations": [
                    {"target_slot_id": target, **relation.model_dump()}
                    for target, relation in npc.relations.items()
                ],
            }
            for npc in template.npcs
        ],
    }


class PreparationBoundary:
    """Only model responses are controlled; the app owns all preparation state."""

    def __init__(self) -> None:
        self.generator_gate = asyncio.Event()
        self.judge_gate = asyncio.Event()
        self.grounding_gate = asyncio.Event()
        self.grounding_gate.set()
        self.grounding_verdict = "grounded"
        self.generator_started = asyncio.Event()
        self.judge_started = asyncio.Event()
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.payload = ordinary_details()
        self.score = 56.0
        self.reason = "邻居们拥有不同目标，也有问好和继续了解彼此的意愿。"
        self.ignore_cancellation = False
        self.usage = ModelUsage(80, 120, 200, 1)
        self.accounting = ModelAccounting(210, 200, 0)

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        if role not in {"event_generator", "goodwill_judge", "goodwill_grounding"}:
            return ModelResult(
                None,
                "explicit-preparation-fixture",
                "unused-fixture-role",
                failure=ModelFailure(FailureCode.UNCONFIGURED, "未安排其他角色响应。"),
            )
        self.calls.append((role, copy.deepcopy(dict(state))))
        if role == "event_generator":
            self.generator_started.set()
            try:
                await self.generator_gate.wait()
            except asyncio.CancelledError:
                if not self.ignore_cancellation:
                    raise
                await self.generator_gate.wait()
            payload = self.payload
        elif role == "goodwill_judge":
            self.judge_started.set()
            await self.judge_gate.wait()
            payload = {
                "value": self.score,
                "reason": self.reason,
                "evidence_ids": [state["members"][0]["memories"][0]["id"]],
                "covered_npc_ids": state["scoring_npc_ids"],
            }
        else:
            await self.grounding_gate.wait()
            canonical = state["canonical_input"]
            payload = {
                "verdict": self.grounding_verdict,
                "reason": "独立作者核对回复。",
                "evidence_ids": [canonical["members"][0]["memories"][0]["id"]],
                "covered_npc_ids": canonical["scoring_npc_ids"],
                "evidence_paths": [],
                "checks": [
                    {
                        "quote": state["draft"]["reason"],
                        "evidence_paths": ["/members/0/memories/0"],
                        "basis": "固定准备替身：仅验证准备和核对状态，不代表真实事实判断。",
                        "status": (
                            "supported"
                            if self.grounding_verdict == "grounded"
                            else self.grounding_verdict
                        ),
                    }
                ],
            }
        adapter = ScriptedLLMProvider([payload])
        result = await adapter.complete(role, state, instructions, schema)
        return ModelResult(
            result.payload,
            "explicit-preparation-fixture",
            "generator-fixture"
            if role == "event_generator"
            else "judge-fixture"
            if role == "goodwill_judge"
            else "grounding-fixture",
            self.usage,
            result.failure,
            self.accounting,
        )

    async def aclose(self) -> None:
        self.generator_gate.set()
        self.judge_gate.set()


@asynccontextmanager
async def runtime_client(
    database: Path,
    boundary: CompletionProvider | None,
    *,
    clock: ManualClock | None = None,
    grounding_max_sources: int | None = None,
) -> AsyncIterator[httpx.AsyncClient]:
    bound = (
        {} if grounding_max_sources is None else {"grounding_max_sources": grounding_max_sources}
    )
    app = create_app(
        db_path=database,
        session_token=TOKEN,
        clock=clock or ManualClock(),
        providers=(
            AIProviders(UnconfiguredDecisionProvider(), boundary, "fixture", **bound)
            if boundary is not None
            else None
        ),
        tick_interval_seconds=0.005,
        heartbeat_timeout_seconds=3600,
    )
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://localhost", headers=AUTH
        ) as client:
            yield client


async def wait_for_status(
    client: httpx.AsyncClient, request_id: str, expected: str
) -> dict[str, Any]:
    deadline = perf_counter() + 3.0
    observed: dict[str, Any] = {}
    while perf_counter() < deadline:
        response = await client.get(f"/v1/preparations/{request_id}")
        assert response.status_code == 200, response.text
        observed = response.json()
        if observed["status"] == expected:
            return observed
        await asyncio.sleep(0.005)
    raise AssertionError(f"Preparation did not reach {expected}: {observed}")


async def test_player_prepares_one_candidate_and_concurrent_requests_share_the_job(
    tmp_path: Path,
) -> None:
    boundary = PreparationBoundary()
    async with runtime_client(tmp_path / "world.sqlite3", boundary) as client:
        catalog = (await client.get("/v1/catalog")).json()["events"]
        assert (
            next(row for row in catalog if row["template_id"] == CANDIDATE)["generation_enabled"]
            is True
        )
        command = {"template_id": CANDIDATE, "request_id": "prepare-one"}
        started = await client.post("/v1/events", json=command)
        assert started.status_code == 202, started.text
        assert started.json()["event_id"] is None
        await wait_for_status(client, "prepare-one", "generating")
        duplicate = await client.post("/v1/events", json=command)
        assert duplicate.status_code == 202
        alias = await client.post(
            "/v1/events", json={"template_id": CANDIDATE, "request_id": "prepare-alias"}
        )
        assert alias.status_code == 202
        assert alias.json()["event_id"] is None
        assert (await client.get("/v1/events")).json()["events"] == []
        boundary.generator_gate.set()
        await wait_for_status(client, "prepare-one", "evaluating")
        assert boundary.judge_started.is_set()
        assert (await client.get("/v1/events")).json()["events"] == []
        boundary.judge_gate.set()
        ready = await wait_for_status(client, "prepare-one", "ready")
        alias_ready = await wait_for_status(client, "prepare-alias", "ready")
        assert ready["event_id"] == alias_ready["event_id"]
        assert [role for role, _ in boundary.calls] == [
            "event_generator",
            "goodwill_judge",
            "goodwill_grounding",
        ]
        assert len((await client.get("/v1/events")).json()["events"]) == 1
        snapshot = (await client.get(f"/v1/events/{ready['event_id']}/snapshot?view=full")).json()
        assert snapshot["title"] == "庭院里的新茶歇"
        assert snapshot["m"]["value"] == 56.0
        assert snapshot["m"]["pending"] is False
        assert snapshot["outcome"] == "challenge"
        assert len(snapshot["npcs"]) == 3
        assert snapshot["npcs"][0]["goals"] == ["在茶歇中了解邻居的近况"]
        bound = await client.post(
            "/v1/events", json={"template_id": CANDIDATE, "request_id": "reopen-bound"}
        )
        assert bound.status_code == 201, bound.text
        assert bound.json()["event_id"] == ready["event_id"]
        usage = (await client.get("/v1/usage")).json()["calls"]
        preparation_usage = [
            call
            for call in usage
            if call["role"] in {"event_generator", "goodwill_judge", "goodwill_grounding"}
        ]
        assert len(preparation_usage) == 3
        assert all(call["total_tokens"] == 200 for call in preparation_usage)


async def test_preparation_review_uses_the_configured_source_bound(tmp_path: Path) -> None:
    boundary = PreparationBoundary()
    boundary.generator_gate.set()
    boundary.judge_gate.set()
    async with runtime_client(
        tmp_path / "world.sqlite3", boundary, grounding_max_sources=1
    ) as client:
        response = await client.post(
            "/v1/events", json={"template_id": CANDIDATE, "request_id": "prepare-bounded"}
        )
        assert response.status_code == 202
        ready = await wait_for_status(client, "prepare-bounded", "ready")
        snapshot = (await client.get(f"/v1/events/{ready['event_id']}/snapshot?view=full")).json()
        assert snapshot["m"]["value"] == 56.0 and snapshot["m"]["pending"] is False
        judged = next(state for role, state in boundary.calls if role == "goodwill_judge")
        review = next(state for role, state in boundary.calls if role == "goodwill_grounding")
        total = len(judged["evidence"]) + sum(len(m["memories"]) for m in judged["members"])
        bound = review["source_bound"]
        assert bound["omitted_sources"] > 0
        assert bound["kept_sources"] + bound["omitted_sources"] == total
        calls = (await client.get("/v1/usage")).json()["calls"]
        review_call = next(call for call in calls if call["role"] == "goodwill_grounding")
        assert review_call["omitted_sources"] == bound["omitted_sources"]


@pytest.mark.parametrize("verdict", ["unsupported", "uncertain"])
async def test_initial_reason_rejection_never_admits_candidate_and_keeps_three_calls(
    tmp_path: Path, verdict: str
) -> None:
    boundary = PreparationBoundary()
    boundary.generator_gate.set()
    boundary.judge_gate.set()
    boundary.grounding_verdict = verdict
    async with runtime_client(tmp_path / "world.sqlite3", boundary) as client:
        response = await client.post(
            "/v1/events", json={"template_id": CANDIDATE, "request_id": "prepare-ungrounded"}
        )
        assert response.status_code == 202
        failed = await wait_for_status(client, "prepare-ungrounded", "failed")
        assert failed["event_id"] is None and "理由没有通过事实核对" in failed["message"]
        assert (await client.get("/v1/events")).json()["events"] == []
        assert [role for role, _ in boundary.calls] == [
            "event_generator",
            "goodwill_judge",
            "goodwill_grounding",
        ]
        calls = (await client.get("/v1/usage")).json()["calls"]
        assert len(calls) == 3 and sum(c["requests"] for c in calls) == 3
        assert all(c["adopted"] is False for c in calls)
        assert calls[-1]["prompt_version"].startswith("goodwill_grounding-")
        assert "judge_audit" not in str(calls)


async def test_saved_generated_event_keeps_initial_evidence_private_and_reopens_without_sampling(
    tmp_path: Path,
) -> None:
    database = tmp_path / "world.sqlite3"
    boundary = PreparationBoundary()
    boundary.payload["npcs"][0]["memories"][0]["text"] = (
        "私人记忆 PRIVATE_INITIAL：担心被邻居拒绝。"
    )
    boundary.reason = "PRIVATE_INITIAL 中的拒绝经历影响了这个人的信任，但其他人仍愿意交流。"
    boundary.generator_gate.set()
    boundary.judge_gate.set()
    command = {"template_id": CANDIDATE, "request_id": "prepare-persistent"}
    async with runtime_client(database, boundary) as client:
        response = await client.post("/v1/events", json=command)
        assert response.status_code == 202, response.text
        ready = await wait_for_status(client, "prepare-persistent", "ready")
        identity = ready["event_id"]
        full = (await client.get(f"/v1/events/{identity}/snapshot?view=full")).json()
        metadata = full["preparation"]
        assert metadata["template_id"] == CANDIDATE
        assert metadata["template_version"] == "1.0"
        assert metadata["generator_schema_version"] == 2
        assert metadata["generator_prompt_version"] == "event-generator-v2"
        assert metadata["generator_call"]["model"] == "generator-fixture"
        assert metadata["judge_call"]["model"] == "judge-fixture"
        assert metadata["grounding_call"]["model"] == "grounding-fixture"
        assert metadata["initial_evaluation"]["value"] == 56.0
        assert metadata["initial_evaluation"]["reason"] == boundary.reason
        assert metadata["initial_evaluation"]["evidence_version"] == "initial-evidence-v1"
        assert metadata["initial_evaluation"]["evidence_snapshot"] == boundary.calls[1][1]
        limited = (await client.get(f"/v1/events/{identity}/snapshot")).json()
        assert "PRIVATE_INITIAL" not in str(limited)
        assert limited["preparation"] == {
            "template_version": "1.0",
            "content_schema_version": 1,
            "generator_schema_version": 2,
            "initial_value": 56.0,
        }
        assert all("goals" not in npc and "memories" not in npc for npc in limited["npcs"])
        assert (await client.post("/v1/session/shutdown")).json() == {"saved": True}

    reconnected = PreparationBoundary()
    async with runtime_client(database, reconnected) as client:
        restored = (await client.get("/v1/preparations/prepare-persistent")).json()
        assert restored == ready
        same_request = await client.post("/v1/events", json=command)
        assert same_request.status_code == 202
        assert same_request.json() == restored
        saved = (await client.get(f"/v1/events/{identity}/snapshot?view=full")).json()
        assert saved["preparation"] == metadata
        assert saved["npcs"] == full["npcs"]
        assert saved["m"]["value"] == 56.0
        limited_saved = (await client.get(f"/v1/events/{identity}/snapshot")).json()
        assert "PRIVATE_INITIAL" not in str(limited_saved)
        reopened = await client.post(
            "/v1/events", json={"template_id": CANDIDATE, "request_id": "revisit-persistent"}
        )
        assert reopened.status_code == 201, reopened.text
        assert reopened.json()["event_id"] == identity
        assert reconnected.calls == []


async def test_invalid_preparation_can_be_reprepared_before_any_challenge_exists(
    tmp_path: Path,
) -> None:
    boundary = PreparationBoundary()
    boundary.generator_gate.set()
    boundary.judge_gate.set()
    boundary.payload["modules"] = [{"name": "teleport", "version": "1"}]
    command = {"template_id": CANDIDATE, "request_id": "prepare-invalid"}
    async with runtime_client(tmp_path / "world.sqlite3", boundary) as client:
        response = await client.post("/v1/events", json=command)
        assert response.status_code == 202, response.text
        failed = await wait_for_status(client, "prepare-invalid", "failed")
        assert failed["event_id"] is None
        assert "未通过校验" in failed["message"] and "尚未创建事件" in failed["message"]
        assert (await client.get("/v1/events")).json()["events"] == []
        assert [role for role, _ in boundary.calls] == ["event_generator"]
        repeated = await client.post("/v1/events", json=command)
        assert repeated.status_code == 202
        assert repeated.json() == failed
        conflict = await client.post(
            "/v1/events",
            json={"template_id": "ordinary-afternoon", "request_id": "prepare-invalid"},
        )
        assert conflict.status_code == 409
        boundary.payload = ordinary_details()
        retried = await client.post(
            "/v1/events", json={"template_id": CANDIDATE, "request_id": "prepare-corrected"}
        )
        assert retried.status_code == 202, retried.text
        ready = await wait_for_status(client, "prepare-corrected", "ready")
        assert ready["event_id"]
        assert (await client.get("/v1/preparations/prepare-invalid")).json() == failed
        assert len((await client.get("/v1/events")).json()["events"]) == 1
        assert [role for role, _ in boundary.calls] == [
            "event_generator",
            "event_generator",
            "goodwill_judge",
            "goodwill_grounding",
        ]


async def test_default_unconfigured_generation_fails_clearly_without_entering_a_challenge(
    tmp_path: Path,
) -> None:
    async with runtime_client(tmp_path / "world.sqlite3", None) as client:
        assert (await client.get("/health")).json()["ai_mode"] == "unconfigured"
        for request_id in ("prepare-unconfigured", "prepare-unconfigured-again"):
            response = await client.post(
                "/v1/events", json={"template_id": CANDIDATE, "request_id": request_id}
            )
            assert response.status_code == 202, response.text
            failed = await wait_for_status(client, request_id, "failed")
            assert failed["event_id"] is None
            assert "生成模型尚未配置" in failed["message"]
            assert "候选还未进入挑战" in failed["message"]
            assert "配置后可重新准备" in failed["message"]
            assert (await client.get("/v1/events")).json()["events"] == []
        first = (await client.get("/v1/preparations/prepare-unconfigured")).json()
        assert first["status"] == "failed" and first["event_id"] is None
        calls = (await client.get("/v1/usage")).json()["calls"]
        assert len(calls) == 2
        assert all(call["role"] == "event_generator" for call in calls)
        assert all(call["failure"] == "unconfigured" for call in calls)
        assert all(call["requests"] == 0 and call["total_tokens"] is None for call in calls)


@pytest.mark.parametrize("score", [20.0, 80.0])
async def test_initial_judgment_at_either_entry_boundary_does_not_create_an_event(
    tmp_path: Path, score: float
) -> None:
    boundary = PreparationBoundary()
    boundary.generator_gate.set()
    boundary.judge_gate.set()
    boundary.score = score
    async with runtime_client(tmp_path / "world.sqlite3", boundary) as client:
        response = await client.post(
            "/v1/events", json={"template_id": CANDIDATE, "request_id": "prepare-boundary"}
        )
        assert response.status_code == 202, response.text
        failed = await wait_for_status(client, "prepare-boundary", "failed")
        assert failed["event_id"] is None
        assert "入场有效区间" in failed["message"]
        assert (await client.get("/v1/events")).json()["events"] == []
        assert [role for role, _ in boundary.calls] == [
            "event_generator",
            "goodwill_judge",
            "goodwill_grounding",
        ]
        calls = (await client.get("/v1/usage")).json()["calls"]
        assert len(calls) == 3
        assert all(call["total_tokens"] == 200 for call in calls)


async def wait_for_discarded_generator_usage(client: httpx.AsyncClient) -> dict[str, Any]:
    deadline = perf_counter() + 3.0
    observed: list[dict[str, Any]] = []
    while perf_counter() < deadline:
        observed = (await client.get("/v1/usage")).json()["calls"]
        for call in observed:
            if call["role"] == "event_generator" and call.get("discarded") == "cancelled":
                return call
        await asyncio.sleep(0.005)
    raise AssertionError(f"Discarded generator usage was not retained: {observed}")


@pytest.mark.parametrize("lifecycle", ["pause", "shutdown"])
async def test_cancelling_preparation_keeps_late_usage_and_stops_the_initial_judge(
    tmp_path: Path, lifecycle: str
) -> None:
    database = tmp_path / "world.sqlite3"
    boundary = PreparationBoundary()
    boundary.ignore_cancellation = True
    boundary.usage = ModelUsage(requests=1)
    boundary.accounting = ModelAccounting(23, None, 1)
    async with runtime_client(database, boundary) as client:
        response = await client.post(
            "/v1/events", json={"template_id": CANDIDATE, "request_id": "prepare-late"}
        )
        assert response.status_code == 202, response.text
        await wait_for_status(client, "prepare-late", "generating")
        alias = await client.post(
            "/v1/events", json={"template_id": CANDIDATE, "request_id": "prepare-late-alias"}
        )
        assert alias.status_code == 202
        if lifecycle == "pause":
            stopped = await client.post(
                "/v1/session/pause", json={"paused": True, "request_id": "pause-preparation"}
            )
            assert stopped.json() == {"paused": True}
        else:
            assert (await client.post("/v1/session/shutdown")).json() == {"saved": True}
        cancelled = await wait_for_status(client, "prepare-late", "cancelled")
        alias_cancelled = await wait_for_status(client, "prepare-late-alias", "cancelled")
        assert cancelled["event_id"] is None and alias_cancelled["event_id"] is None
        boundary.generator_gate.set()
        call = await wait_for_discarded_generator_usage(client)
        assert call["requests"] == 1 and call["total_tokens"] is None
        assert call["estimated_tokens"] == 23
        assert call["reported_tokens"] is None and call["unknown_usage_requests"] == 1
        assert call["adopted"] is False
        assert [role for role, _ in boundary.calls] == ["event_generator"]
        assert (await client.get("/v1/events")).json()["events"] == []
        assert (await client.get("/v1/preparations/prepare-late")).json() == cancelled

    reconnected = PreparationBoundary()
    reconnected.generator_gate.set()
    reconnected.judge_gate.set()
    async with runtime_client(database, reconnected) as client:
        assert (await client.get("/v1/preparations/prepare-late")).json() == cancelled
        response = await client.post(
            "/v1/events", json={"template_id": CANDIDATE, "request_id": "prepare-after-cancel"}
        )
        assert response.status_code == 202, response.text
        await wait_for_status(client, "prepare-after-cancel", "queued")
        await asyncio.sleep(0.03)
        assert reconnected.calls == []
        resumed = await client.post(
            "/v1/session/pause", json={"paused": False, "request_id": "resume-preparation"}
        )
        assert resumed.json() == {"paused": False}
        ready = await wait_for_status(client, "prepare-after-cancel", "ready")
        assert ready["event_id"]
        assert (await client.get("/v1/preparations/prepare-late")).json() == cancelled
        assert len((await client.get("/v1/events")).json()["events"]) == 1
        calls = (await client.get("/v1/usage")).json()["calls"]
        preparation_calls = [
            call
            for call in calls
            if call["role"] in {"event_generator", "goodwill_judge", "goodwill_grounding"}
        ]
        assert len(preparation_calls) == 4
        late = next(call for call in preparation_calls if call["discarded"] == "cancelled")
        assert late["total_tokens"] is None and late["estimated_tokens"] == 23
