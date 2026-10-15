"""One supported save upgrade: raw v1 event snapshots to v2 provenance.

Historical values are never run through a current template or model. A SQLite
backup precedes the transaction while WorldStore owns the exclusive DB lease.
"""

import hashlib
import json
import sqlite3
from contextlib import closing
from pathlib import Path
from typing import Any, Literal

from choice.ai import AIProviders, JevDecisionProvider, LLMProvider
from choice.archive_types import (
    ArchiveDependency,
    ArchiveProvenance,
    ArchiveVersioning,
    ModelPolicy,
    PolicyRevision,
)
from choice.content_configuration import MODULE_DEPENDENCIES
from choice.grounding_wire import wire_prompt as grounding_wire_prompt
from choice.judge_wire import wire_prompt
from choice.models import EventState, PreparationRecord, SessionState

FORMAT_VERSION = 2
RUNTIME_VERSION = "choice-runtime-v3"


def current_policy(
    providers: AIProviders, event: EventState, *, request_id: str | None = None
) -> PolicyRevision:
    from choice.grounding import GROUNDING_INSTRUCTIONS
    from choice.judging import DETECTION_INSTRUCTIONS, GOODWILL_INSTRUCTIONS
    from choice.npc_language import REFLECTION_INSTRUCTIONS, SPEECH_INSTRUCTIONS

    prompts = {
        "npc_decision": (Path(__file__).parent / "cognition.py").read_text(encoding="utf-8"),
        "administrator": (Path(__file__).parent / "admin.py").read_text(encoding="utf-8")
        + (Path(__file__).parent / "social_admin.py").read_text(encoding="utf-8"),
        "goodwill_judge": wire_prompt(GOODWILL_INSTRUCTIONS),
        "goodwill_grounding": grounding_wire_prompt(GROUNDING_INSTRUCTIONS),
        "detection_verifier": DETECTION_INSTRUCTIONS,
        "npc_dialogue": SPEECH_INSTRUCTIONS,
        "npc_reflection": REFLECTION_INSTRUCTIONS,
    }
    evaluation_version = "goodwill-evidence-v3"
    if providers.goodwill_profile == "source_bound":
        from choice.score_explanation import EXPLANATION_VERSION, SCORE_INSTRUCTIONS, SCORE_ROLE

        del prompts["goodwill_judge"]
        del prompts["goodwill_grounding"]
        prompts[SCORE_ROLE] = SCORE_INSTRUCTIONS
        evaluation_version = EXPLANATION_VERSION
    elif providers.goodwill_profile == "source_reviewed":
        from choice.polarity_review import POLARITY_INSTRUCTIONS, POLARITY_ROLE
        from choice.reviewed_score import REVIEWED_VERSION
        from choice.source_balance import BALANCE_INSTRUCTIONS, BALANCE_ROLE

        del prompts["goodwill_judge"]
        del prompts["goodwill_grounding"]
        prompts[BALANCE_ROLE] = BALANCE_INSTRUCTIONS
        prompts[POLARITY_ROLE] = POLARITY_INSTRUCTIONS
        evaluation_version = REVIEWED_VERSION
    package = Path(__file__).parent
    implementation = hashlib.sha256()
    # Cover every installed runtime, prompt and adapter; a manual allowlist can
    # silently omit a changed source. Relative names keep deployment paths out.
    for source in sorted(
        package.rglob("*.py"), key=lambda path: path.relative_to(package).as_posix()
    ):
        implementation.update(source.relative_to(package).as_posix().encode() + b"\0")
        implementation.update(source.read_text(encoding="utf-8").encode() + b"\0")
    mode = providers.mode
    efforts = (
        {
            "goodwill_judge": providers.llm.config.scoring_reasoning_effort,
            "goodwill_grounding": providers.llm.config.grounding_reasoning_effort,
        }
        if isinstance(providers.llm, LLMProvider)
        else {}
    )
    return PolicyRevision(
        revision=len(event.provenance.policies) + 1 if event.provenance else 1,
        policy=ModelPolicy(
            decision="use_current_models" if request_id else "created_with_current",
            configured_labels={
                "jev": providers.decision.config.model
                if isinstance(providers.decision, JevDecisionProvider)
                else None,
                "llm": providers.llm.config.model
                if isinstance(providers.llm, LLMProvider)
                else None,
            },
            configured_reasoning_efforts={
                role: efforts[role.split(":", 1)[0]]
                for role in prompts
                if role.split(":", 1)[0] in efforts
            },
            verification="unverified_alias" if mode == "live" else mode,
        ),
        implementation_digest=implementation.hexdigest(),
        prompt_versions={
            role: role + "-" + hashlib.sha256(prompt.encode()).hexdigest()[:16]
            for role, prompt in prompts.items()
        },
        evaluation_version=evaluation_version,
        request_id=request_id,
        simulation_time_ms=event.simulation_time_ms,
        event_epoch=event.epoch + int(request_id is not None),
    )


