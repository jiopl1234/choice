"""Own the lifetime of the local backend and Godot client.

Use --check for prerequisites, or --smoke for a headless UI check on a disposable save.
The client receives a local session token, never the model provider configuration.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import secrets
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)


def find_godot(explicit: str | None) -> Path | None:
    configured = explicit or os.environ.get("CHOICE_GODOT")
    if configured:
        candidate = Path(configured).expanduser().resolve()
        return candidate if candidate.is_file() else None
    bundled = sorted((ROOT / ".tools" / "godot").glob("Godot*_console.exe"))
    if bundled:
        return bundled[-1]
    found = shutil.which("godot") or shutil.which("godot4")
    return Path(found) if found else None


def free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def client_environment(base_url: str, token: str) -> dict[str, str]:
    # An allowlist also keeps unrelated API credentials inherited from the shell
    # out of the game process. Godot only needs ordinary operating-system context.
    allowed = {
        "SYSTEMROOT",
        "WINDIR",
        "SYSTEMDRIVE",
        "COMSPEC",
        "PATH",
        "PATHEXT",
        "USERPROFILE",
        "USERNAME",
        "APPDATA",
        "LOCALAPPDATA",
        "TEMP",
        "TMP",
        "HOME",
        "DISPLAY",
        "WAYLAND_DISPLAY",
        "XDG_RUNTIME_DIR",
        "LANG",
        "LC_ALL",
    }
    result = {key: value for key, value in os.environ.items() if key.upper() in allowed}
    result.update(CHOICE_API_URL=base_url, CHOICE_SESSION_TOKEN=token)
    return result


def wait_ready(process: subprocess.Popen[Any], client: Any, timeout: float = 15) -> bool:
    import httpx

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if process.poll() is not None:
            return False
        try:
            response = client.get("/v1/catalog")
            if response.status_code == 200 and isinstance(response.json().get("events"), list):
                return process.poll() is None
        except (httpx.HTTPError, ValueError):
            pass
        time.sleep(0.1)
    return False


def terminate_owned_process(process: subprocess.Popen[Any]) -> None:
    if process.poll() is not None:
        return
    if os.name == "nt":
        # Windows venv executables can forward to a child Python process.
        # Scope termination to this live Popen process and its own descendants.
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            timeout=10,
            check=False,
            creationflags=NO_WINDOW,
        )
    else:
        process.terminate()
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        process.kill()
        process.wait(timeout=5)


@contextmanager
def temporary_save(enabled: bool) -> Iterator[str | None]:
    if not enabled:
        yield None
        return
    temporary = tempfile.TemporaryDirectory(prefix="choice-smoke-")
    try:
        yield temporary.name
    finally:
        # Process handles and virus scanners can release file locks shortly
        # after a Windows child exits. Retry this one owned directory, bounded.
        for attempt in range(20):
            try:
                temporary.cleanup()
                break
            except PermissionError:
                if attempt == 19:
                    raise
                time.sleep(0.1)


def stop_backend(process: subprocess.Popen[Any], client: Any) -> None:
    import httpx

    if process.poll() is not None:
        return
    try:
        client.post("/v1/session/shutdown")
    except httpx.HTTPError:
        pass
    # The CLI exits its server only after saving and completing its lifespan.
    try:
        process.wait(timeout=5)
    except subprocess.TimeoutExpired:
        terminate_owned_process(process)


def scene_check_catalog(directory: Path, variant: str) -> Path:
    """Author ordinary configurations through the same template input as players."""
    source = ROOT / "backend" / "choice" / "data" / "ordinary_day.json"
    catalog = json.loads(source.read_text(encoding="utf-8"))["events"]
    if variant == "crowd":
        crowd = next(scene for scene in catalog if len(scene["npcs"]) == 20)
        path = directory / "scene-check.json"
        path.write_text(
            json.dumps(
                {"events": [crowd, *[scene for scene in catalog if scene != crowd]]},
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        return path
    seed = catalog[0]
    sides = [1.0, 10000.0] if variant == "tiny" else [10000.0, 1.0]
    events = []
    for index, side in enumerate(sides):
        scene = json.loads(json.dumps(seed))
        scene["template_id"] = f"scene-check-{variant}-{index}"
        scene["title"] = "庭院 · 场景范围验证 " + str(index + 1)
        scene["region"] = "社区庭院全景" if side > 1 else "小型共享空间"
        scene["width"] = scene["height"] = side
        for actor in scene["npcs"] + scene["props"] + scene.get("supply_sources", []):
            actor["x"] = actor["x"] / seed["width"] * side
            actor["y"] = actor["y"] / seed["height"] * side
        scene["npcs"][0]["x"] = side
        events.append(scene)
    path = directory / "scene-check.json"
    path.write_text(json.dumps({"events": events}, ensure_ascii=False), encoding="utf-8")
    return path


def scenario_catalog(directory: Path, scenario: str = "success") -> Path:
    """A legal authored event; all later changes still go through the authority."""
    if scenario in {"crowd-success", "crowd-failure"}:
        return scene_check_catalog(directory, "crowd")
    if scenario in {"traffic", "weather", "life"}:
        from ui_life_content import garden_scene, weather_scene

        scene = traffic_scene()
        if scenario == "weather":
            scene = weather_scene(scene)
        elif scenario == "life":
            scene = garden_scene(scene)
        path = directory / f"ui-{scenario}.json"
        path.write_text(json.dumps({"events": [scene]}, ensure_ascii=False), encoding="utf-8")
        return path
    source = ROOT / "backend" / "choice" / "data" / "ordinary_day.json"
    scene = json.loads(source.read_text(encoding="utf-8"))["events"][0]
    if scenario in {"social", "social-cancel"}:
        from ui_social_content import social_scene

        path = directory / "ui-social.json"
        path.write_text(
            json.dumps({"events": [social_scene(scene)]}, ensure_ascii=False), encoding="utf-8"
        )
        return path
    scene["template_id"] = "ui-lifecycle-scenario"
    scene["title"] = "庭院里的普通下午 · 开发验证"
    if scenario in {"generated", "generation-retry"}:
        scene["generation"] = {
            "fields": [
                "title",
                "description",
                "npc.name",
                "npc.goals",
                "npc.traits",
                "npc.memories",
                "npc.relations",
            ],
            "guidance": "围绕共享小桌的普通下午生成有差异的中文生活细节。",
        }
    for npc, position in zip(
        scene["npcs"], [(390.0, 350.0), (460.0, 350.0), (490.0, 420.0)], strict=True
    ):
        npc["x"], npc["y"] = position
    scene["supply_sources"] = [
        {
            "id": "supply",
            "name": "庭院物资点",
            "x": 300.0,
            "y": 380.0,
            "inventory": {"tea": 8, "bench": 4},
        }
    ]
    path = directory / "ui-scenario.json"
    path.write_text(json.dumps({"events": [scene]}, ensure_ascii=False), encoding="utf-8")
    return path


def traffic_scene() -> dict[str, Any]:
    """Two independently chosen walks and a later delivery share one narrow path."""
    return {
        "template_id": "ui-traffic",
        "title": "窄通道两边的茶歇 · 开发验证",
        "description": "两位邻居各有自己的去处，物资配送也要等通道空出来。",
        "region": "社区小路",
        "width": 800.0,
        "height": 500.0,
        "initial_m": 50.0,
        "win_threshold": 80.0,
        "loss_threshold": 20.0,
        "npcs": [
            {
                "id": identity,
                "name": name,
                "role": "来休息的邻居",
                "x": x,
                "y": 250.0,
                "activity": "看看两边的休息处",
                "color": color,
                "observable": {"mood": "平静", "detail": "留意通道中的行人。"},
                "memories": [
                    {
                        "id": identity + "-memory",
                        "kind": "experience",
                        "text": "今天我来到社区小路，准备去另一边休息。",
                        "source": identity,
                        "simulation_time_ms": 0,
                    }
                ],
                "goals": ["按自己的安排去休息"],
            }
            for identity, name, x, color in [
                ("lin", "林", 280.0, "#B97452"),
                ("chen", "陈", 520.0, "#517DA6"),
            ]
        ],
        "props": [
            {"id": identity, "kind": "bench", "name": name, "x": x, "y": 250.0, "capacity": 2}
            for identity, name, x in [
                ("left-seat", "左边休息处", 280.0),
                ("right-seat", "右边休息处", 520.0),
            ]
        ],
        "supply_sources": [
            {
                "id": "supply",
                "name": "社区茶水站",
                "x": 280.0,
                "y": 250.0,
                "inventory": {"tea": 3},
                "dispatch_delay_ms": 500,
            }
        ],
        "capabilities": ["move", "use", "speak", "respond", "delivery"],
        "modules": [
            {"name": "movement", "dependencies": []},
            {"name": "facilities", "dependencies": ["movement"]},
            {"name": "conversation", "dependencies": ["movement"]},
            {"name": "delivery", "dependencies": ["movement", "facilities"]},
            {"name": "traffic", "dependencies": ["movement", "facilities"]},
        ],
        "traffic": {
            "waypoints": [
                {"id": "left", "x": 280.0, "y": 250.0},
                {"id": "right", "x": 520.0, "y": 250.0},
            ],
            "passages": [{"id": "shared-path", "a": "left", "b": "right", "capacity": 1}],
            "bindings": {
                "lin": "left",
                "chen": "right",
                "left-seat": "left",
                "right-seat": "right",
                "supply": "left",
            },
        },
    }


def launch(
    godot: Path,
    *,
    smoke: bool,
    port: int | None,
    capture: Path | None = None,
    scene_check: str | None = None,
    scenario: str | None = None,
) -> int:
    import httpx

    token = secrets.token_urlsafe(32)
    selected_port = port if port is not None else free_port()
    base_url = f"http://127.0.0.1:{selected_port}"
    with temporary_save(smoke) as temporary:
        environment = dict(os.environ)
        environment.update(
            CHOICE_HOST="127.0.0.1",
            CHOICE_PORT=str(selected_port),
            CHOICE_SESSION_TOKEN=token,
            PYTHONPATH=str(ROOT / "backend"),
            PYTHONUTF8="1",
        )
        if smoke:
            environment["CHOICE_DB_PATH"] = str(Path(str(temporary)) / "smoke.sqlite3")
            environment["CHOICE_AI_MODE"] = "unconfigured"
            if scene_check is not None:
                environment["CHOICE_TEMPLATE_PATH"] = str(
                    scene_check_catalog(Path(str(temporary)), scene_check)
                )
            if scenario is not None:
                environment["CHOICE_UI_SCENARIO"] = scenario
                environment["CHOICE_TEMPLATE_PATH"] = str(
                    scenario_catalog(Path(str(temporary)), scenario)
                )
            # A smoke test must never spend money even when the user's .env is live.
            for key in tuple(environment):
                if key.startswith(("CHOICE_JEV_", "CHOICE_LLM_")):
                    environment.pop(key)
        else:
            environment.setdefault("CHOICE_DB_PATH", str(ROOT / "data" / "choice.sqlite3"))
            environment.setdefault("CHOICE_AI_MODE", "unconfigured")
        logs = ROOT / "artifacts" / "runtime"
        logs.mkdir(parents=True, exist_ok=True)
        log_path = logs / "backend.log"
        game_log_path = logs / "godot.log"
        with (
            log_path.open("w", encoding="utf-8") as log,
            game_log_path.open("w", encoding="utf-8") as game_log,
            httpx.Client(
                base_url=base_url,
                headers={"Authorization": f"Bearer {token}"},
                timeout=2,
                trust_env=False,
            ) as client,
        ):
            backend_command = [sys.executable, "-m", "choice"]
            if scenario is not None:
                backend_command = [sys.executable, str(ROOT / "tools" / "ui_scenario.py")]
            backend = subprocess.Popen(
                backend_command,
                cwd=ROOT,
                env=environment,
                stdout=log,
                stderr=subprocess.STDOUT,
                creationflags=NO_WINDOW,
            )
            game: subprocess.Popen[Any] | None = None
            try:
                if not wait_ready(backend, client):
                    print(f"Backend did not start. See {log_path}", file=sys.stderr)
                    return 2
                command = [str(godot), "--path", str(ROOT / "game")]
                if smoke:
                    script = "lifecycle_smoke.gd" if scenario is not None else "ui_smoke.gd"
                    if scenario in {"generated", "generation-retry"}:
                        script = "preparation_smoke.gd"
                    elif scenario == "traffic":
                        script = "traffic_smoke.gd"
                    elif scenario == "weather":
                        script = "weather_smoke.gd"
                    elif scenario == "social":
                        script = "social_smoke.gd"
                    elif scenario == "social-cancel":
                        script = "social_cancel_smoke.gd"
                    elif scenario == "life":
                        script = "life_smoke.gd"
                    command += ["--script", "res://tests/" + script]
                    if capture is None:
                        command.append("--headless")
                game_environment = client_environment(base_url, token)
                if capture is not None:
                    game_environment["CHOICE_CAPTURE_PATH"] = str(capture.resolve())
                if scenario is not None:
                    game_environment["CHOICE_UI_SCENARIO"] = scenario
                if scene_check == "crowd" or scenario in {"crowd-success", "crowd-failure"}:
                    game_environment["CHOICE_EXPECTED_NPC_COUNT"] = "20"
                game = subprocess.Popen(
                    command,
                    cwd=ROOT,
                    env=game_environment,
                    stdout=game_log,
                    stderr=subprocess.STDOUT,
                    creationflags=NO_WINDOW if smoke else 0,
                )
                label = "Rendered UI check" if capture is not None else "Headless UI check"
                print(f"{label} running." if smoke else "Game started.", flush=True)
                deadline = time.monotonic() + 90 if smoke else float("inf")
                while game.poll() is None:
                    if backend.poll() is not None:
                        # Godot may still be displaying its saved confirmation.
                        # Give it a bounded chance to finish the requested close.
                        try:
                            game.wait(timeout=3)
                        except subprocess.TimeoutExpired:
                            print(f"Backend stopped. See {log_path}", file=sys.stderr)
                            return 2
                        break
                    if time.monotonic() > deadline:
                        print("Godot UI smoke test timed out.", file=sys.stderr)
                        return 2
                    time.sleep(0.1)
                game_log.flush()
                output = game_log_path.read_text(encoding="utf-8", errors="replace")
                if smoke:
                    print(output[-12000:], flush=True)
                    if "UI_SMOKE_PASS:" not in output:
                        print(f"UI check did not pass. See {game_log_path}", file=sys.stderr)
                        return 1
                elif game.returncode:
                    print(f"Godot exited with an error. See {game_log_path}", file=sys.stderr)
                return int(game.returncode or 0)
            except KeyboardInterrupt:
                return 130
            finally:
                if game is not None and game.poll() is None:
                    terminate_owned_process(game)
                stop_backend(backend, client)


def main() -> int:
    parser = argparse.ArgumentParser(description="Start the local Godot event world")
    parser.add_argument("--godot", help="Path to a Godot 4 executable")
    parser.add_argument("--check", action="store_true", help="Check prerequisites without starting")
    parser.add_argument("--smoke", action="store_true", help="Headless check with a temporary save")
    parser.add_argument(
        "--capture",
        type=Path,
        help="Run the UI smoke in a rendered window and save a viewport PNG",
    )
    parser.add_argument(
        "--scene-check",
        choices=("wide", "tiny", "crowd"),
        help="Validate extreme region sizes or the 20-person scene with a temporary save",
    )
    parser.add_argument(
        "--scenario",
        choices=(
            "success",
            "failure",
            "crowd-success",
            "crowd-failure",
            "generated",
            "generation-retry",
            "traffic",
            "weather",
            "social",
            "social-cancel",
            "life",
        ),
        help="Run a labeled offline model scenario through the real HTTP authority and UI",
    )
    parser.add_argument("--port", type=int, help="Local service port (default: an available port)")
    args = parser.parse_args()
    if importlib.util.find_spec("dotenv") is not None:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env", override=False)
    godot = find_godot(args.godot)
    if godot is None:
        print("Godot executable not found. Set CHOICE_GODOT or use --godot.", file=sys.stderr)
        return 2
    missing = [
        name
        for name in ("fastapi", "uvicorn", "httpx", "typesafe_sdk", "dotenv")
        if importlib.util.find_spec(name) is None
    ]
    if missing:
        print("Missing dependencies: " + ", ".join(missing), file=sys.stderr)
        print("Run scripts/setup.ps1 first.", file=sys.stderr)
        return 2
    if args.port is not None and not 1024 <= args.port <= 65535:
        parser.error("--port must be between 1024 and 65535")
    if args.scene_check and not (args.smoke or args.capture):
        parser.error("--scene-check requires --smoke or --capture")
    if args.scenario and (not (args.smoke or args.capture) or args.scene_check):
        parser.error("--scenario requires --smoke or --capture, without --scene-check")
    if args.check:
        version = f"{sys.version_info.major}.{sys.version_info.minor}"
        print(f"Ready: Python {version}, Godot {godot.name}")
        print("AI configuration values are not displayed. Use .env to configure providers.")
        return 0
    return launch(
        godot,
        smoke=args.smoke or args.capture is not None,
        port=args.port,
        capture=args.capture,
        scene_check=args.scene_check,
        scenario=args.scenario,
    )


if __name__ == "__main__":
    raise SystemExit(main())
