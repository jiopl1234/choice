"""A shipped scene must offer an actual route into voluntary conversation."""

from collections.abc import Mapping, Sequence
from pathlib import Path
from time import sleep
from typing import Any

from choice.ai import AIProviders, FailureCode, ModelFailure, ModelResult
from choice.app import create_app
from fastapi.testclient import TestClient
from test_npc_actions import AUTH, TOKEN, Clock


class MeetingModels:
    def __init__(self) -> None:
        self.options_seen: list[str] = []

    async def choose(
        self, state: Mapping[str, Any] | str, question: str, options: Sequence[str]
    ) -> ModelResult[str]:
        self.options_seen.extend(options)
        selected = next((option for option in options if option.startswith("talk:")), None)
        if selected is None:
            selected = next(
                (
                    option
                    for option in options
                    if option.startswith("move:") and option.endswith(":common-table")
                ),
                "wait",
            )
        return ModelResult(selected, "fixture", "ordinary-meeting")

    async def complete(
        self,
        role: str,
        state: Mapping[str, Any] | str,
        instructions: str,
        schema: Mapping[str, Any],
    ) -> ModelResult[dict[str, Any]]:
        if role == "npc_dialogue":
            return ModelResult(
                {"text": "下午好，在这里休息一会儿吗？"}, "fixture", "ordinary-meeting"
            )
        return ModelResult(
            None,
            "fixture",
            "ordinary-meeting",
            failure=ModelFailure(FailureCode.UNCONFIGURED, "本回归不提供反思或评分。"),
        )

    async def aclose(self) -> None:
        pass


def test_shipped_courtyard_can_reach_a_conversation_using_only_offered_actions(
    tmp_path: Path,
) -> None:
    clock = Clock()
    models = MeetingModels()
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            clock=clock,
            tick_interval_seconds=0.005,
            providers=AIProviders(models, models, "fixture"),
        )
    ) as client:
        event = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "meet-in-shipped-scene"},
        ).json()
        snapshot = event
        for _ in range(40):
            clock.advance(0.5)
            client.post("/v1/session/heartbeat", headers=AUTH)
            sleep(0.015)
            snapshot = client.get(
                f"/v1/events/{event['event_id']}/snapshot?view=full", headers=AUTH
            ).json()
            if snapshot["dialogue_turns"]:
                break
        assert any(option.startswith("move:") for option in models.options_seen)
        assert any(option.startswith("talk:") for option in models.options_seen)
        assert snapshot["dialogue_turns"]
        assert any(
            (before["x"], before["y"]) != (after["x"], after["y"])
            for before, after in zip(event["npcs"], snapshot["npcs"], strict=True)
        )
