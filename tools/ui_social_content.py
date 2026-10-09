"""Finite authored content and model choices for the real social UI check."""

from collections.abc import Mapping, Sequence
from typing import Any


def social_scene(scene: dict[str, Any]) -> dict[str, Any]:
    scene.update(
        template_id="ui-social",
        title="公共桌旁的邀请 · 开发验证",
        description="参加邀请、作出承诺与讨论座位规则，都由每个人自己决定。",
    )
    for npc, position in zip(
        scene["npcs"], [(430.0, 250.0), (470.0, 250.0), (450.0, 280.0)], strict=True
    ):
        npc.update(x=position[0], y=position[1])
    for prop in scene["props"]:
        if prop["id"] in {"bench", "common-table"}:
            prop.update(x=450.0, y=250.0, capacity=1 if prop["id"] == "bench" else 4)
    scene["supply_sources"][0].update(x=300.0, y=250.0, dispatch_delay_ms=800)
    scene["modules"].append(
        {"name": "social", "dependencies": ["movement", "facilities", "conversation", "delivery"]}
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
                "response_window_ms": 6000,
                "activity_window_ms": 10000,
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
                "turn_options_ms": [5000, 10000],
                "nomination_ms": 6000,
                "voting_ms": 6000,
                "authorization_ms": 6000,
                "quorum": 2,
                "approval_votes": 2,
                "version": "1",
            }
        ],
    }
    return scene


def social_choice(state: Mapping[str, Any], options: Sequence[str]) -> str:
    seed = str(state["npc_id"]).rsplit(":", 1)[1]
    priorities = [
        {"lin": "promise_attendance:", "chen": "decline_invitation:", "zhou": "accept_invitation:"}[
            seed
        ]
    ]
    if seed == "lin":
        priorities += ["propose_rule:", "vote_rule:", "authorize_rule:"]
    elif seed == "chen":
        priorities += ["oppose_rules:"]
    else:
        priorities += ["vote_rule:"]
    priorities += ["continue_queue:", "continue_seat:", "request_seat:", "continue_commitment:"]
    for prefix in priorities:
        choice = next((item for item in options if item.startswith(prefix)), None)
        if choice is not None:
            return choice
    if seed == "lin" and any(
        item.get("kind") == "own_commitment" for item in state.get("observations", [])
    ):
        choice = f"use:{state['event_id']}:common-table"
        if choice in options:
            return choice
    return "wait"


def social_plan(event_id: str, *, discussion: bool) -> dict[str, Any]:
    step: dict[str, Any]
    if discussion:
        step = {
            "kind": "open_resource_discussion",
            "source_id": event_id + ":store",
            "resource_id": event_id + ":bench",
            "topic": "大家讨论怎样轮流使用这张长椅。",
            "governance_version": "1",
        }
    else:
        step = {
            "kind": "publish_invitation",
            "source_id": event_id + ":store",
            "facility_id": event_id + ":common-table",
            "audience_ids": [event_id + ":" + seed for seed in ("lin", "chen", "zhou")],
            "title": "公共桌旁稍坐片刻",
            "topic": "愿意的话，来公共桌旁稍坐；也可以保留自己的安排。",
            "profile_id": "short_meeting",
        }
    return {
        "status": "accepted",
        "reason": "通过社区服务点送达公开公告，每人自行决定是否回应。",
        "alternative": "",
        "steps": [step],
    }
