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

PRIVATE_REASON = "私有评价标记：人物的记忆与真实意愿已由固定响应引用。"


class ScenarioModels:
    """Finite authored choices, explicitly different from real AI quality."""

    def __init__(self, scenario: str) -> None:
        if scenario not in {"success", "failure", "generated", "generation-retry"}:
            raise ValueError("Unknown offline UI scenario.")
        self.scenario = scenario
        self.choices: Counter[str] = Counter()
        self.generations = 0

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
        choice = "wait"
        replies = [option for option in options if option.startswith("reply:")]
        talks = [option for option in options if option.startswith("talk:")]
        endings = [option for option in options if option.startswith("end:")]
        if replies and self.choices[npc_id] < 2:
            choice = replies[0]
        elif endings and self.choices[npc_id] >= 2:
            choice = endings[0]
        elif talks and npc_id.endswith(":lin") and self.choices[npc_id] == 0:
            choice = talks[0]
        if choice != "wait":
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
            world = state["world"]
            stocks = [item for item in world["stocks"] if item["item_kind"] == "bench"]
            destinations = [item for item in world["locations"] if item["id"].endswith(":bench")]
            if not stocks or not destinations:
                return self.unavailable()
            output = {
                "status": "accepted",
                "reason": "从庭院物资点送来一张长椅，增加大家可以自愿使用的休息位置。",
                "alternative": "人物仍可选择不使用长椅。",
                "steps": [
                    {
                        "kind": "delivery",
                        "source_id": stocks[0]["source_id"],
                        "destination_id": destinations[0]["id"],
                        "item_kind": "bench",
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
            output = {
                "value": score,
                "reason": PRIVATE_REASON,
                "evidence_ids": list(dict.fromkeys(item["id"] for item in evidence)),
                "covered_npc_ids": list(state["scoring_npc_ids"]),
            }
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