def new_provenance(event: EventState, providers: AIProviders) -> ArchiveProvenance:
    from choice.judging import score_role

    record = legacy_provenance(event, [])
    policy = current_policy(providers, event)
    prepared_calls = {
        call.get("role", role): call
        for role, key in (
            ("event_generator", "generator_call"),
            (score_role(providers.goodwill_profile), "judge_call"),
            ("goodwill_grounding", "grounding_call"),
        )
        if isinstance(call := event.preparation_metadata.get(key), dict)
    }
    reported = {role: call["model"] for role, call in prepared_calls.items() if call.get("model")}
    policy = policy.model_copy(
        update={"policy": policy.policy.model_copy(update={"reported_labels": reported})}
    )
    return record.model_copy(
        update={
            "original_format_version": 2,
            "history_status": "recorded",
            "runtime_version": RUNTIME_VERSION,
            "historical_prompt_versions": {
                **policy.prompt_versions,
                **{
                    "initial:" + role: call["prompt_version"]
                    for role, call in prepared_calls.items()
                    if call.get("prompt_version")
                },
            },
            "historical_model_labels": [
                {
                    "role": role,
                    "provider": call.get("provider"),
                    "reported_label": call.get("model"),
                    "verification": "unverified_alias",
                }
                for role, call in prepared_calls.items()
            ],
            "historical_evaluation_version": policy.evaluation_version,
            "policies": [policy],
            "continuation_required": False,
            "blocked_reason": None,
        }
    )


def recovered_event(event: EventState, providers: AIProviders) -> EventState:
    record = event.provenance
    if record is None or event.outcome == "failure" or record.continuation_required:
        return event
    latest = record.policies[-1] if record.policies else None
    now = current_policy(providers, event)
    if latest is None or (
        latest.implementation_digest != now.implementation_digest
        or latest.prompt_versions != now.prompt_versions
        or latest.evaluation_version != now.evaluation_version
        or latest.policy.configured_labels != now.policy.configured_labels
        or latest.policy.configured_reasoning_efforts != now.policy.configured_reasoning_efforts
        or latest.policy.verification != now.policy.verification
        or latest.policy.verification == "unverified_alias"
    ):
        return event.model_copy(
            update={
                "provenance": record.model_copy(
                    update={
                        "continuation_required": True,
                        "blocked_reason": (
                            "模型或评价版本发生变化，或供应商别名不可核实；"
                            "请明确选择今后的版本口径。"
                        ),
                    }
                )
            }
        )
    return event


def digest(value: object) -> str:
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def content_digest(event: EventState) -> str:
    return digest(
        {
            "title": event.title,
            "description": event.description,
            "region": event.region,
            "width": event.width,
            "height": event.height,
            "content_config": event.content_config,
            "preparation_metadata": event.preparation_metadata,
        }
    )


def legacy_provenance(event: EventState, usage: list[dict[str, Any]]) -> ArchiveProvenance:
    modules = event.content_config.get("modules", [])
    resources = [
        ArchiveDependency(name=str(item["name"]), version=item.get("version"))
        for item in modules
        if isinstance(item, dict) and "name" in item
    ]
    return ArchiveProvenance(
        original_format_version=1,
        history_status="legacy_unknown",
        original_content_digest=content_digest(event),
        template_version=event.content_config.get("template_version"),
        resource_versions=resources,
        historical_prompt_versions={
            "initial:" + key: value["prompt_version"]
            for key, value in event.preparation_metadata.items()
            if isinstance(value, dict) and value.get("prompt_version")
        },
        historical_evaluation_version=event.preparation_metadata.get("initial_evaluation", {}).get(
            "evidence_version"
        ),
        historical_model_labels=[
            {
                "role": call.get("role"),
                "provider": call.get("provider"),
                "reported_label": call.get("model"),
                "verification": "unverified_alias",
            }
            for call in usage
            if call.get("event_id") == event.event_id
        ],
        continuation_required=event.outcome != "failure",
        blocked_reason="旧存档没有记录完整模型与评价版本；请明确选择今后的模型口径。",
    )


