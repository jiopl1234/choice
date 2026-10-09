"""Real Godot controls and HTTP response faults, using a disposable SQLite save."""

import os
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


def test_godot_recovers_without_replaying_world_actions_or_private_views(tmp_path: Path) -> None:
    godot = find_godot(None)
    assert godot is not None, (
        "The real-client acceptance requires Godot; install or set CHOICE_GODOT"
    )
    port = free_port()
    token = "disposable-network-recovery-token"
    environment = {key: value for key, value in os.environ.items() if not key.startswith("CHOICE_")}
    environment.update(
        CHOICE_DB_PATH=str(tmp_path / "network.sqlite3"),
        CHOICE_SESSION_TOKEN=token,
        CHOICE_PORT=str(port),
        CHOICE_AI_MODE="unconfigured",
        PYTHONPATH=str(ROOT / "backend"),
        PYTHONUTF8="1",
    )
    with (tmp_path / "server.log").open("w", encoding="utf-8") as log:
        server = subprocess.Popen(
            [sys.executable, str(ROOT / "tests" / "support" / "network_authority.py")],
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
                assert wait_ready(server, client), "The real fault-wrapped authority must start"
            result = subprocess.run(
                [
                    str(godot),
                    "--headless",
                    "--path",
                    str(ROOT / "game"),
                    "--script",
                    "res://tests/recovery_smoke.gd",
                ],
                cwd=ROOT,
                env=client_environment(f"http://127.0.0.1:{port}", token),
                capture_output=True,
                text=True,
                encoding="utf-8",
                timeout=80,
                creationflags=NO_WINDOW,
                check=False,
            )
            output = result.stdout + result.stderr
            assert result.returncode == 0, output
            assert "UI_RECOVERY_PASS" in output, output
            assert "SCRIPT ERROR" not in output and "ERROR:" not in output, output
            assert server.wait(timeout=5) == 0
        finally:
            terminate_owned_process(server)
