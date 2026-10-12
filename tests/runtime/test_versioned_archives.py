"""Version upgrades are exercised through saved public game sessions."""

import hashlib
import json
import os
import shutil
import sqlite3
import subprocess
import sys
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from threading import Lock
from time import monotonic, sleep
from typing import Any, Literal, cast

import httpx
import httpx2
import pytest
from choice.ai import AIConfig, AIProviders, JevDecisionProvider, LLMProvider, ProviderConfig
from choice.app import create_app
from fastapi.testclient import TestClient

TOKEN = "archive-version-local-fixture-credential"
AUTH = {"Authorization": f"Bearer {TOKEN}"}

FIXTURES = Path(__file__).parents[2] / "fixtures/archives"


class ManualClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.lock = Lock()

    def __call__(self) -> float:
        with self.lock:
            return self.now

    def advance(self, seconds: float) -> None:
        with self.lock:
            self.now += seconds


def wait_for_time(client: TestClient, event_id: str, expected: int) -> dict[str, Any]:
    return version_snapshot_until(
        client, event_id, lambda row: row["simulation_time_ms"] == expected
    )


def legacy_database(tmp_path: Path) -> Path:
    database = tmp_path / "world.sqlite3"
    shutil.copyfile(FIXTURES / "v1.sqlite3", database)
    return database


def deployed_session(backend: Path, database: Path, *, accept_policy: bool) -> dict[str, Any]:
    """Each process imports the actual installed copy and uses only public HTTP."""
    program = """
import json
import sys
from pathlib import Path

import choice
from choice.ai import AIConfig
from choice.app import create_app
from fastapi.testclient import TestClient

database, token, accept = sys.argv[1:]
headers = {"Authorization": "Bearer " + token}
with TestClient(create_app(
    db_path=Path(database), session_token=token, clock=lambda: 0.0,
    ai_config=AIConfig.from_env({"CHOICE_AI_MODE": "unconfigured"}),
)) as client:
    entered = client.post("/v1/events", headers=headers, json={
        "template_id": "ordinary-afternoon", "request_id": "deployed-original-event",
    })
    assert entered.status_code == 201, entered.text
    event_id = entered.json()["event_id"]
    assert client.post("/v1/session/pause", headers=headers, json={
        "request_id": "deployed-paused", "paused": True,
    }).status_code == 200
    snapshot_path = f"/v1/events/{event_id}/snapshot?view=full"
    before = client.get(snapshot_path, headers=headers).json()
    after = None
    replay = None
    if accept == "yes":
        policy = {"request_id": "accept-deployed-future", "decision": "use_current_models"}
        accepted = client.post(
            f"/v1/events/{event_id}/version-policy", headers=headers, json=policy)
        assert accepted.status_code == 200, accepted.text
        after = client.get(snapshot_path, headers=headers).json()
        replay = client.post(
            f"/v1/events/{event_id}/version-policy", headers=headers, json=policy).json()
    assert client.post("/v1/session/shutdown", headers=headers).status_code == 200
print(json.dumps({"installed_package": str(Path(choice.__file__).parent.resolve()),
    "before": before, "after": after, "replay": replay}, ensure_ascii=False))
"""
    result = subprocess.run(
        [sys.executable, "-c", program, str(database), TOKEN, "yes" if accept_policy else "no"],
        cwd=backend.parent,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=15,
        env={**os.environ, "PYTHONPATH": str(backend), "PYTHONUTF8": "1"},
    )
    assert result.returncode == 0, result.stderr
    response = cast(dict[str, Any], json.loads(result.stdout))
    assert Path(response["installed_package"]) == (backend / "choice").resolve()
    return response


