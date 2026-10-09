"""Kill a real authority mid-commit; inspect recovery only through public HTTP."""

import os
import socket
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import httpx
import pytest
from choice.app import create_app
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
TOKEN = "process-fault-local-token"
AUTH = {"Authorization": "Bearer " + TOKEN}


def semantic_history(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": snapshot["event_id"],
        "people": [
            {key: npc[key] for key in ["id", "name", "memories", "goals", "relations", "suspicion"]}
            for npc in snapshot["npcs"]
        ],
        "dialogue": snapshot["dialogue"],
        "facts": snapshot["facts"],
        "deliveries": snapshot["deliveries"],
        "interventions": snapshot["interventions"],
    }


@pytest.mark.parametrize("outcome", ["success", "failure"])
@pytest.mark.parametrize("point", ["after_event_write", "before_commit", "after_commit"])
def test_killed_settlement_restores_whole_history_and_outcome(
    tmp_path: Path, outcome: str, point: str
) -> None:
    database = tmp_path / "world.sqlite3"
    environment = {key: value for key, value in os.environ.items() if not key.startswith("CHOICE_")}
    environment.update(
        PYTHONPATH=str(ROOT / "backend"), PYTHONUTF8="1", CHOICE_AI_MODE="unconfigured"
    )
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    with (
        (tmp_path / "crash.log").open("w", encoding="utf-8") as log,
        httpx.Client(
            base_url=f"http://127.0.0.1:{port}", headers=AUTH, timeout=1, trust_env=False
        ) as client,
    ):
        process = subprocess.Popen(
            [
                sys.executable,
                "-X",
                "utf8",
                str(ROOT / "tests/support/crash_authority.py"),
                "--db",
                str(database),
                "--port",
                str(port),
                "--gate",
                str(tmp_path),
                "--outcome",
                outcome,
                "--point",
                point,
            ],
            cwd=ROOT,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            deadline = time.monotonic() + 10
            while True:
                assert process.poll() is None, (tmp_path / "crash.log").read_text(encoding="utf-8")
                try:
                    if client.get("/v1/catalog").status_code == 200:
                        break
                except httpx.HTTPError:
                    pass
                assert time.monotonic() < deadline, "Disposable process failed to start"
                time.sleep(0.02)
            event = client.post(
                "/v1/events",
                json={"template_id": "ordinary-afternoon", "request_id": "enter-before-fault"},
            )
            assert event.status_code == 201, event.text
            identity = event.json()["event_id"]
            while not (tmp_path / "ready").exists():
                assert time.monotonic() < deadline, (
                    "The actual judge did not receive a sealed batch"
                )
                time.sleep(0.01)
            before = client.get(f"/v1/events/{identity}/snapshot?view=full").json()
            assert before["outcome"] == "challenge" and before["m"]["value"] == 50
            (tmp_path / "release").write_text("release external response", encoding="utf-8")
            assert process.wait(timeout=10) == 91, (
                "The selected real transaction boundary was not reached"
            )
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=5)
    # Startup with no providers cannot resample or repair historical model output.
    with TestClient(create_app(db_path=database, session_token=TOKEN)) as reopened:
        recovered = reopened.get(f"/v1/events/{identity}/snapshot?view=full", headers=AUTH).json()
        assert semantic_history(recovered) == semantic_history(before)
        assert recovered["paused"] is True
        if point == "after_commit":
            assert recovered["outcome"] == outcome
            assert recovered["m"]["value"] == (80 if outcome == "success" else 20)
            if outcome == "failure":
                assert recovered["archive"]["cause"] == "ordinary_failure"
                assert recovered["simulation_mode"] == "stopped"
            else:
                assert recovered["archive"] is None
        else:
            assert recovered["outcome"] == "challenge"
            assert recovered["m"]["value"] == before["m"]["value"]
            assert recovered["archive"] is None
        reentry = reopened.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "reenter-after-fault"},
        )
        assert reentry.status_code == 201, reentry.text
        assert reentry.json()["event_id"] == identity
        again = reopened.get(f"/v1/events/{identity}/snapshot?view=full", headers=AUTH).json()
        assert semantic_history(again) == semantic_history(before)
        assert again["outcome"] == recovered["outcome"]
