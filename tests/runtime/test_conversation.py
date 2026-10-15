"""Real dialogue turns and sourced cognition through the public session."""

import asyncio
import json
from collections.abc import Mapping, Sequence
from copy import deepcopy
from pathlib import Path
from threading import Event
from typing import Any

import pytest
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

from tests.support.grounding_fixture import grounded_payload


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


SOURCE_A = "我看到一辆陌生货车停在社区门口。"
SOURCE_B = "邻居亲口说，今天有人给几户居民送茶。"
UNCERTAIN_INFERENCE = "货车与送茶可能有关，但我还不知道是否只是普通配送。"
LATER_INFERENCE = "我再次考虑自己的推断，仍不能把猜测当成亲眼确认的安排。"
PRIVATE_VERDICT = "核验者认为两条材料和中间推断仍不能证明有人暗中操控。"


class ChainedEvidenceModels(ConversationModels):
    def __init__(self) -> None:
        super().__init__()
        self.allow_reply = Event()
        self.used_seat = False

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        if state["name"] == "甲" and not self.used_seat:
            self.used_seat = True
            self.requests.append({"role": "decision", "state": deepcopy(dict(state))})
            return ModelResult(
                next(option for option in options if option.startswith("use:")),
                "fixture",
                "conversation",
            )
        if state["name"] == "乙" and not self.allow_reply.is_set():
            self.requests.append({"role": "decision", "state": deepcopy(dict(state))})
            return ModelResult("wait", "fixture", "conversation")
        return await super().choose(state, question, options)

    async def complete(
        self,
        role: str,
        state: Mapping[str, Any] | str,
        instructions: str,
        schema: Mapping[str, Any],
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        output: dict[str, Any]
        if role == "npc_reflection" and state["name"] == "甲":
            previous = next(
                (
                    memory
                    for memory in state["self"]["memories"]
                    if memory["text"] == UNCERTAIN_INFERENCE
                ),
                None,
            )
            if previous is None:
                references = [
                    next(item["id"] for item in state["observations"] if item["text"] == text)
                    for text in (SOURCE_A, SOURCE_B)
                ]
            else:
                references = [previous["id"]]
            detection_references = []
            if previous is not None:
                activity = next(
                    item for item in state["observations"] if item["kind"] == "activity"
                )
                experience = next(
                    memory
                    for memory in state["self"]["memories"]
                    if memory["kind"] == "experience" and memory["evidence_ids"] == [activity["id"]]
                )
                detection_references = [previous["id"], activity["id"], experience["id"]]
            output = {
                "memory": {
                    "kind": "inference",
                    "text": UNCERTAIN_INFERENCE if previous is None else LATER_INFERENCE,
                    "evidence_ids": references,
                },
                "relation_updates": [],
                "detection": {
                    "explicit": previous is not None,
                    "claim": "我确认有人通过送茶暗中操控邻居关系。" if previous else "",
                    "evidence_ids": detection_references,
                },
            }
        elif role == "goodwill_judge":
            output = {
                "value": 100.0
                if any(
                    memory["text"].endswith(LATER_INFERENCE)
                    for member in state["members"]
                    for memory in member["memories"]
                )
                else 50.0,
                "reason": "邻里关系保持普通，仍有需要澄清的信息。",
                "evidence_ids": [state["evidence"][0]["id"]],
                "covered_npc_ids": list(state["scoring_npc_ids"]),
            }
        elif role == "detection_verifier":
            output = {
                "verified": False,
                "reason": PRIVATE_VERDICT,
                "evidence_ids": list(state["candidate"]["evidence_ids"]),
            }
        elif role == "goodwill_grounding":
            output = grounded_payload(state)
        else:
            return await super().complete(role, state, instructions, schema)
        self.requests.append(
            {"role": role, "state": deepcopy(dict(state)), "output": deepcopy(output)}
        )
        return ModelResult(output, "fixture", "conversation", ModelUsage(requests=1))


def test_referencing_an_inference_keeps_its_identity_uncertainty_and_all_sources(
    tmp_path: Path,
) -> None:
    path = tiny_template(tmp_path / "chained-evidence.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    catalog["events"][0]["npcs"][0]["memories"] = [
        {
            "id": identity,
            "kind": kind,
            "text": text,
            "source": "a",
            "simulation_time_ms": 0,
        }
        for identity, kind, text in (
            ("source-a", "experience", SOURCE_A),
            ("source-b", "hearsay", SOURCE_B),
        )
    ]
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    clock = Clock()
    models = ChainedEvidenceModels()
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
            json={"template_id": "last-seat", "request_id": "enter-chained-evidence"},
        ).json()
        first = await_snapshot(
            client,
            event["event_id"],
            lambda state: any(
                memory["text"] == UNCERTAIN_INFERENCE
                for npc in state["npcs"]
                for memory in npc["memories"]
            ),
        )
        intermediate = next(
            memory
            for npc in first["npcs"]
            if npc["name"] == "甲"
            for memory in npc["memories"]
            if memory["text"] == UNCERTAIN_INFERENCE
        )
        assert intermediate["kind"] == "inference"
        assert len(intermediate["evidence_ids"]) == 2
        models.allow_reply.set()
        clock.advance(5.1)
        later = await_snapshot(
            client,
            event["event_id"],
            lambda state: any(
                request["role"] == "detection_verifier" for request in models.requests
            ),
        )
        verifier = next(
            request["state"]
            for request in models.requests
            if request["role"] == "detection_verifier"
        )
        proposed_references = next(
            request["output"]["detection"]["evidence_ids"]
            for request in models.requests
            if request["role"] == "npc_reflection"
            and request.get("output", {}).get("detection", {}).get("explicit") is True
        )
        assert len(set(proposed_references)) == 3
        assert verifier["candidate"]["evidence_ids"] == proposed_references
        assert proposed_references[0] == intermediate["id"]
        materials = {item["id"]: item for item in verifier["evidence"]}
        assert materials[intermediate["id"]]["kind"] == "inference"
        assert UNCERTAIN_INFERENCE in materials[intermediate["id"]]["text"]
        assert materials[intermediate["id"]]["source_ids"] == intermediate["evidence_ids"]
        assert [materials[identity]["text"] for identity in intermediate["evidence_ids"]] == [
            SOURCE_A,
            SOURCE_B,
        ]
        assert materials[proposed_references[1]]["kind"] == "activity"
        assert materials[proposed_references[2]]["kind"] == "experience"
        assert materials[proposed_references[2]]["source_ids"] == [proposed_references[1]]
        downstream = next(
            memory
            for npc in later["npcs"]
            if npc["name"] == "甲"
            for memory in npc["memories"]
            if memory["text"] == LATER_INFERENCE
        )
        assert downstream["evidence_ids"] == [intermediate["id"]]
        settled = await_snapshot(
            client,
            event["event_id"],
            lambda state: state["m"]["value"] == 100.0 and not state["m"]["pending"],
        )
        assert settled["outcome"] == "success"
        await_snapshot(
            client,
            event["event_id"],
            lambda _: any(
                request["role"] == "decision"
                and request["state"]["name"] == "甲"
                and any(
                    memory["id"] == downstream["id"]
                    for memory in request["state"]["self"]["memories"]
                )
                for request in models.requests
            ),
        )
        own_request = next(
            request["state"]
            for request in reversed(models.requests)
            if request["role"] == "decision" and request["state"]["name"] == "甲"
        )
        own_memories = {memory["id"]: memory for memory in own_request["self"]["memories"]}
        assert own_memories[intermediate["id"]] == intermediate
        assert own_memories[downstream["id"]]["evidence_ids"] == [intermediate["id"]]
        assert PRIVATE_VERDICT not in json.dumps(own_request, ensure_ascii=False)
        assert "乙只告诉自己" not in json.dumps(verifier, ensure_ascii=False)
        limited = client.get(
            f"/v1/events/{event['event_id']}/snapshot?view=limited", headers=AUTH
        ).json()
        assert UNCERTAIN_INFERENCE not in json.dumps(limited, ensure_ascii=False)


