"""Per-NPC action audit of a saved game database, opened read-only.

Use it after a real or fixture session has exited (a running server holds the save). It reads
the durable model usage and commit log; it needs no token, makes no model call, writes nothing.
"""

import argparse
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from choice.capacity_probe import summarize_npc_actions  # noqa: E402


def audit_database(path: Path) -> list[dict[str, Any]]:
    uri = f"{path.resolve().as_uri()}?mode=ro"
    connection = sqlite3.connect(uri, uri=True)
    try:
        calls = [
            {"event_id": event_id, "role": role, **json.loads(details)}
            for event_id, role, details in connection.execute(
                "SELECT event_id, role, details FROM model_usage ORDER BY rowid"
            )
        ]
        committed: dict[str, set[str]] = {}
        for event_id, details in connection.execute(
            "SELECT event_id, details FROM event_log WHERE kind='npc_action_committed'"
        ):
            npc_id = json.loads(details).get("npc_id")
            if npc_id:
                committed.setdefault(event_id, set()).add(npc_id)
        report = []
        for event_id, snapshot in connection.execute("SELECT event_id, snapshot FROM events"):
            state = json.loads(snapshot)
            npc_ids = [npc["id"] for npc in state["npcs"]]
            summary = summarize_npc_actions(
                npc_ids, [call for call in calls if call["event_id"] == event_id]
            )
            report.append(
                {
                    "event_id": event_id,
                    "template_id": state["template_id"],
                    "title": state["title"],
                    **summary,
                    "committed_action_npc_count": len(
                        committed.get(event_id, set()) & set(npc_ids)
                    ),
                }
            )
        return report
    finally:
        connection.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("database", type=Path, help="Saved SQLite game, e.g. data/choice.sqlite3")
    parser.add_argument("--json", action="store_true", help="Print machine-readable JSON")
    args = parser.parse_args(argv)
    if not args.database.is_file():
        parser.error(f"找不到存档：{args.database}")
    try:
        events = audit_database(args.database)
    except (sqlite3.Error, KeyError, ValueError) as error:
        parser.error(f"无法只读读取该存档：{type(error).__name__}")
    if args.json:
        print(json.dumps(events, ensure_ascii=False, indent=2))
        return 0
    for event in events:
        idle = event["npcs_without_adopted_action"]
        print(
            f"{event['title']}（{event['template_id']}）：{event['npc_count']} 人中"
            f"至少一次被采用的行动 {event['adopted_action_npc_count']} 人；"
            f"提交日志中有 npc_action_committed 的 {event['committed_action_npc_count']} 人；"
            f"被采用行动共 {event['adopted_actions']} 次，"
            f"无 npc_id 的 {event['actions_without_npc_id']} 次。"
        )
        print("  无被采用行动的 NPC：" + (", ".join(idle) if idle else "无"))
    return 0


if __name__ == "__main__":
    configure_output = getattr(sys.stdout, "reconfigure", None)
    if configure_output is not None:
        configure_output(encoding="utf-8")
    raise SystemExit(main())