@pytest.mark.parametrize(
    ("source_file", "original_instruction", "role"),
    [
        (
            "admin.py",
            "你是本事件的管理员，只提议已实现的有来源配送，不执行世界效果。",
            "administrator",
        ),
        ("social_admin.py", "社会能力只创造机会，不代表人物选择。", "administrator"),
        ("judge_wire.py", "goodwill-wire-v1", "goodwill_judge"),
        ("grounding_wire.py", "grounding-wire-v2", "goodwill_grounding"),
    ],
)
def test_changed_installed_role_prompt_requires_explicit_future_policy(
    tmp_path: Path, source_file: str, original_instruction: str, role: str
) -> None:
    backend = tmp_path / "installed-backend"
    shutil.copytree(
        Path(__file__).parents[2] / "backend/choice",
        backend / "choice",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    database = tmp_path / "deployed.sqlite3"
    original = deployed_session(backend, database, accept_policy=False)["before"]
    assert original["archive_versioning"]["continuation_status"] == "ready"
    source = backend / "choice" / source_file
    installed = source.read_text(encoding="utf-8")
    assert installed.count(original_instruction) == 1
    source.write_text(
        installed.replace(
            original_instruction, original_instruction + "请解释每项提议的实际来源。"
        ),
        encoding="utf-8",
    )

    reopened = deployed_session(backend, database, accept_policy=True)
    blocked = reopened["before"]
    assert blocked["archive_versioning"]["continuation_status"] == "decision_required"
    for field in (
        "event_id",
        "simulation_time_ms",
        "m",
        "npcs",
        "facts",
        "props",
        "dialogue",
        "outcome",
        "archive",
    ):
        assert blocked[field] == original[field], field
    assert blocked["history_provenance"]["policies"] == original["history_provenance"]["policies"]
    accepted = reopened["after"]
    assert accepted["archive_versioning"]["continuation_status"] == "ready"
    assert accepted["paused"] is True
    assert reopened["replay"]["archive_versioning"]["policy_revision"] == 2
    old, current = accepted["history_provenance"]["policies"]
    assert old == original["history_provenance"]["policies"][0]
    assert current["prompt_versions"][role] != old["prompt_versions"][role]
    assert current["implementation_digest"] != old["implementation_digest"]
    assert (
        accepted["history_provenance"]["historical_prompt_versions"]
        == original["history_provenance"]["historical_prompt_versions"]
    )
    for field in ("event_id", "m", "npcs", "facts", "outcome", "archive"):
        assert accepted[field] == original[field], field


def test_real_v1_save_migrates_without_changing_history_or_resampling(tmp_path: Path) -> None:
    database = legacy_database(tmp_path)
    original = json.loads((FIXTURES / "v1.json").read_text(encoding="utf-8"))[
        "snapshots_before_shutdown"
    ]
    with TestClient(create_app(db_path=database, session_token=TOKEN)) as client:
        assert database.with_name(database.name + ".pre-v2.sqlite3").is_file()
        for recorded in original:
            event_id = recorded["event_id"]
            response = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH)
            assert response.status_code == 200
            restored = response.json()
            for field in ("npcs", "facts", "props", "dialogue", "m", "outcome", "archive"):
                assert restored[field] == recorded[field], field
            version = restored["archive_versioning"]
            assert version["format_version"] == 2
            assert version["history_status"] == "legacy_unknown"
            assert version["continuation_status"] == (
                "archived" if recorded["outcome"] == "failure" else "decision_required"
            )
            history = restored["history_provenance"]
            assert history["original_format_version"] == 1
            assert history["runtime_version"] is None
            assert history["historical_prompt_versions"] == {}
            assert history["historical_evaluation_version"] is None
            limited = client.get(f"/v1/events/{event_id}/snapshot", headers=AUTH).json()
            assert limited["history_provenance"] is None
            assert limited["archive_versioning"] == version
            rebound = client.post(
                "/v1/events",
                headers=AUTH,
                json={"template_id": recorded["template_id"], "request_id": "review-" + event_id},
            ).json()
            assert rebound["event_id"] == event_id
        assert client.post("/v1/session/shutdown", headers=AUTH).status_code == 200