class InterruptedConversationModels(ConversationModels):
    def __init__(self, held_speaker: str) -> None:
        super().__init__()
        self.held_speaker = held_speaker
        self.entered = Event()
        self.release = Event()
        self.recovered = Event()
        self.moved = False

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        assert isinstance(state, Mapping)
        self.requests.append({"role": "decision", "state": deepcopy(dict(state))})
        option = "wait"
        name = state["name"]
        if self.entered.is_set() and name != self.held_speaker and not self.moved:
            option = next((item for item in options if item.startswith("move:")), "wait")
            self.moved = option != "wait"
        elif name == "甲" and not self.started:
            option = next((item for item in options if item.startswith("talk:")), "wait")
            self.started = option != "wait"
        elif name == "乙" and not self.replied and self.held_speaker == "乙":
            option = next((item for item in options if item.startswith("reply:")), "wait")
            self.replied = option != "wait"
        if name == self.held_speaker and self.entered.is_set():
            self.recovered.set()
        return ModelResult(option, "fixture", "interrupted-conversation")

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
            if state["name"] == self.held_speaker:
                self.entered.set()
                await asyncio.to_thread(self.release.wait)
                text = "这句话只有在对方仍能听见时才可以说出。"
            else:
                text = "邻居，我们聊一聊吧。"
            return ModelResult({"text": text}, "fixture", "interrupted-conversation")
        if role == "npc_reflection":
            source = next(
                item for item in reversed(state["observations"]) if item["kind"] != "facility"
            )
            return ModelResult(
                {
                    "memory": {
                        "kind": "inference",
                        "text": "我记得自己实际知道的变化。",
                        "evidence_ids": [source["id"]],
                    },
                    "relation_updates": [],
                    "detection": {"explicit": False, "claim": "", "evidence_ids": []},
                },
                "fixture",
                "interrupted-conversation",
            )
        return ModelResult(
            None,
            "fixture",
            "interrupted-conversation",
            failure=ModelFailure(FailureCode.UNCONFIGURED, "没有提供裁判输出。"),
        )

    async def aclose(self) -> None:
        self.release.set()


