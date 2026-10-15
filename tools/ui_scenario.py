"""A labeled, offline model boundary for real Godot/HTTP lifecycle checks.

This tool supplies authored responses to the production application factory. It
does not set scores, facts or outcomes on the session, and never creates a live
provider. Only tools/run_game.py --scenario starts it, with a disposable save.
"""

from __future__ import annotations

import asyncio
import copy
import os
from collections import Counter
from collections.abc import Mapping, Sequence
from typing import Any

from choice.__main__ import serve
from choice.ai import (
    AIProviders,
    FailureCode,
    ModelFailure,
    ModelResult,
    ScriptedDecisionProvider,
    ScriptedLLMProvider,
)
from choice.ai.types import State
from choice.app import create_app
from choice.grounding import GROUNDING_ROLE, GroundingCheck, GroundingVerdict
from ui_social_content import social_choice, social_plan

PRIVATE_REASON = "私有评价标记：人物的记忆与真实意愿已由固定响应引用。"


class ScenarioModels:
    """Finite authored choices, explicitly different from real AI quality."""

    def __init__(self, scenario: str) -> None:
        self.crowd = scenario.startswith("crowd-")
        scenario = scenario.removeprefix("crowd-")
        if scenario not in {
            "success",
            "failure",
            "generated",
            "generation-retry",
            "traffic",
            "weather",
            "social",
            "social-cancel",
            "life",
        }:
            raise ValueError("Unknown offline UI scenario.")
        self.scenario = scenario
        self.choices: Counter[str] = Counter()
        self.generations = 0
        self.weather_requests = 0
        self.social_requests = 0

    async def choose(self, state: State, question: str, options: Sequence[str]) -> ModelResult[str]:
        await asyncio.sleep(0.03)
        if not isinstance(state, Mapping):
            return ModelResult(
                None,
                "fixture",
                "ui-scenario-v1",
                failure=ModelFailure(FailureCode.INVALID_REQUEST, "Expected an authored NPC view."),
            )
        npc_id = str(state.get("npc_id", ""))
        if self.scenario == "life":
            prefixes = (
                ["continue_rest:", "rest:"]
                if npc_id.endswith(":lin")
                else ["continue_care:", "water_plant:"]
            )
            choice = "wait"
            for prefix in prefixes:
                candidate = next((item for item in options if item.startswith(prefix)), None)
                if candidate is not None:
                    choice = candidate
                    break
            return await ScriptedDecisionProvider([choice]).choose(state, question, options)
        if self.scenario in {"social", "social-cancel"}:
            return await ScriptedDecisionProvider([social_choice(state, options)]).choose(
                state, question, options
            )
        if self.scenario == "weather":
            weather = state.get("life", {}).get("weather")
            choice = "wait"
            target = f"move:{state['event_id']}:right-seat"
            if (
                npc_id.endswith(":lin")
                and weather
                and weather["cloud"] > 0.11
                and target in options
            ):
                choice = target
            return await ScriptedDecisionProvider([choice]).choose(state, question, options)
        if self.scenario == "traffic":
            target = "right-seat" if npc_id.endswith(":lin") else "left-seat"
            choice = next(
                (
                    option
                    for option in options
                    if option.startswith("move:") and option.endswith(":" + target)
                ),
                "wait",
            )
            return await ScriptedDecisionProvider([choice]).choose(state, question, options)
        choice = "wait"
        replies = [option for option in options if option.startswith("reply:")]
        talks = [option for option in options if option.startswith("talk:")]
        endings = [option for option in options if option.startswith("end:")]
        if replies and self.choices[npc_id] < 2:
            choice = replies[0]
        elif endings and self.choices[npc_id] >= 2:
            choice = endings[0]
        elif talks and npc_id.endswith((":lin", ":person-01")) and self.choices[npc_id] == 0:
            choice = talks[0]
        elif self.crowd and npc_id.endswith((":person-01", ":person-02")):
            choice = next(
                (
                    code
                    for code in options
                    if code.startswith("move:") and code.endswith(":entry-table")
                ),
                "wait",
            )
        if choice.startswith(("talk:", "reply:", "end:")):
            self.choices[npc_id] += 1
        return await ScriptedDecisionProvider([choice]).choose(state, question, options)

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        await asyncio.sleep(0.05)
        if not isinstance(state, Mapping):
            return self.unavailable()
        output: dict[str, Any]
        if role == "event_generator":
            self.generations += 1
            # A visible preparation phase, including an authored invalid first
            # response in the retry case. This is only the external model seam.
            await asyncio.sleep(1.2)
            if self.scenario == "generation-retry" and self.generations == 1:
                output = {"npcs": []}
            else:
                people = []
                for index, slot in enumerate(state["slots"]):
                    memories = copy.deepcopy(slot["memories"])
                    for memory in memories:
                        memory["text"] = (
                            f"我记得今天来到共用小桌旁，这是第{index + 1}位人物自己的经历。"
                        )
                    people.append(
                        {
                            "slot_id": slot["id"],
                            "name": f"生成邻居{index + 1}",
                            "goals": [f"按自己的节奏完成第{index + 1}份日常小事"],
                            "traits": ["愿意听取邻居意见，但会保留自己的安排"],
                            "memories": memories,
                            "relations": [
                                {"target_slot_id": target, **relation}
                                for target, relation in slot["relations"].items()
                            ],
                        }
                    )
                output = {
                    "title": "小桌旁新的一天 · 生成验证",
                    "description": "每位邻居带着自己的生活安排来到共享小桌旁。",
                    "npcs": people,
                }
        elif role == "administrator":
            if self.scenario == "life":
                identity = str(state["request"]["event_id"])
                output = {
                    "status": "accepted",
                    "reason": "送来现有水与可重复使用的浇水工具，人物自行决定是否照料。",
                    "alternative": "",
                    "steps": [
                        {
                            "kind": "delivery",
                            "source_id": identity + ":supply",
                            "destination_id": identity + ":flowerbed",
                            "item_kind": item,
                            "quantity": 1,
                        }
                        for item in ["water", "watering_can"]
                    ],
                }
                return await ScriptedLLMProvider([output]).complete(
                    role, state, instructions, schema
                )
            if self.scenario in {"social", "social-cancel"}:
                output = social_plan(
                    str(state["request"]["event_id"]), discussion=self.social_requests > 0
                )
                self.social_requests += 1
                return await ScriptedLLMProvider([output]).complete(
                    role, state, instructions, schema
                )
            if self.scenario == "weather":
                identity = str(state["request"]["event_id"])
                profile = "clouds" if self.weather_requests == 0 else "rain"
                self.weather_requests += 1
                output = {
                    "status": "accepted",
                    "reason": "安排本地云层带来的普通渐变，人物自行安排去处。",
                    "alternative": "",
                    "steps": [
                        {
                            "kind": "transition_weather",
                            "source_id": identity + ":local-weather",
                            "profile_id": identity + ":" + profile,
                        }
                    ],
                }
                return await ScriptedLLMProvider([output]).complete(
                    role, state, instructions, schema
                )
            world = state["world"]
            item_kind = "tea" if self.scenario == "traffic" else "bench"
            destination = ":right-seat" if self.scenario == "traffic" else ":bench"
            stocks = [item for item in world["stocks"] if item["item_kind"] == item_kind]
            destinations = [item for item in world["locations"] if item["id"].endswith(destination)]
            if not stocks or not destinations:
                return self.unavailable()
            output = {
                "status": "accepted",
                "reason": "从社区服务点配送现有物资，到达后人物自行决定是否使用。",
                "alternative": "人物仍可选择不使用长椅。",
                "steps": [
                    {
                        "kind": "delivery",
                        "source_id": stocks[0]["source_id"],
                        "destination_id": destinations[0]["id"],
                        "item_kind": item_kind,
                        "quantity": 1,
                    }
                ],
            }
        elif role == "npc_dialogue":
            output = {"text": "我们可以轮流照顾花坛，也给想安静休息的邻居留个位置。"}
        elif role == "npc_reflection":
            evidence = [
                item for item in state.get("observations", []) if item.get("kind") != "facility"
            ]
            if not evidence:
                evidence = list(state.get("evidence", []))
            if not evidence:
                return self.unavailable()
            output = {
                "memory": {
                    "kind": "experience",
                    "text": "我记得这一条自己获得的记录：" + str(evidence[-1]["text"]),
                    "evidence_ids": [evidence[-1]["id"]],
                },
                "relation_updates": [],
                "detection": {"explicit": False, "claim": "", "evidence_ids": []},
            }
        elif role == "goodwill_judge":
            evidence = list(state["evidence"])
            for member in state["members"]:
                evidence.extend(member["memories"])
            if not evidence:
                return self.unavailable()
            # Authored boundary output for the test, never a production M formula.
            arrived = any("送达" in str(item["text"]) for item in evidence)
            score = (80.0 if self.scenario == "success" else 20.0) if arrived else 50.0
            if self.scenario in {"traffic", "weather", "social", "social-cancel", "life"}:
                score = 50.0
            output = {
                "value": score,
                "reason": PRIVATE_REASON,
                "evidence_ids": list(dict.fromkeys(item["id"] for item in evidence)),
                "covered_npc_ids": list(state["scoring_npc_ids"]),
            }
        elif role == GROUNDING_ROLE:
            canonical = state["canonical_input"]
            if not canonical["evidence"]:
                return self.unavailable()
            # Like the runtime grounding fixtures, this accepts only the authored
            # scenario reply to exercise settlement, not actual semantic quality.
            output = GroundingVerdict(
                checks=[
                    GroundingCheck(
                        quote=state["draft"]["reason"],
                        evidence_paths=["/evidence/0"],
                        basis="固定场景替身：只验证评分采用与结局，不代表真实语义判断。",
                        status="supported",
                    )
                ],
                reason="固定场景事实审校只验证运行机制，不代表真实语义质量。",
                evidence_ids=[canonical["evidence"][0]["id"]],
                covered_npc_ids=list(canonical["scoring_npc_ids"]),
                evidence_paths=["/evidence/0"],
                verdict="grounded",
            ).model_dump(mode="json")
        elif role == "detection_verifier":
            output = {
                "verified": False,
                "reason": "普通公开的邻里活动不构成暗中操控。",
                "evidence_ids": [],
            }
        else:
            return self.unavailable()
        return await ScriptedLLMProvider([output]).complete(role, state, instructions, schema)

    @staticmethod
    def unavailable() -> ModelResult[dict[str, Any]]:
        return ModelResult(
            None,
            "fixture",
            "ui-scenario-v1",
            failure=ModelFailure(
                FailureCode.INVALID_RESPONSE, "No authored UI response for this input."
            ),
        )

    async def aclose(self) -> None:
        pass


def main() -> None:
    models = ScenarioModels(os.environ["CHOICE_UI_SCENARIO"])
    app = create_app(
        db_path=os.environ["CHOICE_DB_PATH"],
        session_token=os.environ["CHOICE_SESSION_TOKEN"],
        template_path=os.environ["CHOICE_TEMPLATE_PATH"],
        providers=AIProviders(models, models, "fixture"),
        tick_interval_seconds=0.1,
    )
    asyncio.run(serve(app, "127.0.0.1", int(os.environ["CHOICE_PORT"])))


if __name__ == "__main__":
    main()
