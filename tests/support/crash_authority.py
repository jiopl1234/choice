"""Test-only process fault injection around the real SQLite transaction.

World setup and results still go through the production HTTP application. The
only storage interception kills this disposable process at a named boundary;
it never fabricates a saved state or changes production startup behavior.
"""

import argparse
import asyncio
import json
import os
import sqlite3
import time
from collections.abc import Callable, Mapping, Sequence
from pathlib import Path
from typing import Any
from unittest.mock import patch

from choice.__main__ import serve
from choice.ai import AIProviders, ModelResult, ScriptedLLMProvider
from choice.ai.providers import UnconfiguredLLMProvider
from choice.ai.types import State
from choice.app import create_app


class GatedModels:
    def __init__(self, gate: Path, outcome: str) -> None:
        self.gate = gate
        self.outcome = outcome

    async def choose(self, state: State, question: str, options: Sequence[str]) -> ModelResult[str]:
        return ModelResult("wait", "process-fault-fixture", "waiting-npc-v1")

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        if role == "goodwill_grounding":
            assert isinstance(state, Mapping)
            canonical = state["canonical_input"]
            return await ScriptedLLMProvider(
                [
                    {
                        "verdict": "grounded",
                        "reason": "仅用于事务中断验证的固定事实审校。",
                        "evidence_ids": [canonical["evidence"][0]["id"]],
                        "covered_npc_ids": list(canonical["scoring_npc_ids"]),
                        "evidence_paths": ["/evidence/0"],
                        "checks": [
                            {
                                "quote": state["draft"]["reason"],
                                "evidence_paths": ["/evidence/0"],
                                "basis": "固定事务替身：仅验证中断和恢复机制，不代表真实事实判断。",
                                "status": "supported",
                            }
                        ],
                    }
                ]
            ).complete(role, state, instructions, schema)
        if role != "goodwill_judge":
            return await UnconfiguredLLMProvider().complete(role, state, instructions, schema)
        assert isinstance(state, Mapping)
        self.gate.joinpath("ready").write_text("judge waiting", encoding="utf-8")
        await asyncio.to_thread(self.wait_for_release)
        return await ScriptedLLMProvider(
            [
                {
                    "value": 80.0 if self.outcome == "success" else 20.0,
                    "reason": "仅用于进程中断验证的独立裁判固定响应。",
                    "evidence_ids": [state["evidence"][0]["id"]],
                    "covered_npc_ids": list(state["scoring_npc_ids"]),
                }
            ]
        ).complete(role, state, instructions, schema)

    async def aclose(self) -> None:
        pass

    def wait_for_release(self) -> None:
        deadline = time.monotonic() + 15
        while not self.gate.joinpath("release").exists():
            if time.monotonic() >= deadline:
                raise TimeoutError("Process fixture was not released")
            time.sleep(0.01)


def fault_connection(point: str, outcome: str) -> Callable[..., sqlite3.Connection]:
    original = sqlite3.connect

    class CrashConnection(sqlite3.Connection):
        armed = False

        def execute(self, sql: str, parameters: Any = (), /) -> sqlite3.Cursor:
            target_write = False
            if sql.startswith("INSERT INTO events(event_id, snapshot)"):
                target_write = json.loads(parameters[1])["outcome"] == outcome
                if target_write:
                    self.armed = True
            if self.armed and sql == "COMMIT" and point == "before_commit":
                os._exit(91)
            cursor = super().execute(sql, parameters)
            if target_write and point == "after_event_write":
                os._exit(91)
            if self.armed and sql == "COMMIT" and point == "after_commit":
                os._exit(91)
            return cursor

    def connect(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        return original(*args, **kwargs, factory=CrashConnection)

    return connect


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--db", required=True, type=Path)
    parser.add_argument("--port", required=True, type=int)
    parser.add_argument("--gate", required=True, type=Path)
    parser.add_argument("--outcome", choices=["success", "failure"], required=True)
    parser.add_argument(
        "--point", choices=["after_event_write", "before_commit", "after_commit"], required=True
    )
    args = parser.parse_args()
    model = GatedModels(args.gate, args.outcome)
    app = create_app(
        db_path=args.db,
        session_token="process-fault-local-token",
        providers=AIProviders(model, model, "fixture"),
        tick_interval_seconds=0.01,
        heartbeat_timeout_seconds=300,
    )
    with patch("sqlite3.connect", fault_connection(args.point, args.outcome)):
        asyncio.run(serve(app, "127.0.0.1", args.port))


if __name__ == "__main__":
    main()
