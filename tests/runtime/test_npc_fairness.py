"""Slow external decisions must not hide the rest of a fixed NPC roster."""

import asyncio
import json
from collections import Counter
from collections.abc import Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from threading import Condition, Event
from typing import Any

import pytest
from choice.ai import AIProviders, FailureCode, ModelFailure, ModelResult, ModelUsage
from choice.app import create_app
from choice.scheduling import SchedulerConfig
from fastapi.testclient import TestClient
from test_background_events import BackgroundModels, independent_catalog
from test_npc_actions import AUTH, TOKEN, Clock, await_snapshot, tiny_template


class SlowDecisions(BackgroundModels):
    def __init__(self, *, first_evaluation_fails: bool) -> None:
        super().__init__()
        self.entered = Condition()
        self.gates: list[Event] = []
        self.closed = False
        self.first_evaluation_fails = first_evaluation_fails
        self.evaluations = 0
        self.evaluation_inputs: list[dict[str, Any]] = []

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        await super().choose(state, question, options)
        gate = Event()
        with self.entered:
            self.gates.append(gate)
            if self.closed:
                gate.set()
            self.entered.notify_all()
        await asyncio.to_thread(gate.wait)
        return ModelResult("wait", "fixture", "slow-decisions", ModelUsage(requests=1))

    async def complete(
        self,
        role: str,
        state: Mapping[str, Any] | str,
        instructions: str,
        schema: Mapping[str, Any],
    ) -> ModelResult[dict[str, Any]]:
        if role == "goodwill_judge":
            assert isinstance(state, Mapping)
            self.evaluation_inputs.append(deepcopy(dict(state)))
            self.evaluations += 1
            if self.first_evaluation_fails and self.evaluations == 1:
                return ModelResult(
                    None,
                    "fixture",
                    "initial-timeout",
                    # This case tests one transient first-round failure. A context
                    # limit requires changed evidence/policy, not another draw.
                    failure=ModelFailure(FailureCode.TIMEOUT, "本次初评临时超时。", True),
                )
        return await super().complete(role, state, instructions, schema)

    def await_call(self, count: int) -> None:
        with self.entered:
            assert self.entered.wait_for(lambda: len(self.gates) >= count, timeout=2)

    async def aclose(self) -> None:
        with self.entered:
            self.closed = True
            for gate in self.gates:
                gate.set()


@pytest.mark.parametrize("first_evaluation_fails", [False, True])
def test_slow_decisions_in_a_tiny_queue_serve_every_npc_and_finish_initial_evaluation(
    tmp_path: Path,
    first_evaluation_fails: bool,
) -> None:
    path = independent_catalog(tmp_path / "slow-roster.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(
        json.dumps({"events": [catalog["events"][-1]]}, ensure_ascii=False), encoding="utf-8"
    )
    clock = Clock()
    models = SlowDecisions(first_evaluation_fails=first_evaluation_fails)
    with TestClient(
        create_app(
            db_path=tmp_path / "slow-roster.sqlite3",
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
            providers=AIProviders(models, models, "fixture"),
            scheduler_config=SchedulerConfig(max_active=1, max_queued=2),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "independent-3", "request_id": "slow-roster"},
        ).json()
        for completed in range(30):
            models.await_call(completed + 1)
            clock.advance(3)
            await_snapshot(
                client,
                event["event_id"],
                lambda state, elapsed=(completed + 1) * 3000: (
                    state["simulation_time_ms"] == elapsed
                ),
            )
            models.gates[completed].set()
            models.await_call(completed + 2)
        counts = Counter(request["npc_id"] for request in models.decisions)
        assert set(counts) == {npc["id"] for npc in event["npcs"]}, dict(counts)
        assert max(counts.values()) <= 2
        snapshot = client.get(f"/v1/events/{event['event_id']}/snapshot", headers=AUTH).json()
        assert snapshot["simulation_time_ms"] == 90000
        assert snapshot["m"]["pending"] is False
        assert snapshot["m"]["value"] == 50.0
        assert models.evaluations >= (2 if first_evaluation_fails else 1)
        scheduler = client.get("/v1/diagnostics", headers=AUTH).json()["scheduler"]
        assert scheduler["active_calls"] <= 1 and scheduler["queued_calls"] <= 2
        assert scheduler["rejected_submissions"] > 0
        client.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": True, "request_id": "finish-slow-roster"},
        )