def test_old_challenge_waits_for_explicit_future_policy_and_keeps_original_grade(
    tmp_path: Path,
) -> None:
    database = legacy_database(tmp_path)
    clock = ManualClock()
    with TestClient(
        create_app(
            db_path=database,
            session_token=TOKEN,
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        rows = client.get("/v1/events", headers=AUTH).json()["events"]
        ongoing = next(row for row in rows if row["outcome"] == "challenge")
        event_id = ongoing["event_id"]
        initial = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        assert (
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"request_id": "resume-before-version", "paused": False},
            ).status_code
            == 200
        )
        clock.advance(20)
        sleep(0.03)
        blocked = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        assert blocked["simulation_time_ms"] == initial["simulation_time_ms"]
        assert "版本" in blocked["runtime"]["message"]
        accepted = client.post(
            f"/v1/events/{event_id}/version-policy",
            headers=AUTH,
            json={"request_id": "accept-future-v2", "decision": "use_current_models"},
        )
        assert accepted.status_code == 200
        assert accepted.json()["archive_versioning"]["continuation_status"] == "ready"
        assert (
            client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()["m"]
            == initial["m"]
        )
        replay = client.post(
            f"/v1/events/{event_id}/version-policy",
            headers=AUTH,
            json={"request_id": "accept-future-v2", "decision": "use_current_models"},
        )
        assert replay.json()["archive_versioning"]["policy_revision"] == 1
        clock.advance(2)
        restored = wait_for_time(client, event_id, initial["simulation_time_ms"] + 2000)
        assert restored["m"]["value"] == initial["m"]["value"]
        failed = next(row for row in rows if row["outcome"] == "failure")
        assert (
            client.post(
                f"/v1/events/{failed['event_id']}/version-policy",
                headers=AUTH,
                json={"request_id": "cannot-retry-failure", "decision": "use_current_models"},
            ).status_code
            == 409
        )


class VersionedModels:
    def __init__(self) -> None:
        self.judge_label = "reported-revision-1"

    async def choose(self, request: httpx2.Request) -> httpx2.Response:
        options = json.loads(request.content)["questions"]["decision"]["criteria"]
        return httpx2.Response(
            200,
            json={
                "model": "jev-fixed-1",
                "usage": {"input_tokens": 1, "output_tokens": 1},
                "answers": {
                    "decision": {
                        "type": "choice",
                        "choice": "wait",
                        "confidence": 1.0,
                        "probabilities": {option: float(option == "wait") for option in options},
                    }
                },
            },
        )

    async def complete(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        model = "administrator-fixed-1"
        if role == "goodwill_judge":
            model = self.judge_label
            payload = {
                "value": 50.0 if model == "reported-revision-1" else 95.0,
                "reason": "根据当前全体人物的真实材料作出评价。",
                "evidence_ids": [state["evidence"][0]["id"]],
                "covered_npc_ids": state["scoring_npc_ids"],
            }
        elif role == "goodwill_grounding":
            canonical = state["canonical_input"]
            model = "grounding-fixed-1"
            payload = {
                "verdict": "grounded",
                "reason": "作者的独立核对响应。",
                "evidence_ids": [canonical["evidence"][0]["id"]],
                "covered_npc_ids": canonical["scoring_npc_ids"],
                "evidence_paths": [],
                "checks": [
                    {
                        "quote": state["draft"]["reason"],
                        "evidence_paths": ["/evidence/0"],
                        "basis": "固定归档替身：仅验证版本与归档机制，不代表真实事实判断。",
                        "status": "supported",
                    }
                ],
            }
        elif role == "administrator":
            payload = {
                "status": "accepted",
                "reason": "从真实仓库给长椅配送茶。",
                "alternative": "",
                "steps": [
                    {
                        "kind": "delivery",
                        "source_id": state["world"]["stocks"][0]["source_id"],
                        "destination_id": next(
                            row["id"]
                            for row in state["world"]["locations"]
                            if row["id"].endswith(":bench")
                        ),
                        "item_kind": "tea",
                        "quantity": 1,
                    }
                ],
            }
        else:
            return httpx.Response(503)
        return httpx.Response(
            200,
            json={
                "model": model,
                "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(payload, ensure_ascii=False)},
                    }
                ],
            },
        )

    def providers(
        self,
        mode: Literal["fixture", "live"] = "fixture",
        *,
        llm_config: ProviderConfig | None = None,
    ) -> AIProviders:
        config = ProviderConfig(
            api_key="version-fixture-key",
            base_url="https://fixture.invalid/v1",
            model="floating-config-label",
            max_attempts=1,
            max_requests_per_window=1000,
            max_tokens_per_window=2_000_000,
            max_context_bytes=262144,
        )
        return AIProviders(
            JevDecisionProvider(config, transport=httpx2.MockTransport(self.choose)),
            LLMProvider(llm_config or config, transport=httpx.MockTransport(self.complete)),
            mode,
        )


