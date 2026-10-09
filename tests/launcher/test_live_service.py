"""Real loopback checks that TestClient cannot prove: WS, process locks and exit."""

import json
import os
import socket
import subprocess
import sys
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

import httpx
from websockets.sync.client import connect

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "local-integration-test-token"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


@dataclass
class RunningAuthority:
    process: subprocess.Popen[bytes]
    client: httpx.Client
    port: int

    def wait_ready(self) -> None:
        deadline = time.monotonic() + 10
        while True:
            assert self.process.poll() is None, "Backend exited before accepting requests"
            try:
                if self.client.get("/v1/catalog").status_code == 200:
                    return
            except httpx.HTTPError:
                pass
            assert time.monotonic() < deadline, "Backend startup timed out"
            time.sleep(0.05)


@contextmanager
def running_authority(database: Path, log_path: Path) -> Iterator[RunningAuthority]:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    environment = {key: value for key, value in os.environ.items() if not key.startswith("CHOICE_")}
    environment.update(
        {
            "CHOICE_PORT": str(port),
            "CHOICE_HOST": "127.0.0.1",
            "CHOICE_DB_PATH": str(database),
            "CHOICE_SESSION_TOKEN": TOKEN,
            "CHOICE_AI_MODE": "unconfigured",
            "PYTHONPATH": str(ROOT / "backend"),
            "PYTHONUTF8": "1",
        }
    )
    with (
        log_path.open("w", encoding="utf-8") as log,
        httpx.Client(
            base_url=f"http://127.0.0.1:{port}",
            headers=AUTH,
            timeout=1,
            trust_env=False,
        ) as client,
    ):
        process = subprocess.Popen(
            [sys.executable, "-m", "choice"],
            cwd=ROOT,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=NO_WINDOW,
        )
        try:
            yield RunningAuthority(process, client, port)
        finally:
            if process.poll() is None:
                try:
                    client.post("/v1/session/shutdown")
                    process.wait(timeout=5)
                except (httpx.HTTPError, subprocess.TimeoutExpired):
                    if os.name == "nt":
                        subprocess.run(
                            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
                            capture_output=True,
                            timeout=10,
                            check=False,
                            creationflags=NO_WINDOW,
                        )
                    else:
                        process.terminate()
                    process.wait(timeout=5)


def test_installed_server_streams_authority_and_exits_after_saved_close(tmp_path: Path) -> None:
    with running_authority(tmp_path / "session.sqlite3", tmp_path / "server.log") as server:
        server.wait_ready()
        event = server.client.post(
            "/v1/events",
            json={"template_id": "ordinary-afternoon", "request_id": "ws-event"},
        ).json()
        with connect(
            f"ws://127.0.0.1:{server.port}/v1/stream",
            additional_headers=AUTH,
            open_timeout=5,
            close_timeout=2,
            proxy=None,
        ) as stream:
            update = json.loads(stream.recv(timeout=3))
            assert update["event_id"] == event["event_id"]
            assert update["snapshot"]["event_id"] == event["event_id"]
            assert update["epoch"] == update["snapshot"]["epoch"]
            assert "memories" not in update["snapshot"]["npcs"][0]
        assert server.client.post("/v1/session/shutdown").json() == {"saved": True}
        assert server.process.wait(timeout=5) == 0


def test_second_launch_cannot_become_another_authority_for_the_same_save(tmp_path: Path) -> None:
    database = tmp_path / "shared.sqlite3"
    with running_authority(database, tmp_path / "first.log") as first:
        first.wait_ready()
        event = first.client.post(
            "/v1/events",
            json={"template_id": "ordinary-afternoon", "request_id": "original"},
        ).json()
        with running_authority(database, tmp_path / "second.log") as second:
            assert second.process.wait(timeout=4) != 0, "A second world authority must be rejected"
        snapshot = first.client.get(f"/v1/events/{event['event_id']}/snapshot").json()
        assert snapshot["event_id"] == event["event_id"]
        assert snapshot["npcs"] == event["npcs"]
        assert snapshot["m"] == event["m"]
        assert snapshot["paused"] is False
    with running_authority(database, tmp_path / "reopened.log") as reopened:
        reopened.wait_ready()
        restored = reopened.client.get(f"/v1/events/{event['event_id']}/snapshot").json()
        assert restored["event_id"] == event["event_id"]
        assert restored["paused"] is True
