"""Read-only per-NPC audit of a saved game database; no server, token or model call."""

import json
import sqlite3
from pathlib import Path

import pytest
from choice.capacity_probe import FixturePolicy, ProbeOptions, run_probe

from tools.npc_action_audit import audit_database, main


@pytest.fixture(scope="module")
def saved_database(tmp_path_factory: pytest.TempPathFactory) -> Path:
    report = run_probe(
        ProbeOptions(
            duration_seconds=0.5, sample_interval_seconds=0.05, fixture=FixturePolicy(0.005)
        ),
        tmp_path_factory.mktemp("audit") / "audit.sqlite3",
    )
    assert report["status"] == "completed", report["reason"]
    return Path(report["database"])


def test_audit_lists_adopted_actors_per_event_and_never_writes(saved_database: Path) -> None:
    before = saved_database.read_bytes()
    events = audit_database(saved_database)
    assert [event["npc_count"] for event in events] == [20, 3, 6, 4]
    first = events[0]
    assert first["adopted_action_npc_count"] > 0
    assert first["adopted_action_npc_count"] + len(first["npcs_without_adopted_action"]) == 20
    assert first["actions_without_npc_id"] == 0
    assert first["committed_action_npc_count"] > 0
    assert saved_database.read_bytes() == before


def test_cli_prints_a_chinese_summary_and_json(
    saved_database: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert main([str(saved_database)]) == 0
    assert "至少一次被采用的行动" in capsys.readouterr().out
    assert main([str(saved_database), "--json"]) == 0
    assert json.loads(capsys.readouterr().out)[0]["npc_count"] == 20


def test_cli_refuses_missing_database_without_creating_one(tmp_path: Path) -> None:
    missing = tmp_path / "missing.sqlite3"
    with pytest.raises(SystemExit):
        main([str(missing)])
    assert not missing.exists()


def test_rows_written_before_npc_id_existed_count_as_unattributed(saved_database: Path) -> None:
    copy = saved_database.with_name("legacy.sqlite3")
    with sqlite3.connect(saved_database) as source, sqlite3.connect(copy) as target:
        source.backup(target)
        for call_id, details in target.execute(
            "SELECT call_id, details FROM model_usage"
        ).fetchall():
            parsed = json.loads(details)
            parsed.pop("npc_id", None)
            target.execute(
                "UPDATE model_usage SET details=? WHERE call_id=?", (json.dumps(parsed), call_id)
            )
        target.execute("UPDATE event_log SET details='{\"epoch\": 0}'")
    legacy = audit_database(copy)
    assert all(event["adopted_action_npc_count"] == 0 for event in legacy)
    assert legacy[0]["actions_without_npc_id"] > 0
    assert all(event["committed_action_npc_count"] == 0 for event in legacy)
