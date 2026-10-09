"""Real dialogue turns and sourced cognition through the public session."""

import asyncio
import json
from collections.abc import Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from threading import Event
from typing import Any

from choice.ai import (
    AIProviders,
    FailureCode,
    ModelFailure,
    ModelResult,
    ModelUsage,
    UnconfiguredDecisionProvider,
    UnconfiguredLLMProvider,
)
from choice.app import create_app
from fastapi.testclient import TestClient
from test_npc_actions import AUTH, TOKEN, Clock, await_snapshot, tiny_template


class ConversationModels:
    def __init__(self) -> None:
        self.requests: list[dict[str, Any]] = []
        self.started = False
        self.replied = False

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        self.requests.append({"role": "decision", "state": deepcopy(dict(state))})
        option = "wait"
        if state["name"] == "甲" and not self.started:
            option = next((item for item in options if item.startswith("talk:")), "wait")
            self.started = option != "wait"
        elif state["name"] == "乙" and not self.replied:
            option = next((item for item in options if item.startswith("reply:")), "wait")
            self.replied = option != "wait"
        return ModelResult(option, "fixture", "conversation", ModelUsage(requests=1))

    async def complete(
        self,
        role: str,
        state: Mapping[str, Any] | str,
        instructions: str,
        schema: Mapping[str, Any],
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        self.requests.append({"role": role, "state": deepcopy(dict(state)), "schema": dict(schema)})
        payload: dict[str, Any]
        if role == "npc_dialogue":
            payload = {
                "text": "我们一起整理公共桌吧。" if state["name"] == "甲" else "我愿意和你一起做。"
            }
        elif role == "npc_reflection":
            heard = [item for item in state["observations"] if item["kind"] == "utterance"]
            assert heard
            target = next(
                item["id"] for item in state["relationship_targets"] if item["name"] in {"甲", "乙"}
            )
            payload = {
                "memory": {
                    "kind": "hearsay",
                    "text": "我记得亲耳听到的邻里邀请。",
                    "evidence_ids": [heard[-1]["id"]],
                },
                "relation_updates": [
                    {"npc_id": target, "trust": 65.0, "description": "亲耳听到愿意合作的邀请。"}
                ],
                "detection": {"explicit": False, "claim": "", "evidence_ids": []},
            }
        else:
            return ModelResult(
                None,
                "fixture",
                "conversation",
                failure=ModelFailure(FailureCode.UNCONFIGURED, "此测试只提供人物语言输出。"),
            )
        return ModelResult(payload, "fixture", "conversation", ModelUsage(requests=1))

    async def aclose(self) -> None:
        pass


def test_dialogue_replies_to_committed_turn_and_only_actual_listeners_remember(
    tmp_path: Path,
) -> None:
    path = tiny_template(tmp_path / "conversation.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    third = deepcopy(catalog["events"][0]["npcs"][0])
    third.update(id="c", name="丙", x=230.0)
    third["memories"][0].update(id="c-private", source="c", text="丙的私人标记，不能传给别人。")
    catalog["events"][0]["npcs"].append(third)
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    clock = Clock()
    models = ConversationModels()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(models, models, "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "enter-dialogue"},
        ).json()
        client.post(
            f"/v1/events/{event['event_id']}/interventions",
            headers=AUTH,
            json={
                "request_id": "private-player-text",
                "text": "玩家的秘密输入标记，不是人物亲见。",
            },
        )
        clock.advance(0.1)
        spoken = await_snapshot(
            client, event["event_id"], lambda state: len(state["dialogue"]) >= 2
        )
        reflected = await_snapshot(
            client,
            event["event_id"],
            lambda state: all(
                any("亲耳听到的邻里邀请" in memory["text"] for memory in npc["memories"])
                for npc in state["npcs"]
                if npc["name"] in {"甲", "乙"}
            ),
        )
        turns = spoken["dialogue_turns"]
        assert turns[1]["reply_to_id"] == turns[0]["id"]
        assert turns[1]["index"] == 1 and turns[0]["index"] == 0
        distant = next(npc for npc in reflected["npcs"] if npc["name"] == "丙")
        assert len(distant["memories"]) == 1
        assert distant["id"] not in turns[0]["listener_ids"]
        for npc in reflected["npcs"]:
            if npc["name"] in {"甲", "乙"}:
                assert any(relation["trust"] == 65.0 for relation in npc["relations"].values())
        requests = [
            item
            for item in models.requests
            if item["role"] in {"decision", "npc_dialogue", "npc_reflection"}
        ]
        for request in requests:
            serialized = json.dumps(request["state"], ensure_ascii=False)
            assert "玩家的秘密输入标记" not in serialized
            if request["state"]["name"] != "丙":
                assert "丙的私人标记" not in serialized
        reply = next(
            item
            for item in requests
            if item["role"] == "npc_dialogue" and item["state"]["name"] == "乙"
        )
        assert reply["state"]["conversation"]["previous_turn"]["id"] == turns[0]["id"]
        assert reply["schema"]["additionalProperties"] is False


def test_actual_turns_sources_and_personal_reflections_survive_a_saved_reopen(
    tmp_path: Path,
) -> None:
    path = tiny_template(tmp_path / "persisted-conversation.json")
    clock = Clock()
    models = ConversationModels()
    db_path = tmp_path / "world.sqlite3"
    with TestClient(
        create_app(
            db_path=db_path,
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(models, models, "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "last-seat", "request_id": "enter-persistent"},
        ).json()
        await_snapshot(
            client,
            event["event_id"],
            lambda state: (
                len(state["dialogue"]) >= 2
                and all(
                    any("亲耳听到的邻里邀请" in memory["text"] for memory in npc["memories"])
                    for npc in state["npcs"]
                )
            ),
        )
        client.post(
            "/v1/session/pause", headers=AUTH, json={"paused": True, "request_id": "save-dialogue"}
        )
        before = client.get(
            f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
        ).json()
        assert client.post("/v1/session/shutdown", headers=AUTH).json() == {"saved": True}
    clock.advance(1000)
    with TestClient(
        create_app(
            db_path=db_path,
            session_token=TOKEN,
            template_path=path,
            clock=clock,
            providers=AIProviders(
                UnconfiguredDecisionProvider(), UnconfiguredLLMProvider(), "unconfigured"
            ),
        )
    ) as reopened:
        after = reopened.get(
            f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
        ).json()
        assert after["paused"] is True
        for field in (
            "npcs",
            "props",
            "dialogue",
            "dialogue_turns",
            "facts",
            "fact_version",
            "simulation_time_ms",
        ):
            assert after[field] == before[field]
        limited = reopened.get(f"/v1/events/{event['event_id']}/snapshot", headers=AUTH).json()
        assert all("memories" not in npc and "relations" not in npc for npc in limited["npcs"])
        assert all(fact["public"] for fact in limited["facts"])


class ParallelConversationModels(ConversationModels):
    def __init__(self) -> None:
        super().__init__()
        self.started_by: set[str] = set()
        self.replied_by: set[str] = set()
        self.entered = Event()
        self.release = Event()

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        self.requests.append({"role": "decision", "state": deepcopy(dict(state))})
        name = str(state["name"])
        option = "wait"
        if name in {"甲", "丙"} and name not in self.started_by:
            option = next((item for item in options if item.startswith("talk:")), "wait")
            if option != "wait":
                self.started_by.add(name)
        elif name in {"乙", "丁"} and name not in self.replied_by:
            option = next((item for item in options if item.startswith("reply:")), "wait")
            if option != "wait":
                self.replied_by.add(name)
        return ModelResult(option, "fixture", "parallel-conversation")

    async def complete(
        self,
        role: str,
        state: Mapping[str, Any] | str,
        instructions: str,
        schema: Mapping[str, Any],
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        self.requests.append({"role": role, "state": deepcopy(dict(state))})
        if role == "npc_dialogue":
            if state["name"] == "甲":
                self.entered.set()
                await asyncio.to_thread(self.release.wait)
            return ModelResult(
                {"text": str(state["name"]) + "提出自己的公开邻里安排。"},
                "fixture",
                "parallel-conversation",
            )
        if role == "npc_reflection":
            utterance = next(
                item for item in reversed(state["observations"]) if item["kind"] == "utterance"
            )
            return ModelResult(
                {
                    "memory": {
                        "kind": "hearsay",
                        "text": "我记得自己听到的那一轮发言。",
                        "evidence_ids": [utterance["id"]],
                    },
                    "relation_updates": [],
                    "detection": {"explicit": False, "claim": "", "evidence_ids": []},
                },
                "fixture",
                "parallel-conversation",
            )
        return ModelResult(
            None,
            "fixture",
            "parallel-conversation",
            failure=ModelFailure(FailureCode.UNCONFIGURED, "无裁判输出。"),
        )

    async def aclose(self) -> None:
        self.release.set()


def test_slow_speech_does_not_block_an_independent_conversation_or_expand_knowledge(
    tmp_path: Path,
) -> None:
    path = tiny_template(tmp_path / "parallel-conversation.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    original = catalog["events"][0]["npcs"]
    for seed, identity, name, x in (
        (original[0], "c", "丙", 600.0),
        (original[1], "d", "丁", 620.0),
    ):
        npc = deepcopy(seed)
        npc.update(id=identity, name=name, x=x)
        npc["memories"][0].update(
            id=identity + "-private", source=identity, text=name + "专属秘密标记。"
        )
        original.append(npc)
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    models = ParallelConversationModels()
    clock = Clock()
    try:
        with TestClient(
            create_app(
                db_path=tmp_path / "world.sqlite3",
                session_token=TOKEN,
                template_path=path,
                clock=clock,
                tick_interval_seconds=0.005,
                providers=AIProviders(models, models, "fixture"),
            )
        ) as client:
            event = client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": "last-seat", "request_id": "enter-parallel"},
            ).json()
            assert models.entered.wait(1)
            independent = await_snapshot(
                client, event["event_id"], lambda state: len(state["dialogue"]) >= 2
            )
            assert all(
                turn["speaker_id"].endswith((":c", ":d")) for turn in independent["dialogue_turns"]
            )
            for view in ("full", "limited", "full", "limited"):
                client.get(f"/v1/events/{event['event_id']}/snapshot?view={view}", headers=AUTH)
            clock.advance(1)
            models.release.set()
            completed = await_snapshot(
                client, event["event_id"], lambda state: len(state["dialogue"]) == 4
            )
            assert completed["simulation_time_ms"] == 1000
            for request in models.requests:
                if request["role"] not in {"decision", "npc_dialogue", "npc_reflection"}:
                    continue
                serialized = json.dumps(request["state"], ensure_ascii=False)
                own_name = request["state"]["name"]
                for other_name in {"丙", "丁"} - {own_name}:
                    assert other_name + "专属秘密标记" not in serialized
                if own_name in {"甲", "乙"}:
                    assert "丙提出自己的公开邻里安排" not in serialized
                    assert "丁提出自己的公开邻里安排" not in serialized
    finally:
        models.release.set()