def version_snapshot_until(
    client: TestClient, event_id: str, predicate: Callable[[dict[str, Any]], bool]
) -> dict[str, Any]:
    deadline = monotonic() + 3
    while monotonic() < deadline:
        value = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        if predicate(value):
            return cast(dict[str, Any], value)
        sleep(0.005)
    raise AssertionError(value)


def test_reported_model_drift_cannot_change_grade_until_explicitly_accepted(tmp_path: Path) -> None:
    models = VersionedModels()
    clock = ManualClock()
    database = tmp_path / "world.sqlite3"
    with TestClient(
        create_app(
            db_path=database,
            session_token=TOKEN,
            providers=models.providers(),
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        entered = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "new-v2"},
        )
        assert entered.status_code == 201
        event_id = entered.json()["event_id"]
        initial = version_snapshot_until(client, event_id, lambda row: not row["m"]["pending"])
        assert initial["m"]["value"] == 50
        models.judge_label = "reported-revision-2"
        assert (
            client.post(
                f"/v1/events/{event_id}/interventions",
                headers=AUTH,
                json={"request_id": "tea-causes-new-evidence", "text": "给长椅配送一杯茶"},
            ).status_code
            == 202
        )
        version_snapshot_until(
            client, event_id, lambda row: row["interventions"][0]["status"] == "executing"
        )
        clock.advance(6)
        blocked = version_snapshot_until(
            client,
            event_id,
            lambda row: row["archive_versioning"]["continuation_status"] == "decision_required",
        )
        assert blocked["m"]["value"] == 50
        assert blocked["outcome"] == "challenge"
        assert blocked["archive_versioning"]["model_policy"]["resolved_revision"] is None
        calls = client.get("/v1/usage", headers=AUTH).json()["calls"]
        changed = next(
            call
            for call in calls
            if call["role"] == "goodwill_judge" and call["model"] == "reported-revision-2"
        )
        assert changed["requests"] == 1 and changed["total_tokens"] == 7
        assert changed["adopted"] is False
        assert changed["version_status"] == "model_label_changed"
        assert changed["policy_revision"] == 1
        accepted = client.post(
            f"/v1/events/{event_id}/version-policy",
            headers=AUTH,
            json={"request_id": "accept-reported-revision-2", "decision": "use_current_models"},
        )
        assert accepted.status_code == 200
        assert accepted.json()["m"]["value"] == 50
        clock.advance(6)
        won = version_snapshot_until(client, event_id, lambda row: row["outcome"] == "success")
        assert won["m"]["value"] == 95
        assert len(won["history_provenance"]["policies"]) == 2
        assert (
            won["history_provenance"]["policies"][0]["policy"]["reported_labels"]["goodwill_judge"]
            == "reported-revision-1"
        )
        assert (
            won["history_provenance"]["policies"][1]["policy"]["reported_labels"]["goodwill_judge"]
            == "reported-revision-2"
        )
    with TestClient(
        create_app(db_path=database, session_token=TOKEN, providers=models.providers())
    ) as client:
        persisted = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        assert persisted["outcome"] == "success" and persisted["m"]["value"] == 95
        recorded = next(
            row
            for row in client.get("/v1/usage", headers=AUTH).json()["calls"]
            if row["call_id"] == changed["call_id"]
        )
        assert recorded["adopted"] is False and recorded["policy_revision"] == 1
        assert recorded["total_tokens"] == 7 and recorded["version_status"] == "model_label_changed"