def migration_rows(connection: sqlite3.Connection) -> list[tuple[str, EventState]]:
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    if version not in {0, 1}:
        raise ValueError(
            f"升级来源或备份格式 v{version} 不是已支持的 v1 标记（0 或 1）；"
            "原记录和备份均保留，请使用对应版本读取。"
        )
    tables = {
        row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    required = {"events", "requests", "session_state", "candidate_events", "preparations"}
    if not required <= tables:
        raise ValueError("旧存档缺少已支持的 v1 表；无法安全升级，原记录保留。")
    if connection.execute("PRAGMA quick_check").fetchall() != [("ok",)]:
        raise ValueError("旧存档完整性检查未通过；原文件与备份保留。")
    usage = [
        {**json.loads(details), "event_id": identity, "role": role}
        for identity, role, details in connection.execute(
            "SELECT event_id,role,details FROM model_usage"
        )
    ]
    rows = []
    for event_id, snapshot in connection.execute(
        "SELECT event_id,snapshot FROM events ORDER BY rowid"
    ):
        data = json.loads(snapshot)
        if data.get("schema_version") != 1:
            raise ValueError("存档包含不支持的事件格式；原记录保留，请使用相应版本读取。")
        data["schema_version"] = 2
        event = EventState.model_validate(data)
        if event.event_id != event_id:
            raise ValueError("旧存档事件身份不一致，原记录保留。")
        event = event.model_copy(update={"provenance": legacy_provenance(event, usage)})
        rows.append((event_id, event))
    expected = {(event.template_id, event_id) for event_id, event in rows}
    actual = set(connection.execute("SELECT template_id,event_id FROM candidate_events"))
    if len({event.template_id for _, event in rows}) != len(rows) or expected != actual:
        raise ValueError("旧存档候选绑定不完整或重复；不能重开同一挑战，原记录保留。")
    for (snapshot,) in connection.execute("SELECT snapshot FROM session_state"):
        SessionState.model_validate_json(snapshot)
    events_by_id = dict(rows)
    for (snapshot,) in connection.execute("SELECT snapshot FROM preparations"):
        record = PreparationRecord.model_validate_json(snapshot)
        if record.status == "ready" and (
            record.bound_event_id not in events_by_id
            or events_by_id[record.bound_event_id].template_id != record.template_id
        ):
            raise ValueError("旧存档准备结果没有对应原事件；原文件与备份保留。")
    if connection.execute("PRAGMA foreign_key_check").fetchall():
        raise ValueError("旧存档引用不完整；原记录保留，请从原版本备份恢复。")
    return rows


def semantic_digest(connection: sqlite3.Connection) -> str:
    events = []
    for identity, snapshot in connection.execute(
        "SELECT event_id,snapshot FROM events ORDER BY event_id"
    ):
        value = json.loads(snapshot)
        for technical in ("schema_version", "provenance", "epoch", "revision", "simulation_mode"):
            value.pop(technical, None)
        events.append((identity, value))
    return digest(
        {
            "events": events,
            "candidates": connection.execute(
                "SELECT template_id,event_id FROM candidate_events ORDER BY template_id"
            ).fetchall(),
            "preparations": connection.execute(
                "SELECT request_id,snapshot FROM preparations ORDER BY request_id"
            ).fetchall(),
            "usage": connection.execute(
                "SELECT call_id,details FROM model_usage ORDER BY call_id"
            ).fetchall(),
        }
    )


def upgrade(connection: sqlite3.Connection, database: Path) -> None:
    version = connection.execute("PRAGMA user_version").fetchone()[0]
    tables = {
        row[0] for row in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")
    }
    if version > FORMAT_VERSION or version not in {0, 1, 2}:
        raise ValueError(f"存档格式 v{version} 尚不受支持；原文件保留，请用对应版本读取。")
    if not tables:
        return
    if version == FORMAT_VERSION:
        for (snapshot,) in connection.execute("SELECT snapshot FROM events"):
            data = json.loads(snapshot)
            if data.get("schema_version") != FORMAT_VERSION:
                raise ValueError("存档内事件格式尚不受支持；原文件保留，请使用对应版本读取。")
            event = EventState.model_validate(data)
            if event.provenance is None:
                raise ValueError("v2 存档缺少来源记录；原文件保留，不能隐式补造版本。")
        return
    backup = database.with_name(database.name + ".pre-v2.sqlite3")
    try:
        if str(database) == ":memory:":
            raise ValueError("内存存档不能作为持久 v1 升级来源。")
        # Never overwrite an earlier recoverable source.
        if not backup.exists():
            with backup.open("xb"):
                pass
            with closing(sqlite3.connect(backup)) as destination:
                connection.backup(destination)
        with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as saved:
            migration_rows(saved)
            baseline = semantic_digest(saved)
        rows = migration_rows(connection)
        if semantic_digest(connection) != baseline:
            raise ValueError("已有升级备份与当前旧存档不一致；原文件和备份均保留。")
        connection.execute("BEGIN IMMEDIATE")
        try:
            connection.execute(
                "CREATE TABLE archive_migration("
                "singleton INTEGER PRIMARY KEY CHECK(singleton=1),details TEXT NOT NULL)"
            )
            for identity, event in rows:
                connection.execute(
                    "UPDATE events SET snapshot=? WHERE event_id=?",
                    (event.model_dump_json(), identity),
                )
            connection.execute(
                "INSERT INTO archive_migration VALUES(1,?)",
                (
                    json.dumps(
                        {
                            "from_version": 1,
                            "to_version": 2,
                            "database": str(database),
                            "backup": str(backup),
                            "baseline_digest": baseline,
                            "result": "upgraded",
                        }
                    ),
                ),
            )
            connection.execute("PRAGMA user_version=2")
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
    except (sqlite3.Error, OSError, ValueError) as error:
        raise ValueError(
            f"存档升级失败，原记录未替换；检查 {backup.name} 并修复存储问题后重开。原因：{error}"
        ) from error


def public_versioning(event: EventState, templates: set[str]) -> ArchiveVersioning:
    record = event.provenance
    if record is None:
        raise ValueError("持久事件缺少版本来源记录。")
    dependencies = [
        item.model_copy(
            update={
                "status": "available"
                if item.name in MODULE_DEPENDENCIES and item.version == "1"
                else "missing"
            }
        )
        for item in record.resource_versions
    ]
    if event.template_id not in templates:
        dependencies.append(
            ArchiveDependency(
                name="template:" + event.template_id,
                version=record.template_version,
                status="missing",
            )
        )
    missing = any(item.status == "missing" for item in dependencies)
    status: Literal["archived", "missing_dependencies", "decision_required", "ready"]
    status = (
        "archived"
        if event.outcome == "failure"
        else "missing_dependencies"
        if missing
        else "decision_required"
        if record.continuation_required
        else "ready"
    )
    return ArchiveVersioning(
        history_status=record.history_status,
        continuation_status=status,
        dependencies=dependencies,
        model_policy=record.policies[-1].policy if record.policies else ModelPolicy(),
        policy_revision=len(record.policies),
        message="原存档依赖模块或模板缺失；原人物与结局保留，回顾不会重新生成，请安装对应版本后继续。"
        if missing
        else "原结局与人物记忆已保留，只读回顾不会重新采样。"
        if status == "archived"
        else record.blocked_reason or "原人物与事实已保留，按已选择的版本口径继续。",
    )


def restore_original(database: Path) -> dict[str, object]:
    """Restore only the original path before any new semantic work or sampling."""
    from choice.storage import acquire_database_lease

    database = database.resolve()
    if not database.is_file():
        raise ValueError("原存档不存在；恢复工具不创建第二份可玩的事件。")
    lease = acquire_database_lease(database)
    try:
        backup = database.with_name(database.name + ".pre-v2.sqlite3")
        if not backup.is_file():
            raise ValueError("找不到原路径的 v1 升级备份，现有记录保留。")
        with closing(
            sqlite3.connect(database.as_uri() + "?mode=rw", uri=True, isolation_level=None)
        ) as destination:
            version = destination.execute("PRAGMA user_version").fetchone()[0]
            if version != FORMAT_VERSION:
                raise ValueError("只支持撤销已完成的 v1→v2 升级；原记录与备份保留。")
            manifest_row = destination.execute(
                "SELECT details FROM archive_migration WHERE singleton=1"
            ).fetchone()
            if manifest_row is None:
                raise ValueError("没有可核验的升级记录；原记录与备份保留。")
            manifest = json.loads(manifest_row[0])
            if manifest["database"] != str(database) or manifest["backup"] != str(backup):
                raise ValueError("只能恢复最初升级的原路径，不能复制出另一场挑战。")
            if semantic_digest(destination) != manifest["baseline_digest"]:
                raise ValueError(
                    "升级后已有新的世界推进、候选、结局或模型调用；不能回档重试，现有记录和备份保留。"
                )
            with closing(sqlite3.connect(backup.as_uri() + "?mode=ro", uri=True)) as source:
                migration_rows(source)
                if semantic_digest(source) != manifest["baseline_digest"]:
                    raise ValueError("备份与原升级记录不一致；现有记录和备份均保留。")
                # sqlite3_backup performs one destination transaction. No file
                # replacement or deletion can invalidate another process's lock.
                source.backup(destination)
        return {"restored_format_version": 1, "database": str(database), "backup_preserved": True}
    finally:
        if lease is not None:
            lease.close()


def main() -> int:
    import argparse
    import sys

    parser = argparse.ArgumentParser(
        description="撤销尚无新世界进展的 v1→v2 存档升级（仅原路径）。"
    )
    parser.add_argument("operation", choices=["restore"])
    parser.add_argument("database", type=Path)
    args = parser.parse_args()
    try:
        print(json.dumps(restore_original(args.database), ensure_ascii=False))
    except (ValueError, OSError, sqlite3.Error) as error:
        print(f"恢复未执行；现有存档与备份保留。{error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
