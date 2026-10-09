"""Test-only HTTP fault boundary around the real authority, never a world simulator."""

from __future__ import annotations

import asyncio
import json
import os
import sys
from pathlib import Path
from typing import Any

from starlette.types import ASGIApp, Message, Receive, Scope, Send

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))

from choice.__main__ import serve  # noqa: E402
from choice.ai import AIProviders  # noqa: E402
from choice.app import create_app  # noqa: E402
from ui_scenario import ScenarioModels  # noqa: E402


class NetworkFaults:
    """Delay/drop/replay genuine HTTP responses; leave committed game data untouched."""

    def __init__(self, app: ASGIApp, token: str) -> None:
        self.app = app
        self.token = token
        self.rule: dict[str, str] | None = None
        self.release = asyncio.Event()
        self.held = False
        self.captured: list[Message] = []
        self.hits = 0
        self.released = 0
        self.admin_receipts: list[str] = []

    async def control(self, scope: Scope, receive: Receive, send: Send) -> None:
        headers = dict(scope["headers"])
        if headers.get(b"authorization") != f"Bearer {self.token}".encode():
            await self.respond(send, {"error": "Unauthorized test control"}, 401)
            return
        body = bytearray()
        while True:
            message = await receive()
            body.extend(message.get("body", b""))
            if not message.get("more_body", False):
                break
        command = json.loads(body or b"{}")
        action = command.get("action", "status")
        if action == "arm":
            if self.held or self.rule is not None:
                await self.respond(send, {"error": "A fault is already pending"}, 409)
                return
            self.rule = command
            self.release.clear()
        elif action == "release":
            self.release.set()
        await self.respond(
            send,
            {
                "held": self.held,
                "hits": self.hits,
                "released": self.released,
                "admin_receipts": self.admin_receipts,
            },
        )

    @staticmethod
    async def respond(send: Send, payload: dict[str, Any], code: int = 200) -> None:
        body = json.dumps(payload).encode()
        await send(
            {
                "type": "http.response.start",
                "status": code,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": body})

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        path = scope["path"]
        if path == "/_test/network":
            await self.control(scope, receive, send)
            return
        request_body = bytearray()

        async def recorded_receive() -> Message:
            message = await receive()
            if path.endswith("/interventions") and scope["method"] == "POST":
                request_body.extend(message.get("body", b""))
                if not message.get("more_body", False) and request_body:
                    self.admin_receipts.append(json.loads(request_body)["request_id"])
            return message

        rule = self.rule
        matches = (
            rule is not None
            and scope["method"] == rule.get("method", "GET")
            and path.endswith(rule["suffix"])
            and (not rule.get("query") or scope["query_string"].decode() == rule["query"])
        )
        if not matches or rule is None:
            await self.app(scope, recorded_receive, send)
            return
        self.rule = None
        self.hits += 1
        mode = rule["mode"]
        messages: list[Message] = []

        async def capture(message: Message) -> None:
            messages.append(message)

        await self.app(scope, recorded_receive, capture)
        if mode == "capture":
            self.captured = messages
        elif mode == "replay":
            if not self.captured:
                raise RuntimeError("No earlier real response was captured")
            messages = self.captured
        elif mode == "drop":
            await self.respond(send, {"detail": "Injected lost acknowledgement"}, 503)
            return
        elif mode == "hold":
            self.held = True
            try:
                await asyncio.wait_for(self.release.wait(), timeout=7)
            finally:
                self.held = False
                self.released += 1
        else:
            raise RuntimeError("Unknown test network fault")
        for message in messages:
            await send(message)


def main() -> None:
    models = ScenarioModels("success")
    token = os.environ["CHOICE_SESSION_TOKEN"]
    app = create_app(
        db_path=os.environ["CHOICE_DB_PATH"],
        session_token=token,
        providers=AIProviders(models, models, "fixture"),
        tick_interval_seconds=0.1,
    )
    # Wrap only the HTTP boundary. The production lifespan/session/SQLite and
    # all public endpoints, including save/shutdown, are unchanged.
    app.add_middleware(NetworkFaults, token=token)
    asyncio.run(serve(app, "127.0.0.1", int(os.environ["CHOICE_PORT"])))


if __name__ == "__main__":
    main()