def test_sqlite_migration_failure_rolls_back_and_original_public_history_still_opens(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = legacy_database(tmp_path)
    original_hash = hashlib.sha256(database.read_bytes()).hexdigest()
    connect = sqlite3.connect

    def fail_migration(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        connection = connect(*args, **kwargs)
        if str(args[0]) == str(database):
            connection.set_authorizer(
                lambda operation, table, *_: (
                    sqlite3.SQLITE_DENY
                    if operation == sqlite3.SQLITE_UPDATE and table == "events"
                    else sqlite3.SQLITE_OK
                )
            )
        return cast(sqlite3.Connection, connection)

    monkeypatch.setattr(sqlite3, "connect", fail_migration)
    with pytest.raises(ValueError, match="升级失败.*原记录未替换"):
        with TestClient(create_app(db_path=database, session_token=TOKEN)):
            pass
    assert hashlib.sha256(database.read_bytes()).hexdigest() == original_hash
    assert database.with_name(database.name + ".pre-v2.sqlite3").is_file()
    monkeypatch.undo()
    with TestClient(create_app(db_path=database, session_token=TOKEN)) as client:
        events = client.get("/v1/events", headers=AUTH).json()["events"]
        assert len(events) == 2
        failed = next(row for row in events if row["outcome"] == "failure")
        assert (
            client.get(f"/v1/events/{failed['event_id']}/snapshot?view=full", headers=AUTH).json()[
                "m"
            ]["value"]
            == 20
        )


def restore_command(database: Path) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "choice.versioning", "restore", str(database)],
        cwd=Path(__file__).parents[2],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=10,
        env={
            **os.environ,
            "PYTHONPATH": str(Path(__file__).parents[2] / "backend"),
            "PYTHONUTF8": "1",
        },
    )


@pytest.mark.parametrize("backup_version", [2, 99])
def test_restore_rejects_nonlegacy_backup_before_changing_healthy_current_save(
    tmp_path: Path, backup_version: int
) -> None:
    database = legacy_database(tmp_path)
    config = AIConfig.from_env({"CHOICE_AI_MODE": "unconfigured"})
    with TestClient(create_app(db_path=database, session_token=TOKEN, ai_config=config)) as client:
        events = client.get("/v1/events", headers=AUTH).json()["events"]
        original = {
            row["event_id"]: client.get(
                f"/v1/events/{row['event_id']}/snapshot?view=full", headers=AUTH
            ).json()
            for row in events
        }
        assert client.post("/v1/session/shutdown", headers=AUTH).status_code == 200
    backup = database.with_name(database.name + ".pre-v2.sqlite3")
    # Only the external file-format marker is corrupted, never world rows.
    with closing(sqlite3.connect(backup)) as connection:
        connection.execute(f"PRAGMA user_version={backup_version}")
    healthy_hash = hashlib.sha256(database.read_bytes()).hexdigest()
    backup_hash = hashlib.sha256(backup.read_bytes()).hexdigest()

    rejected = restore_command(database)
    assert rejected.returncode != 0, rejected.stdout
    assert f"v{backup_version}" in rejected.stderr and "备份" in rejected.stderr
    assert hashlib.sha256(database.read_bytes()).hexdigest() == healthy_hash
    assert hashlib.sha256(backup.read_bytes()).hexdigest() == backup_hash
    with TestClient(create_app(db_path=database, session_token=TOKEN, ai_config=config)) as client:
        assert len(client.get("/v1/events", headers=AUTH).json()["events"]) == 2
        for event_id, saved in original.items():
            reopened = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
            for field in ("npcs", "facts", "m", "outcome", "archive", "history_provenance"):
                assert reopened[field] == saved[field], field