def test_new_delivery_evidence_is_evaluated_after_the_initial_slow_roster_round(
    tmp_path: Path,
) -> None:
    path = independent_catalog(tmp_path / "later-evidence.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    path.write_text(
        json.dumps({"events": [catalog["events"][-1]]}, ensure_ascii=False), encoding="utf-8"
    )
    clock = Clock()
    models = SlowDecisions(first_evaluation_fails=False)
    with TestClient(
        create_app(
            db_path=tmp_path / "later-evidence.sqlite3",
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
            providers=AIProviders(models, models, "fixture"),
            scheduler_config=SchedulerConfig(max_active=1, max_queued=2),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "independent-3", "request_id": "later-evidence"},
        ).json()
        for completed in range(30):
            models.await_call(completed + 1)
            clock.advance(3)
            await_snapshot(
                client,
                event["event_id"],
                lambda state, elapsed=(completed + 1) * 3000: (
                    state["simulation_time_ms"] == elapsed
                ),
            )
            models.gates[completed].set()
            models.await_call(completed + 2)
        before = client.get(
            f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
        ).json()
        assert before["m"]["pending"] is False
        initial_batches = len(models.evaluation_inputs)
        submitted = client.post(
            f"/v1/events/{event['event_id']}/interventions",
            headers=AUTH,
            json={"request_id": "later-tea", "text": "请从社区仓库给长椅送一杯茶。"},
        )
        assert submitted.status_code == 202
        for completed in range(30, 45):
            clock.advance(3)
            await_snapshot(
                client,
                event["event_id"],
                lambda state, elapsed=(completed + 1) * 3000: (
                    state["simulation_time_ms"] == elapsed
                ),
            )
            models.gates[completed].set()
            models.await_call(completed + 2)
        after = client.get(
            f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
        ).json()
        assert after["deliveries"][0]["status"] == "delivered"
        arrival = next(fact for fact in after["facts"] if fact["kind"] == "delivery_arrival")
        assert any(
            arrival["id"] in {item["id"] for item in batch["evidence"]}
            for batch in models.evaluation_inputs[initial_batches:]
        ), "持续到期的人物任务不能永久吞掉送达事实的下一次评估。"
        assert after["m"]["pending"] is False and after["m"]["value"] == 50.0
        client.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": True, "request_id": "finish-later-evidence"},
        )


class ContinuingConversation(BackgroundModels):
    def __init__(self) -> None:
        super().__init__()
        self.entered = Condition()
        self.gates: list[Event] = []
        self.closed = False
        self.end_was_available = False
        self.evaluation_inputs: list[dict[str, Any]] = []

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        self.decisions.append(deepcopy(dict(state)))
        self.end_was_available |= any(option.startswith("end:") for option in options)
        option = next((item for item in options if item.startswith("reply:")), "wait")
        if option == "wait" and state["name"] == "甲":
            option = next((item for item in options if item.startswith("talk:")), "wait")
        return ModelResult(option, "fixture", "continuing-conversation", ModelUsage(requests=1))

    async def complete(
        self,
        role: str,
        state: Mapping[str, Any] | str,
        instructions: str,
        schema: Mapping[str, Any],
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        if role == "npc_dialogue":
            gate = Event()
            with self.entered:
                self.gates.append(gate)
                number = len(self.gates)
                if self.closed:
                    gate.set()
                self.entered.notify_all()
            await asyncio.to_thread(gate.wait)
            return ModelResult(
                {"text": f"这是自主继续的普通邻里对话第{number}句。"},
                "fixture",
                "continuing-speech",
                ModelUsage(requests=1),
            )
        if role == "npc_reflection":
            heard = [item for item in state["observations"] if item["kind"] == "utterance"]
            return ModelResult(
                {
                    "memory": {
                        "kind": "hearsay",
                        "text": "我记下本轮确实听见的邻里谈话。",
                        "evidence_ids": [heard[-1]["id"]],
                    },
                    "relation_updates": [],
                    "detection": {"explicit": False, "claim": "", "evidence_ids": []},
                },
                "fixture",
                "continuing-reflection",
            )
        if role == "goodwill_judge":
            self.evaluation_inputs.append(deepcopy(dict(state)))
        return await super().complete(role, state, instructions, schema)

    def await_speech(self, count: int) -> None:
        with self.entered:
            assert self.entered.wait_for(lambda: len(self.gates) >= count, timeout=2)

    async def aclose(self) -> None:
        with self.entered:
            self.closed = True
            for gate in self.gates:
                gate.set()


def test_continuing_conversation_keeps_autonomous_end_choices_and_allows_evaluation(
    tmp_path: Path,
) -> None:
    path = tiny_template(tmp_path / "continuing-conversation.json")
    clock = Clock()
    models = ContinuingConversation()
    with TestClient(
        create_app(
            db_path=tmp_path / "continuing-conversation.sqlite3",
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
            providers=AIProviders(models, models, "fixture"),
            scheduler_config=SchedulerConfig(max_active=1, max_queued=2),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "continuing-conversation"},
        ).json()
        for spoken in range(10):
            models.await_speech(spoken + 1)
            clock.advance(3)
            await_snapshot(
                client,
                event["event_id"],
                lambda state, elapsed=(spoken + 1) * 3000: state["simulation_time_ms"] == elapsed,
            )
            models.gates[spoken].set()
            models.await_speech(spoken + 2)
        snapshot = client.get(
            f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
        ).json()
        assert len(snapshot["dialogue_turns"]) >= 10
        assert len({turn["conversation_id"] for turn in snapshot["dialogue_turns"]}) == 1
        assert any(
            npc["intent"] and npc["intent"]["kind"] in {"speak", "respond"}
            for npc in snapshot["npcs"]
        )
        assert models.end_was_available
        assert len(models.evaluation_inputs) >= 2, "开放对话不能永久占住关系评估窗口。"
        assert len({batch["fact_version"] for batch in models.evaluation_inputs}) >= 2
        assert snapshot["m"]["value"] == 50.0
        client.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": True, "request_id": "finish-continuing-conversation"},
        )
