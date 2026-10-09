"""Launcher's public command-line behavior; no process helpers are mocked."""

import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_check_reports_missing_engine_without_disclosing_credentials(tmp_path: Path) -> None:
    environment = os.environ | {"CHOICE_JEV_API_KEY": "private-test-value"}
    result = subprocess.run(
        [
            sys.executable,
            str(ROOT / "tools" / "run_game.py"),
            "--check",
            "--godot",
            str(tmp_path / "missing-engine.exe"),
        ],
        cwd=ROOT,
        env=environment,
        capture_output=True,
        text=True,
        timeout=15,
        check=False,
    )
    assert result.returncode == 2
    assert "Godot executable not found" in result.stdout + result.stderr
    assert "private-test-value" not in result.stdout + result.stderr
