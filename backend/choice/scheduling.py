"""Technical cadence is independent from focus, outcome, and continuous time."""

import asyncio
import logging
from collections.abc import Awaitable, Callable
from contextvars import ContextVar
from dataclasses import dataclass, field
from time import monotonic
from typing import Any, Literal, Protocol
from uuid import uuid4

from choice.ai import ModelCallCancelled, ModelResult
from choice.models import EventState


def cadence(event: EventState) -> Literal["foreground", "background", "success", "stopped"]:
    if event.simulation_mode == "stopped":
        return "stopped"
    if event.outcome == "success":
        return "success"
    return event.simulation_mode


def decision_interval_ms(event: EventState) -> int:
    return 2000 if cadence(event) == "foreground" else 10000


def language_interval_ms(event: EventState) -> int:
    return 5000 if cadence(event) == "foreground" else 10000


@dataclass(frozen=True)
class SchedulerConfig:
    max_active: int = 8
    max_queued: int = 64
    foreground_burst: int = 3
    priority_burst: int = 2

    def __post_init__(self) -> None:
        for name, upper in (
            ("max_active", 64),
            ("max_queued", 1024),
            ("foreground_burst", 32),
            ("priority_burst", 32),
        ):
            value = getattr(self, name)
            if type(value) is not int or not 1 <= value <= upper:
                raise ValueError(f"{name} 必须为 1 到 {upper} 的整数。")


class JobOwner(Protocol):
    closed: bool


@dataclass(eq=False)
class ScheduledJob:
    key: str
    event_id: str
    role: str
    owner: JobOwner = field(repr=False)
    work: Callable[[], Awaitable[Any]] = field(repr=False)
    completed: Callable[[Any], Awaitable[bool | None]] = field(repr=False)
    valid: Callable[[], bool] | None = field(default=None, repr=False)
    on_expired: Callable[[], None] | None = field(default=None, repr=False)
    job_id: str = field(default_factory=lambda: uuid4().hex)
    queued_at: float = field(default_factory=monotonic)
    queued_at_ms: int = 0
    started_at: float | None = None
    queue_wait_ms: float = 0.0
    latency_ms: float = 0.0
    status: str = "queued"
    adopted: bool | None = None
    failure: str | None = None
    cancelled: bool = False
    task: asyncio.Task[None] | None = field(default=None, repr=False)

    def telemetry(self) -> dict[str, Any]:
        return {
            "job_id": self.job_id,
            "event_id": self.event_id,
            "role": self.role,
            "queue_wait_ms": self.queue_wait_ms,
            "latency_ms": self.latency_ms,
            "status": self.status,
            "adopted": self.adopted,
            "failure": self.failure,
        }


current_job: ContextVar[ScheduledJob | None] = ContextVar("choice_scheduled_job", default=None)


