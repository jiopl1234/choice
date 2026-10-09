"""Actual Godot controls on a copy of the old application's durable archive."""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import httpx

from tools.run_game import (
    client_environment,
    find_godot,
    free_port,
    terminate_owned_process,
    wait_ready,
)

ROOT = Path(__file__).resolve().parents[2]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def test_godot_can_explicitly_continue_a_legacy_event_but_never_revive_its_archive(
    tmp_path: Path,
) -> None:
    godot = find_godot(None)
    assert godot is not None, "Install Godot or set CHOICE_GODOT for real-client acceptance"
    manifest = json.loads((ROOT / "fixtures/archives/v1.json").read_text(encoding="utf-8"))
    saved = manifest["snapshots_before_shutdown"]
    active = next(event for event in saved if event["outcome"] == "challenge")
    archived = next(event for event in saved if event["outcome"] == "failure")
    database = tmp_path / "old-world.sqlite3"
    shutil.copy2(ROOT / "fixtures/archives/v1.sqlite3", database)
    port, token = free_port(), "legacy-version-client-token"
    environment = {key: value for key, value in os.environ.items() if not key.startswith("CHOICE_")}
    environment.update(
        CHOICE_DB_PATH=str(database),
        CHOICE_SESSION_TOKEN=token,
        CHOICE_PORT=str(port),
        CHOICE_HOST="127.0.0.1",
        CHOICE_AI_MODE="unconfigured",
        PYTHONPATH=str(ROOT / "backend"),
        PYTHONUTF8="1",
    )
    client_env = client_environment(f"http://127.0.0.1:{port}", token)
    client_env.update(
        CHOICE_LEGACY_ACTIVE=active["event_id"], CHOICE_LEGACY_ARCHIVED=archived["event_id"]
    )
    command = [str(godot), "--path", str(ROOT / "game"), "--script", "res://tests/version_smoke.gd"]
    capture = os.environ.get("CHOICE_VERSION_CAPTURE")
    if capture:
        client_env["CHOICE_CAPTURE_PATH"] = str(Path(capture).resolve())
    else:
        command.append("--headless")
    with (tmp_path / "server.log").open("w", encoding="utf-8") as log:
        server = subprocess.Popen(
            [sys.executable, "-m", "choice"],
            cwd=ROOT,
            env=environment,
            stdout=log,
            stderr=subprocess.STDOUT,
            creationflags=NO_WINDOW,
        )
        try:
            with httpx.Client(
                base_url=f"http://127.0.0.1:{port}",
                headers={"Authorization": f"Bearer {token}"},
                timeout=1,
                trust_env=False,
            ) as client:
                assert wait_ready(server, client), (
                    "The real authority must load the copied old save"
                )
            result = subprocess.run(
                command,
                cwd=ROOT,
                env=client_env,
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=80,
                creationflags=NO_WINDOW,
                check=False,
            )
            output = result.stdout + result.stderr
            assert result.returncode == 0, output
            assert "UI_VERSION_PASS" in output, output
            assert "SCRIPT ERROR" not in output and "ERROR:" not in output, output
            assert server.wait(timeout=5) == 0
        finally:
            terminate_owned_process(server)
