"""A single durable commit boundary for event snapshots and semantic records."""

import json
import os
import sqlite3
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from choice.ai import ModelResult
from choice.models import EventState, SessionState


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
            """
        )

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
        self, call_id: str, event_id: str, role: str, result: ModelResult[T]
    ) -> None:
        """Technical consumption is durable without modifying an archived world."""
        if self.closed:
            return
        details = {
            "provider": result.provider,
            "model": result.model,
            "input_tokens": result.usage.input_tokens,
            "output_tokens": result.usage.output_tokens,
            "total_tokens": result.usage.total_tokens,
            "requests": result.usage.requests,
            "failure": result.failure.code.value if result.failure else None,
        }
        self.connection.execute(
            "INSERT INTO model_usage(call_id,event_id,role,details) VALUES (?,?,?,?)",
            (call_id, event_id, role, json.dumps(details, ensure_ascii=False)),
        )

    def usage(self) -> list[dict[str, str | int | None]]:
        calls = []
        for call_id, event_id, role, details in self.connection.execute(
            "SELECT call_id,event_id,role,details FROM model_usage ORDER BY rowid"
        ):
            entry: dict[str, str | int | None] = {
                "call_id": call_id,
                "event_id": event_id,
                "role": role,
                **json.loads(details),
            }
            calls.append(entry)
        return calls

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

    def commit(
        self,
        states: list[EventState],
        kind: str,
        receipt: RequestReceipt | None = None,
        session: SessionState | None = None,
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
                    (state.event_id, state.revision, kind, json.dumps({"epoch": state.epoch})),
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