class RuntimeScheduler:
    """Round-robin event/role fairness with bounded interactive priority bursts."""

    priority_roles = frozenset(
        {"administrator", "goodwill_judge", "detection_verifier", "event_preparation"}
    )

    def __init__(
        self,
        config: SchedulerConfig,
        foreground: Callable[[str], bool],
        simulation_time: Callable[[str], int],
        report: Callable[[ScheduledJob], None],
        cancelled_call: Callable[[str, str, ModelResult[Any]], Awaitable[None]] | None = None,
    ) -> None:
        self.config = config
        self.foreground = foreground
        self.simulation_time = simulation_time
        self.report = report
        self.cancelled_call = cancelled_call
        self.jobs: dict[str, ScheduledJob] = {}
        self.active: dict[str, ScheduledJob] = {}
        self.queue: list[ScheduledJob] = []
        self.closed = False
        self.rejected = 0
        self.pump_pending = False
        self.foreground_streak = 0
        self.priority_streak = 0
        self.sequence = 0
        self.event_served: dict[str, int] = {}
        self.role_served: dict[tuple[str, str], int] = {}

    def submit(
        self,
        owner: JobOwner,
        key: str,
        role: str,
        work: Callable[[], Awaitable[Any]],
        completed: Callable[[Any], Awaitable[bool | None]],
        valid: Callable[[], bool] | None = None,
        on_expired: Callable[[], None] | None = None,
    ) -> bool:
        if self.closed or owner.closed or key in self.jobs:
            return False
        if len(self.queue) >= self.config.max_queued:
            self.rejected += 1
            return False
        event_id = key.split(":", 1)[0]
        job = ScheduledJob(
            key,
            event_id,
            role,
            owner,
            work,
            completed,
            valid=valid,
            on_expired=on_expired,
            queued_at_ms=self.simulation_time(event_id),
        )
        self.jobs[key] = job
        self.queue.append(job)
        self.report(job)
        self.request_pump()
        return True

    def request_pump(self) -> None:
        if not self.pump_pending and not self.closed:
            self.pump_pending = True
            asyncio.get_running_loop().call_soon(self.pump)

    def select(self) -> ScheduledJob:
        high = [job for job in self.queue if job.role in self.priority_roles]
        normal = [job for job in self.queue if job.role not in self.priority_roles]
        if high and (not normal or self.priority_streak < self.config.priority_burst):
            candidates = high
            self.priority_streak += 1
        else:
            candidates = normal
            self.priority_streak = 0
        foreground = [job for job in candidates if self.foreground(job.event_id)]
        background = [job for job in candidates if not self.foreground(job.event_id)]
        if foreground and (not background or self.foreground_streak < self.config.foreground_burst):
            candidates = foreground
            self.foreground_streak += 1
        else:
            candidates = background
            self.foreground_streak = 0
        event_id = min(
            dict.fromkeys(job.event_id for job in candidates),
            key=lambda identity: self.event_served.get(identity, -1),
        )
        event_jobs = [job for job in candidates if job.event_id == event_id]
        role = min(
            dict.fromkeys(job.role for job in event_jobs),
            key=lambda value: self.role_served.get((event_id, value), -1),
        )
        job = next(job for job in event_jobs if job.role == role)
        self.sequence += 1
        self.event_served[event_id] = self.sequence
        self.role_served[event_id, role] = self.sequence
        self.queue.remove(job)
        return job

    def pump(self) -> None:
        self.pump_pending = False
        if self.closed:
            return
        while self.queue and len(self.active) < self.config.max_active:
            job = self.select()
            if job.owner.closed or job.valid is not None and not job.valid():
                job.status = "expired"
                job.adopted = False
                job.queue_wait_ms = (monotonic() - job.queued_at) * 1000
                self.jobs.pop(job.key, None)
                self.report(job)
                if job.on_expired is not None:
                    job.on_expired()
                continue
            job.started_at = monotonic()
            job.queue_wait_ms = (job.started_at - job.queued_at) * 1000
            job.status = "active"
            self.active[job.job_id] = job
            self.report(job)
            job.task = asyncio.create_task(self.run(job), name=job.key)

    async def run(self, job: ScheduledJob) -> None:
        token = current_job.set(job)
        try:
            result = await job.work()
            job.latency_ms = (monotonic() - (job.started_at or job.queued_at)) * 1000
            failure = getattr(result, "failure", None)
            job.failure = failure.code.value if failure is not None else None
            adopted = await job.completed(result)
            job.adopted = None if adopted is None else bool(adopted) and not job.cancelled
            job.status = (
                "awaiting_commit"
                if job.adopted is None
                else "adopted"
                if job.adopted
                else "discarded"
            )
        except asyncio.CancelledError as error:
            job.adopted = False
            job.status = "cancelled"
            if isinstance(error, ModelCallCancelled) and self.cancelled_call is not None:
                job.latency_ms = (monotonic() - (job.started_at or job.queued_at)) * 1000
                job.failure = "cancelled"
                await asyncio.shield(
                    self.cancelled_call(job.event_id, error.role or job.role, error.result)
                )
            raise
        except Exception:
            job.adopted = False
            job.status = "failed"
            job.failure = "runtime_error"
            logging.getLogger(__name__).exception("运行任务失败：%s", job.key)
        finally:
            if job.cancelled:
                job.status = "cancelled"
            job.latency_ms = max(
                job.latency_ms, (monotonic() - (job.started_at or job.queued_at)) * 1000
            )
            self.report(job)
            current_job.reset(token)
            if self.jobs.get(job.key) is job:
                self.jobs.pop(job.key)
            self.active.pop(job.job_id, None)
            self.request_pump()

    def cancel(self, job: ScheduledJob) -> None:
        job.cancelled = True
        job.adopted = False
        if self.jobs.get(job.key) is job:
            self.jobs.pop(job.key)
        if job in self.queue:
            self.queue.remove(job)
            job.status = "cancelled"
            job.queue_wait_ms = (monotonic() - job.queued_at) * 1000
            self.report(job)
        elif job.task is not None:
            job.task.cancel()

    def counts(self, event_id: str | None = None) -> tuple[int, int]:
        active = sum(
            not job.cancelled and (event_id is None or job.event_id == event_id)
            for job in self.active.values()
        )
        queued = sum(event_id is None or job.event_id == event_id for job in self.queue)
        return active, queued

    def snapshot(self) -> dict[str, int]:
        return {
            "active_calls": len(self.active),
            "queued_calls": len(self.queue),
            "max_active": self.config.max_active,
            "max_queued": self.config.max_queued,
            "rejected_submissions": self.rejected,
        }

    async def aclose(self) -> None:
        self.closed = True
        for job in list(self.jobs.values()):
            self.cancel(job)
        tasks = [job.task for job in self.active.values() if job.task is not None]
        if tasks:
            await asyncio.wait(tasks, timeout=1.0)