@pytest.mark.parametrize("backup_version", [2, 99])
def test_upgrade_rejects_nonlegacy_existing_backup_and_keeps_old_history_usable(
    tmp_path: Path, backup_version: int
) -> None:
    database = legacy_database(tmp_path)
    backup = database.with_name(database.name + ".pre-v2.sqlite3")
    shutil.copyfile(database, backup)
    with closing(sqlite3.connect(backup)) as connection:
        original_version = connection.execute("PRAGMA user_version").fetchone()[0]
        connection.execute(f"PRAGMA user_version={backup_version}")
    original_hash = hashlib.sha256(database.read_bytes()).hexdigest()
    backup_hash = hashlib.sha256(backup.read_bytes()).hexdigest()
    config = AIConfig.from_env({"CHOICE_AI_MODE": "unconfigured"})
    with pytest.raises(ValueError, match=f"v{backup_version}.*v1"):
        with TestClient(create_app(db_path=database, session_token=TOKEN, ai_config=config)):
            pass
    assert hashlib.sha256(database.read_bytes()).hexdigest() == original_hash
    assert hashlib.sha256(backup.read_bytes()).hexdigest() == backup_hash
    # Once the external metadata fault is repaired, the original v1 still opens.
    with closing(sqlite3.connect(backup)) as connection:
        connection.execute(f"PRAGMA user_version={original_version}")
    saved_snapshots = json.loads((FIXTURES / "v1.json").read_text(encoding="utf-8"))[
        "snapshots_before_shutdown"
    ]
    with TestClient(create_app(db_path=database, session_token=TOKEN, ai_config=config)) as client:
        for saved in saved_snapshots:
            reopened = client.get(
                f"/v1/events/{saved['event_id']}/snapshot?view=full", headers=AUTH
            ).json()
            for field in ("event_id", "npcs", "facts", "m", "outcome", "archive"):
                assert reopened[field] == saved[field], field


def test_restore_original_upgrade_backup_is_allowed_only_before_any_new_world_progress(
    tmp_path: Path,
) -> None:
    database = legacy_database(tmp_path)
    with TestClient(create_app(db_path=database, session_token=TOKEN)) as client:
        active = restore_command(database)
        assert active.returncode != 0
        assert "权威会话" in active.stderr
        assert client.post("/v1/session/shutdown", headers=AUTH).status_code == 200
    restored = restore_command(database)
    assert restored.returncode == 0, restored.stderr
    assert json.loads(restored.stdout)["restored_format_version"] == 1
    clock = ManualClock()
    with TestClient(
        create_app(
            db_path=database,
            session_token=TOKEN,
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300,
        )
    ) as client:
        event_id = next(
            row["event_id"]
            for row in client.get("/v1/events", headers=AUTH).json()["events"]
            if row["outcome"] == "challenge"
        )
        before = client.get(f"/v1/events/{event_id}/snapshot", headers=AUTH).json()
        assert (
            client.post(
                f"/v1/events/{event_id}/version-policy",
                headers=AUTH,
                json={"request_id": "continue-after-restore", "decision": "use_current_models"},
            ).status_code
            == 200
        )
        assert (
            client.post(
                "/v1/session/pause",
                headers=AUTH,
                json={"request_id": "resume-after-restore", "paused": False},
            ).status_code
            == 200
        )
        clock.advance(2)
        wait_for_time(client, event_id, before["simulation_time_ms"] + 2000)
        assert client.post("/v1/session/shutdown", headers=AUTH).status_code == 200
    rejected = restore_command(database)
    assert rejected.returncode != 0
    assert "新的世界" in rejected.stderr
    with TestClient(create_app(db_path=database, session_token=TOKEN)) as client:
        assert (
            client.get(f"/v1/events/{event_id}/snapshot", headers=AUTH).json()["simulation_time_ms"]
            == before["simulation_time_ms"] + 2000
        )


