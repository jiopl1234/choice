"""A single durable commit boundary for event snapshots and semantic records."""

import json
import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, BinaryIO

from choice.ai import FailureCode, ModelResult
from choice.grounding import omitted_sources
from choice.models import EventState, PreparationRecord, SessionState
from choice.scheduling import ScheduledJob, current_job
from choice.versioning import upgrade


@dataclass(frozen=True)
class RequestReceipt:
    request_id: str
    fingerprint: str
    event_id: str | None


def acquire_database_lease(path: Path) -> BinaryIO | None:
    if str(path) == ":memory:":
        return None
    resolved = path.resolve()
    resolved.parent.mkdir(parents=True, exist_ok=True)
    lease = resolved.with_name(resolved.name + ".lock").open("a+b")
    try:
        lease.seek(0, os.SEEK_END)
        if lease.tell() == 0:
            lease.write(b"\0")
            lease.flush()
        lease.seek(0)
        if sys.platform == "win32":
            import msvcrt

            msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl

            fcntl.flock(lease.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError as error:
        lease.close()
        raise ValueError("该存档已有运行中的权威会话，请先关闭原服务。") from error
    return lease


class WorldStore:
    def __init__(self, path: Path) -> None:
        self.closed = False
        self.lease_file = acquire_database_lease(path)
        try:
            self.connection = sqlite3.connect(str(path), isolation_level=None)
        except BaseException:
            if self.lease_file is not None:
                self.lease_file.close()
            raise
        try:
            upgrade(self.connection, path.resolve() if str(path) != ":memory:" else path)
            self.initialize()
        except BaseException:
            self.close()
            raise

    def initialize(self) -> None:
        self.connection.execute("PRAGMA journal_mode=WAL")
        self.connection.execute("PRAGMA synchronous=FULL")
        self.connection.execute("PRAGMA foreign_keys=ON")
        self.connection.execute("PRAGMA busy_timeout=5000")
        self.connection.executescript(
            """
            CREATE TABLE IF NOT EXISTS events (
                event_id TEXT PRIMARY KEY,
                snapshot TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS event_log (
                sequence INTEGER PRIMARY KEY AUTOINCREMENT,
                event_id TEXT NOT NULL REFERENCES events(event_id),
                revision INTEGER NOT NULL,
                kind TEXT NOT NULL,
                details TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS requests (
                request_id TEXT PRIMARY KEY,
                fingerprint TEXT NOT NULL,
                event_id TEXT REFERENCES events(event_id)
            );
            CREATE TABLE IF NOT EXISTS session_state (
                singleton INTEGER PRIMARY KEY CHECK(singleton=1),
                snapshot TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS candidate_events (
                template_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL UNIQUE REFERENCES events(event_id)
            );
            CREATE TABLE IF NOT EXISTS model_usage (
                call_id TEXT PRIMARY KEY,
                event_id TEXT NOT NULL,
                role TEXT NOT NULL,
                details TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runtime_jobs (
                job_id TEXT PRIMARY KEY,
                details TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS runtime_job_calls (
                job_id TEXT NOT NULL,
                call_id TEXT NOT NULL REFERENCES model_usage(call_id),
                PRIMARY KEY(job_id,call_id)
            );
            CREATE TABLE IF NOT EXISTS preparations (
                request_id TEXT PRIMARY KEY,
                snapshot TEXT NOT NULL
            );
            """
        )
        self.connection.execute("PRAGMA user_version=2")

    def load_events(self) -> dict[str, EventState]:
        events = {
            event.event_id: event
            for (snapshot,) in self.connection.execute("SELECT snapshot FROM events ORDER BY rowid")
            for event in [EventState.model_validate_json(snapshot)]
        }
        if len({event.template_id for event in events.values()}) != len(events):
            raise ValueError("存档包含重复的候选事件，不能作为同一挑战重新运行。")
        return events

    def record_usage[T](
        self,
        call_id: str,
        event_id: str,
        role: str,
        result: ModelResult[T],
        *,
        latency_ms: float | None = None,
        version_context: dict[str, Any] | None = None,
        judge_audit: dict[str, Any] | None = None,
    ) -> None:
        """Technical consumption is durable without modifying an archived world."""
        if self.closed:
            return
        details: dict[str, Any] = {
            "provider": result.provider,
            "model": result.model,
            "input_tokens": result.usage.input_tokens,
            "output_tokens": result.usage.output_tokens,
            "total_tokens": result.usage.total_tokens,
            "requests": result.usage.requests,
            "failure": result.failure.code.value if result.failure else None,
            "estimated_tokens": result.accounting.estimated_tokens,
            "reported_tokens": result.accounting.reported_tokens,
            "unknown_usage_requests": result.accounting.unknown_usage_requests,
            "cost_status": "unknown",
            "adopted": None,
            "discarded": None,
        }
        failure = result.failure
        if failure is not None and failure.code == FailureCode.INVALID_RESPONSE and failure.detail:
            # Only the adapter's own facts about a received response (for example
            # finish_reason and token counts) are durable; remote HTTP error bodies
            # stay in logs and in-memory results.
            details["failure_detail"] = failure.detail
        # A bounded grounding review's recorded input states how many sources it left out.
        omitted = max(
            result.accounting.omitted_sources,
            omitted_sources(judge_audit.get("input")) if judge_audit is not None else 0,
        )
        if omitted:
            details["omitted_sources"] = omitted
        job = current_job.get()
        if job is not None:
            details.update(
                job_id=job.job_id, latency_ms=job.latency_ms, queue_wait_ms=job.queue_wait_ms
            )
        if latency_ms is not None:
            details["latency_ms"] = latency_ms
        if version_context:
            details.update(version_context)
        if judge_audit is not None:
            details["judge_audit"] = judge_audit
        self.connection.execute(
            "INSERT INTO model_usage(call_id,event_id,role,details) VALUES (?,?,?,?)",
            (call_id, event_id, role, json.dumps(details, ensure_ascii=False)),
        )
        if job is not None:
            self.connection.execute(
                "INSERT INTO runtime_job_calls(job_id,call_id) VALUES (?,?)", (job.job_id, call_id)
            )

    def record_job(self, job: ScheduledJob) -> None:
        if self.closed:
            return
        self.connection.execute(
            "INSERT INTO runtime_jobs(job_id,details) VALUES (?,?) "
            "ON CONFLICT(job_id) DO UPDATE SET details=excluded.details",
            (job.job_id, json.dumps(job.telemetry(), ensure_ascii=False)),
        )
        if job.adopted is not None:
            self.mark_job_usage(job.job_id, job.adopted, job.status)

    def mark_job_usage(self, job_id: str, adopted: bool, status: str) -> None:
        if self.closed:
            return
        for call_id, serialized in self.connection.execute(
            "SELECT calls.call_id,calls.details FROM model_usage calls "
            "JOIN runtime_job_calls jobs ON jobs.call_id=calls.call_id WHERE jobs.job_id=?",
            (job_id,),
        ):
            details = json.loads(serialized)
            if details.get("job_id") == job_id:
                details.update(adopted=adopted, discarded=None if adopted else status)
                self.connection.execute(
                    "UPDATE model_usage SET details=? WHERE call_id=?",
                    (json.dumps(details, ensure_ascii=False), call_id),
                )

    def jobs(self) -> list[dict[str, Any]]:
        return [
            json.loads(details)
            for (details,) in self.connection.execute(
                "SELECT details FROM runtime_jobs ORDER BY rowid DESC LIMIT 100"
            )
        ]

    def usage(self) -> list[dict[str, Any]]:
        calls = []
        for call_id, event_id, role, details in self.connection.execute(
            "SELECT call_id,event_id,role,details FROM model_usage ORDER BY rowid"
        ):
            entry: dict[str, Any] = {
                "call_id": call_id,
                "event_id": event_id,
                "role": role,
                **json.loads(details),
            }
            entry.pop("judge_audit", None)
            calls.append(entry)
        return calls

    def judge_audit(self, call_id: str, event_id: str) -> dict[str, Any] | None:
        row = self.connection.execute(
            "SELECT details FROM model_usage WHERE call_id=? AND event_id=? AND role IN (?, ?, ?)",
            (
                call_id,
                event_id,
                "goodwill_judge",
                "goodwill_judge:source_bound",
                "goodwill_judge:source_balance",
            ),
        ).fetchone()
        return json.loads(row[0]).get("judge_audit") if row else None

    def record_judge_reuse(
        self,
        call_id: str,
        event_id: str,
        batch_id: str,
        job_id: str,
        adopted: bool,
        *,
        source_review: bool = False,
    ) -> None:
        row = self.connection.execute(
            "SELECT details FROM model_usage WHERE call_id=? AND event_id=?", (call_id, event_id)
        ).fetchone()
        if row is not None:
            details = json.loads(row[0])
            # A single bounded recovery: preserve the original disposition and
            # identify its later use without another request or another charge.
            details["source_review_reuse" if source_review else "draft_reuse"] = {
                "batch_id": batch_id,
                "job_id": job_id,
                "adopted": adopted,
            }
            self.connection.execute(
                "UPDATE model_usage SET details=? WHERE call_id=?",
                (json.dumps(details, ensure_ascii=False), call_id),
            )

    def source_review_calls(
        self, event_id: str, batch_id: str, request_digest: str
    ) -> list[tuple[str, dict[str, Any]]]:
        rows = self.connection.execute(
            "SELECT call_id,details FROM model_usage WHERE event_id=? AND role=? "
            "AND json_extract(details,'$.judge_audit.batch_id')=? "
            "AND json_extract(details,'$.judge_audit.request_digest')=? ORDER BY rowid",
            (event_id, "goodwill_grounding:polarity_batch_probe", batch_id, request_digest),
        )
        return [(call_id, json.loads(details)) for call_id, details in rows]

    def retain_judge_recovery(self, call_id: str, event_id: str, recovery: dict[str, Any]) -> None:
        row = self.connection.execute(
            "SELECT details FROM model_usage WHERE call_id=? AND event_id=?", (call_id, event_id)
        ).fetchone()
        if row is not None:
            details = json.loads(row[0])
            details["judge_audit"]["recovery"] = recovery
            self.connection.execute(
                "UPDATE model_usage SET details=? WHERE call_id=?",
                (json.dumps(details, ensure_ascii=False), call_id),
            )

    def receipt(self, request_id: str) -> RequestReceipt | None:
        row = self.connection.execute(
            "SELECT fingerprint, event_id FROM requests WHERE request_id=?", (request_id,)
        ).fetchone()
        if row is None:
            return None
        return RequestReceipt(request_id, row[0], row[1])

    def load_session(self) -> SessionState | None:
        row = self.connection.execute(
            "SELECT snapshot FROM session_state WHERE singleton=1"
        ).fetchone()
        return None if row is None else SessionState.model_validate_json(row[0])

    def load_preparations(self) -> dict[str, PreparationRecord]:
        return {
            record.request_id: record
            for (snapshot,) in self.connection.execute(
                "SELECT snapshot FROM preparations ORDER BY rowid"
            )
            for record in [PreparationRecord.model_validate_json(snapshot)]
        }

    def commit(
        self,
        states: list[EventState],
        kind: str,
        receipt: RequestReceipt | None = None,
        session: SessionState | None = None,
        preparations: list[PreparationRecord] | None = None,
        *,
        npc_id: str | None = None,
    ) -> None:
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            for state in states:
                self.connection.execute(
                    "INSERT INTO events(event_id, snapshot) VALUES (?, ?) "
                    "ON CONFLICT(event_id) DO UPDATE SET snapshot=excluded.snapshot",
                    (state.event_id, state.model_dump_json()),
                )
                self.connection.execute(
                    "INSERT INTO candidate_events(template_id, event_id) VALUES (?, ?) "
                    "ON CONFLICT(template_id) DO NOTHING",
                    (state.template_id, state.event_id),
                )
                bound_event = self.connection.execute(
                    "SELECT event_id FROM candidate_events WHERE template_id=?",
                    (state.template_id,),
                ).fetchone()
                if bound_event is None or bound_event[0] != state.event_id:
                    raise ValueError("候选已绑定另一个事件，不能复制重试。")
                self.connection.execute(
                    "INSERT INTO event_log(event_id, revision, kind, details) VALUES (?, ?, ?, ?)",
                    (
                        state.event_id,
                        state.revision,
                        kind,
                        # npc_id is additive JSON, so archives need no schema migration.
                        json.dumps(
                            {"epoch": state.epoch}
                            if npc_id is None
                            else {"epoch": state.epoch, "npc_id": npc_id}
                        ),
                    ),
                )
            if receipt is not None:
                self.connection.execute(
                    "INSERT INTO requests(request_id, fingerprint, event_id) VALUES (?, ?, ?)",
                    (receipt.request_id, receipt.fingerprint, receipt.event_id),
                )
            if session is not None:
                self.connection.execute(
                    "INSERT INTO session_state(singleton, snapshot) VALUES (1, ?) "
                    "ON CONFLICT(singleton) DO UPDATE SET snapshot=excluded.snapshot",
                    (session.model_dump_json(),),
                )
            for record in preparations or []:
                self.connection.execute(
                    "INSERT INTO preparations(request_id,snapshot) VALUES (?,?) "
                    "ON CONFLICT(request_id) DO UPDATE SET snapshot=excluded.snapshot",
                    (record.request_id, record.model_dump_json()),
                )
            self.connection.execute("COMMIT")
        except BaseException:
            self.connection.execute("ROLLBACK")
            raise

    def close(self) -> None:
        try:
            self.closed = True
            self.connection.close()
        finally:
            if self.lease_file is not None:
                # Closing the descriptor releases the OS lease, including after
                # process death. Keep the lock file so no live lock is unlinked.
                self.lease_file.close()
                self.lease_file = None
