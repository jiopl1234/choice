"""Slow failed language work cannot withhold a member's first action opportunity."""

import asyncio
import json
from collections.abc import Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from threading import Condition, Event
from typing import Any

from choice.ai import AIProviders, FailureCode, ModelFailure, ModelResult
from choice.app import create_app
from choice.scheduling import SchedulerConfig
from fastapi.testclient import TestClient
from test_npc_actions import AUTH, TOKEN, Clock, await_snapshot, tiny_template

from tests.support.grounding_fixture import grounded_payload


class SlowFailedReflections:
    def __init__(self) -> None:
        self.entered = Condition()
        self.gates: list[Event] = []
        self.closed = False
        self.first_wait_started = Event()
        self.release_first_wait = Event()
        self.started_conversation = False
        self.decisions: list[dict[str, Any]] = []
        self.judgments: list[dict[str, Any]] = []

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        first = not any(request["npc_id"] == state["npc_id"] for request in self.decisions)
        self.decisions.append(deepcopy(dict(state)))
        if state["name"] == "甲" and not self.started_conversation:
            option = next(option for option in options if option.startswith("talk:"))
            self.started_conversation = True
            return ModelResult(option, "fixture", "live-progress-fixture")
        if state["name"] == "乙" and first:
            self.first_wait_started.set()
            await asyncio.to_thread(self.release_first_wait.wait)
        return ModelResult("wait", "fixture", "live-progress-fixture")

    async def complete(
        self,
        role: str,
        state: Mapping[str, Any] | str,
        instructions: str,
        schema: Mapping[str, Any],
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        if role == "goodwill_grounding":
            return ModelResult(grounded_payload(state), "fixture", "live-progress-fixture")
        if role == "npc_dialogue":
            return ModelResult({"text": "邻居们下午好。"}, "fixture", "live-progress-fixture")
        if role == "npc_reflection":
            gate = Event()
            with self.entered:
                self.gates.append(gate)
                if self.closed:
                    gate.set()
                self.entered.notify_all()
            await asyncio.to_thread(gate.wait)
            return ModelResult(
                None,
                "fixture",
                "live-progress-fixture",
                failure=ModelFailure(FailureCode.INVALID_RESPONSE, "反思响应没有合法内容。"),
            )
        assert role == "goodwill_judge"
        with self.entered:
            self.judgments.append(deepcopy(dict(state)))
            self.entered.notify_all()
        return ModelResult(
            {
                "value": 60.0,
                "reason": "三位人物的真实处境已完整提交给外部裁判。",
                "evidence_ids": [state["evidence"][0]["id"]],
                "covered_npc_ids": list(state["scoring_npc_ids"]),
            },
            "fixture",
            "live-progress-fixture",
        )

    def await_reflection_or_judgment(self, count: int) -> bool:
        with self.entered:
            assert self.entered.wait_for(
                lambda: len(self.gates) >= count or bool(self.judgments), timeout=2
            )
            return bool(self.judgments)

    async def aclose(self) -> None:
        with self.entered:
            self.closed = True
            self.release_first_wait.set()
            for gate in self.gates:
                gate.set()


def test_slow_invalid_reflections_allow_first_decisions_and_complete_roster_evaluation(
    tmp_path: Path,
) -> None:
    path = tiny_template(tmp_path / "known-roster.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    third = deepcopy(catalog["events"][0]["npcs"][0])
    third.update(id="c", name="丙", x=130.0)
    third["memories"][0].update(id="c-private", source="c", text="丙只告诉自己：今天看过一本书。")
    catalog["events"][0]["npcs"].append(third)
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    models = SlowFailedReflections()
    clock = Clock()
    with TestClient(
        create_app(
            db_path=tmp_path / "slow-language.sqlite3",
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
            json={"template_id": "last-seat", "request_id": "first-round-after-reflection"},
        ).json()
        assert models.first_wait_started.wait(timeout=2)
        await_snapshot(
            client, event["event_id"], lambda state: state["runtime"]["queued_calls"] == 2
        )
        models.release_first_wait.set()
        await_snapshot(client, event["event_id"], lambda state: len(state["dialogue_turns"]) >= 1)
        for completed in range(8):
            if models.await_reflection_or_judgment(completed + 1):
                break
            clock.advance(6)
            await_snapshot(
                client,
                event["event_id"],
                lambda state, elapsed=(completed + 1) * 6000: (
                    state["simulation_time_ms"] == elapsed
                ),
            )
            models.gates[completed].set()
        snapshot = await_snapshot(
            client, event["event_id"], lambda state: state["m"]["value"] == 60.0
        )
        roster = {npc["id"] for npc in event["npcs"]}
        assert {request["npc_id"] for request in models.decisions} == roster
        assert set(models.judgments[0]["scoring_npc_ids"]) == roster
        assert {member["npc_id"] for member in models.judgments[0]["members"]} == roster
        assert snapshot["outcome"] == "challenge"
        listener_decision = next(request for request in models.decisions if request["name"] == "丙")
        assert snapshot["dialogue_turns"][0]["id"] in {
            observation["id"] for observation in listener_decision["observations"]
        }
        for request in models.decisions:
            text = json.dumps(request, ensure_ascii=False)
            if request["name"] == "甲":
                assert "昨夜没有睡好" in text
                assert "在等家人的消息" not in text and "今天看过一本书" not in text
            elif request["name"] == "乙":
                assert "在等家人的消息" in text
                assert "昨夜没有睡好" not in text and "今天看过一本书" not in text
            else:
                assert "今天看过一本书" in text
                assert "昨夜没有睡好" not in text and "在等家人的消息" not in text