def test_new_current_template_never_rewrites_saved_people_or_missing_dependencies(
    tmp_path: Path,
) -> None:
    database = legacy_database(tmp_path)
    original = json.loads((FIXTURES / "v1.json").read_text(encoding="utf-8"))[
        "snapshots_before_shutdown"
    ]
    catalog = json.loads(
        (Path(__file__).parents[2] / "backend/choice/data/ordinary_day.json").read_text(
            encoding="utf-8"
        )
    )
    for scene in catalog["events"]:
        scene["title"] = "升级后的另一个标题"
        scene["template_version"] = "99.0"
        for npc in scene["npcs"]:
            npc["name"] = "新版人物"
    template = tmp_path / "current-templates.json"
    template.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    with TestClient(
        create_app(db_path=database, template_path=template, session_token=TOKEN)
    ) as client:
        for saved in original:
            current = client.get(
                f"/v1/events/{saved['event_id']}/snapshot?view=full", headers=AUTH
            ).json()
            assert current["title"] == saved["title"]
            assert current["npcs"] == saved["npcs"]
            assert current["history_provenance"]["template_version"] in {"1.0", "1.1"}
    identities = {saved["template_id"] for saved in original}
    catalog["events"] = [
        scene for scene in catalog["events"] if scene["template_id"] not in identities
    ]
    template.write_text(json.dumps(catalog, ensure_ascii=False), encoding="utf-8")
    with TestClient(
        create_app(db_path=database, template_path=template, session_token=TOKEN)
    ) as client:
        for saved in original:
            event_id = saved["event_id"]
            current = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
            assert current["npcs"] == saved["npcs"] and current["outcome"] == saved["outcome"]
            assert "缺失" in current["archive_versioning"]["message"]
            assert any(
                item["status"] == "missing"
                for item in current["archive_versioning"]["dependencies"]
            )
            assert (
                client.post(
                    f"/v1/events/{event_id}/version-policy",
                    headers=AUTH,
                    json={"request_id": "missing-" + event_id, "decision": "use_current_models"},
                ).status_code
                == 409
            )
            rebound = client.post(
                "/v1/events",
                headers=AUTH,
                json={
                    "request_id": "read-missing-" + event_id,
                    "template_id": saved["template_id"],
                },
            )
            assert rebound.status_code == 201 and rebound.json()["event_id"] == event_id


@pytest.mark.parametrize(
    "setting,role",
    [
        ("SCORING", "goodwill_judge"),
        ("GROUNDING", "goodwill_grounding"),
    ],
)
def test_effort_change_preserves_history_and_requires_future_policy(
    tmp_path: Path,
    setting: str,
    role: str,
) -> None:
    database = tmp_path / "world.sqlite3"
    clock = ManualClock()
    models = VersionedModels()
    with TestClient(
        create_app(
            db_path=database,
            session_token=TOKEN,
            providers=models.providers(),
            clock=clock,
            tick_interval_seconds=0.005,
        )
    ) as client:
        entered = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "ordinary-afternoon",
                "request_id": "effort-history",
            },
        )
        assert entered.status_code == 201
        event_id = entered.json()["event_id"]
        before = version_snapshot_until(client, event_id, lambda row: not row["m"]["pending"])
        assert client.post("/v1/session/shutdown", headers=AUTH).status_code == 200

    env = {
        "CHOICE_LLM_API_KEY": "version-fixture-key",
        "CHOICE_LLM_BASE_URL": "https://fixture.invalid/v1",
        "CHOICE_LLM_MODEL": "floating-config-label",
        f"CHOICE_LLM_{setting}_REASONING_EFFORT": "low",
    }
    configured = AIConfig.from_env(env).llm
    with TestClient(
        create_app(
            db_path=database,
            session_token=TOKEN,
            providers=models.providers(llm_config=configured),
            clock=clock,
        )
    ) as client:
        path = f"/v1/events/{event_id}/snapshot?view=full"
        blocked = client.get(path, headers=AUTH).json()
        assert blocked["archive_versioning"]["continuation_status"] == "decision_required"
        old = blocked["history_provenance"]["policies"][0]
        assert old == before["history_provenance"]["policies"][0]
        assert old["policy"]["configured_reasoning_efforts"] == {
            "goodwill_judge": None,
            "goodwill_grounding": None,
        }
        assert (
            client.post(
                f"/v1/events/{event_id}/version-policy",
                headers=AUTH,
                json={
                    "request_id": "accept-future-effort",
                    "decision": "use_current_models",
                },
            ).status_code
            == 200
        )
        accepted = client.get(path, headers=AUTH).json()
        assert accepted["archive_versioning"]["continuation_status"] == "ready"
        assert accepted["paused"] is True
        policies = accepted["history_provenance"]["policies"]
        assert len(policies) == 2 and policies[0] == old
        expected = {"goodwill_judge": None, "goodwill_grounding": None}
        expected[role] = "low"
        assert policies[1]["policy"]["configured_reasoning_efforts"] == expected
        for field in ("implementation_digest", "prompt_versions", "evaluation_version"):
            assert policies[1][field] == old[field]
        for field in ("event_id", "m", "npcs", "facts", "outcome", "archive"):
            assert accepted[field] == before[field]
        assert "version-fixture-key" not in json.dumps(accepted)
        assert "https://fixture.invalid/v1" not in json.dumps(accepted)