@pytest.mark.parametrize("held_speaker", ["甲", "乙"])
def test_departed_listener_interrupts_speech_and_allows_a_new_choice_without_erasing_turns(
    tmp_path: Path, held_speaker: str
) -> None:
    path = tiny_template(tmp_path / "interrupted-conversation.json")
    catalog = json.loads(path.read_text(encoding="utf-8"))
    catalog["events"][0]["props"][0]["x"] = 310.0
    path.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    clock = Clock()
    models = InterruptedConversationModels(held_speaker)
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
                json={"template_id": "last-seat", "request_id": "enter-interrupted-dialogue"},
            ).json()
            assert models.entered.wait(1.0)
            before = client.get(
                f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
            ).json()
            turns = before["dialogue_turns"]
            assert len(turns) == (0 if held_speaker == "甲" else 1)
            clock.advance(2.1)
            await_snapshot(
                client,
                event["event_id"],
                lambda state: any(
                    npc["name"] != held_speaker
                    and npc["intent"] is not None
                    and npc["intent"]["kind"] == "move"
                    for npc in state["npcs"]
                ),
            )
            clock.advance(2.1)
            await_snapshot(
                client,
                event["event_id"],
                lambda state: any(
                    npc["name"] != held_speaker and npc["x"] == 310.0 for npc in state["npcs"]
                ),
            )
            models.release.set()
            clock.advance(5.1)
            recovered = await_snapshot(
                client,
                event["event_id"],
                lambda state: (
                    models.recovered.is_set()
                    and any(
                        npc["name"] == held_speaker
                        and npc["intent"] is not None
                        and npc["intent"]["kind"] == "wait"
                        for npc in state["npcs"]
                    )
                ),
            )
            assert recovered["dialogue_turns"] == turns
            assert "这句话只有在对方仍能听见" not in str(recovered["dialogue"])
            mover = next(npc for npc in recovered["npcs"] if npc["name"] != held_speaker)
            assert mover["x"] == 310.0
            for turn in turns:
                for npc in recovered["npcs"]:
                    if npc["id"] in turn["listener_ids"]:
                        assert any(
                            memory["evidence_ids"] == [turn["id"]]
                            and turn["text"] in memory["text"]
                            for memory in npc["memories"]
                        )
            fresh_request = next(
                request["state"]
                for request in reversed(models.requests)
                if request["role"] == "decision" and request["state"]["name"] == held_speaker
            )
            assert not any(
                action["id"].startswith(("talk:", "reply:")) for action in fresh_request["actions"]
            )
    finally:
        models.release.set()