def test_unverified_live_alias_requires_new_explicit_decision_on_reopen(tmp_path: Path) -> None:
    database = tmp_path / "world.sqlite3"
    models = VersionedModels()
    with TestClient(
        create_app(
            db_path=database,
            session_token=TOKEN,
            providers=models.providers("live"),
            tick_interval_seconds=0.005,
        )
    ) as client:
        entered = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "live-fixture-save"},
        ).json()
        event_id = entered["event_id"]
        before = version_snapshot_until(client, event_id, lambda row: not row["m"]["pending"])
        assert before["archive_versioning"]["model_policy"]["verification"] == "unverified_alias"
        assert (
            client.post(
                f"/v1/events/{event_id}/version-policy",
                headers=AUTH,
                json={"request_id": "old-live-consent", "decision": "use_current_models"},
            ).status_code
            == 200
        )
        client.post("/v1/session/shutdown", headers=AUTH)
    with TestClient(
        create_app(
            db_path=database, session_token=TOKEN, providers=VersionedModels().providers("live")
        )
    ) as client:
        blocked = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        assert blocked["archive_versioning"]["continuation_status"] == "decision_required"
        assert blocked["m"]["value"] == before["m"]["value"]
        old_receipt = client.post(
            f"/v1/events/{event_id}/version-policy",
            headers=AUTH,
            json={"request_id": "old-live-consent", "decision": "use_current_models"},
        ).json()
        assert old_receipt["archive_versioning"]["continuation_status"] == "decision_required"
        assert old_receipt["archive_versioning"]["policy_revision"] == 2
        accepted = client.post(
            f"/v1/events/{event_id}/version-policy",
            headers=AUTH,
            json={"request_id": "new-live-consent", "decision": "use_current_models"},
        ).json()
        assert accepted["archive_versioning"]["continuation_status"] == "ready"
        assert accepted["paused"] is True


def test_future_format_refuses_before_any_mutation_and_leaves_original_usable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    database = legacy_database(tmp_path)
    before = hashlib.sha256(database.read_bytes()).hexdigest()
    connect = sqlite3.connect

    class FutureMetadata(sqlite3.Connection):
        def execute(self, sql: str, parameters: Any = ()) -> sqlite3.Cursor:
            if sql == "PRAGMA user_version":
                return super().execute("SELECT 99")
            return super().execute(sql, parameters)

    def future_connection(*args: Any, **kwargs: Any) -> sqlite3.Connection:
        return cast(sqlite3.Connection, connect(*args, **kwargs, factory=FutureMetadata))

    monkeypatch.setattr(sqlite3, "connect", future_connection)
    with pytest.raises(ValueError, match="v99.*尚不受支持.*原文件保留"):
        with TestClient(create_app(db_path=database, session_token=TOKEN)):
            pass
    assert hashlib.sha256(database.read_bytes()).hexdigest() == before
    assert not database.with_name(database.name + ".pre-v2.sqlite3").exists()
    monkeypatch.undo()
    with TestClient(create_app(db_path=database, session_token=TOKEN)) as client:
        assert len(client.get("/v1/events", headers=AUTH).json()["events"]) == 2
