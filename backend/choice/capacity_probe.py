"""Reproducible observations of public sessions, never a fixture capacity claim."""

import asyncio
import ctypes
import hashlib
import json
import math
import os
import platform
import secrets
import subprocess
import sys
from collections import Counter
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from typing import Any

import httpx
import httpx2
from fastapi.testclient import TestClient

from choice.ai import AIConfig, AIProviders, JevDecisionProvider, LLMProvider, ProviderConfig
from choice.app import create_app
from choice.pricing import PriceBook, estimate_cost

FOREGROUND = "street-tea-break"
BACKGROUNDS = ("ordinary-afternoon", "neighborhood-reading", "park-evening")
TERMINAL_JOBS = {"adopted", "discarded", "cancelled", "failed", "awaiting_commit"}


@dataclass(frozen=True)
class FixturePolicy:
    delay_seconds: float = 0.04
    failure_every: int = 0

    def __post_init__(self) -> None:
        if not math.isfinite(self.delay_seconds) or not 0 <= self.delay_seconds <= 5:
            raise ValueError("Fixture delay must be finite and between 0 and 5 seconds.")
        if type(self.failure_every) is not int or not 0 <= self.failure_every <= 10000:
            raise ValueError("Fixture failure cadence must be between 0 and 10000 calls.")


class OfflineModels:
    """Only HTTP responses are synthetic; production SDKs and quotas remain active."""

    def __init__(self, policy: FixturePolicy | None = None) -> None:
        self.policy = policy or FixturePolicy()
        self.requests = 0

    async def _respond(self) -> bool:
        self.requests += 1
        should_fail = bool(
            self.policy.failure_every and self.requests % self.policy.failure_every == 0
        )
        await asyncio.sleep(self.policy.delay_seconds)
        return should_fail

    async def decision(self, request: httpx2.Request) -> httpx2.Response:
        if await self._respond():
            return httpx2.Response(429, json={"error": "explicit offline rate limit"})
        body = json.loads(request.content)
        options = list(body["questions"]["decision"]["criteria"])
        assert "wait" in options
        return httpx2.Response(
            200,
            json={
                "model": "capacity-fixture-decision",
                "usage": {"input_tokens": 20, "output_tokens": 4},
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

    async def completion(self, request: httpx.Request) -> httpx.Response:
        if await self._respond():
            return httpx.Response(429, json={"error": "explicit offline rate limit"})
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"].split(":", 1)[0]
        state = json.loads(body["messages"][1]["content"])
        payload: dict[str, Any]
        if role == "npc_reflection":
            source = state["self"]["memories"][0]
            payload = {
                "memory": {
                    "kind": "inference",
                    "text": f"我记下已有来源：{source['text'][:300]}",
                    "evidence_ids": [source["id"]],
                },
                "relation_updates": [],
                "detection": {"explicit": False, "claim": "", "evidence_ids": []},
            }
        elif role == "goodwill_judge":
            payload = {
                "value": 54.0,
                "reason": "离线固定中性响应，仅用于测量报告流程。",
                "evidence_ids": [state["evidence"][0]["id"]],
                "covered_npc_ids": state["scoring_npc_ids"],
            }
        else:
            return httpx.Response(503, json={"error": "unplanned offline role"})
        return httpx.Response(
            200,
            json={
                "model": "capacity-fixture-completion",
                "usage": {"prompt_tokens": 20, "completion_tokens": 4, "total_tokens": 24},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {"content": json.dumps(payload, ensure_ascii=False)},
                    }
                ],
            },
        )

    def providers(self) -> AIProviders:
        return AIProviders(
            JevDecisionProvider(
                fixture_config("capacity-fixture-decision"),
                transport=httpx2.MockTransport(self.decision),
            ),
            LLMProvider(
                fixture_config("capacity-fixture-completion"),
                transport=httpx.MockTransport(self.completion),
            ),
            "fixture",
        )


def fixture_config(model: str) -> ProviderConfig:
    return ProviderConfig(
        "offline-key",
        "https://capacity.invalid/v1",
        model,
        max_attempts=1,
        max_tokens_per_window=2_000_000,
        max_requests_per_window=10_000,
        max_context_bytes=256_000,
    )


@dataclass(frozen=True)
class ProbeOptions:
    duration_seconds: float = 10.0
    sample_interval_seconds: float = 0.5
    usage_interval_seconds: float = 10.0
    live: bool = False
    fixture: FixturePolicy = FixturePolicy()
    timeout_seconds: float | None = None

    def __post_init__(self) -> None:
        for name, lower, upper in (
            ("duration_seconds", 0.1, 14400.0),
            ("sample_interval_seconds", 0.01, 60.0),
            ("usage_interval_seconds", 0.01, 300.0),
        ):
            value = getattr(self, name)
            if not math.isfinite(value) or not lower <= value <= upper:
                raise ValueError(f"{name} must be finite and between {lower} and {upper}.")
        if self.timeout_seconds is not None and (
            not math.isfinite(self.timeout_seconds) or not 0.1 <= self.timeout_seconds <= 14400
        ):
            raise ValueError("Timeout must be finite and between 0.1 and 14400 seconds.")


def _safe_config(config: ProviderConfig) -> dict[str, Any]:
    return {
        "model": config.model,
        **{
            name: getattr(config, name)
            for name in (
                "timeout_seconds",
                "max_concurrency",
                "max_attempts",
                "max_queue_size",
                "quota_window_seconds",
                "max_requests_per_window",
                "max_tokens_per_window",
                "max_context_bytes",
                "max_output_tokens",
                "default_output_tokens",
            )
        },
    }


def _hardware() -> dict[str, Any]:
    class MemoryStatus(ctypes.Structure):
        _fields_ = [
            ("length", ctypes.c_ulong),
            ("load", ctypes.c_ulong),
            *[
                (name, ctypes.c_ulonglong)
                for name in (
                    "total_physical",
                    "available_physical",
                    "total_page",
                    "available_page",
                    "total_virtual",
                    "available_virtual",
                    "reserved",
                )
            ],
        ]

    physical: int | None = None
    if sys.platform == "win32":
        status = MemoryStatus()
        status.length = ctypes.sizeof(status)
        if ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
            physical = int(status.total_physical)
    elif hasattr(os, "sysconf"):
        try:
            physical = int(os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES"))
        except (ValueError, OSError):
            pass
    return {
        "os": platform.platform(),
        "python": platform.python_version(),
        "machine": platform.machine(),
        "processor": platform.processor() or None,
        "logical_cpu_count": os.cpu_count(),
        "physical_memory_bytes": physical,
    }


def _code_version() -> dict[str, Any]:
    root = Path(__file__).resolve().parents[2]
    try:
        commit = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        ).stdout.strip()
        changed = subprocess.run(
            ["git", "status", "--porcelain"],
            cwd=root,
            capture_output=True,
            text=True,
            timeout=3,
            check=True,
        ).stdout
        return {"commit": commit, "dirty": bool(changed)}
    except (OSError, subprocess.SubprocessError):
        return {"commit": None, "dirty": None}


def _summary(snapshot: dict[str, Any]) -> dict[str, Any]:
    return {
        "event_id": snapshot["event_id"],
        "template_id": snapshot["template_id"],
        "npc_count": len(snapshot["npcs"]),
        "simulation_mode": snapshot["simulation_mode"],
        "simulation_time_ms": snapshot["simulation_time_ms"],
        "revision": snapshot["revision"],
        "fact_version": snapshot["fact_version"],
        "outcome": snapshot["outcome"],
        "paused": snapshot["paused"],
        "runtime": snapshot["runtime"],
    }


class PublicSamples:
    """Merge the diagnostic window and durable public usage without a DB back door."""

    def __init__(self, client: TestClient, event_ids: Sequence[str], options: ProbeOptions) -> None:
        self.client = client
        self.event_ids = event_ids
        self.options = options
        self.started = monotonic()
        self.last_usage_at = -math.inf
        self.samples: list[dict[str, Any]] = []
        self.calls: dict[str, dict[str, Any]] = {}
        self.jobs: dict[str, dict[str, Any]] = {}

    def read(self, *, force_usage: bool = False) -> dict[str, Any]:
        now = monotonic()
        diagnostics = self.client.get("/v1/diagnostics")
        diagnostics.raise_for_status()
        observed = diagnostics.json()
        for job in observed["jobs"]:
            self.jobs[job["job_id"]] = job
        if force_usage or now - self.last_usage_at >= self.options.usage_interval_seconds:
            usage = self.client.get("/v1/usage")
            usage.raise_for_status()
            for call in usage.json()["calls"]:
                self.calls[call["call_id"]] = call
            self.last_usage_at = now
        snapshots = []
        for identity in self.event_ids:
            response = self.client.get(f"/v1/events/{identity}/snapshot")
            response.raise_for_status()
            snapshots.append(_summary(response.json()))
        sample = {
            "wall_seconds": now - self.started,
            "scheduler": observed["scheduler"],
            "providers": observed["providers"],
            "events": snapshots,
            "diagnostic_job_window_size": len(observed["jobs"]),
        }
        self.samples.append(sample)
        return sample


def _distribution(values: Sequence[float]) -> dict[str, Any]:
    ordered = sorted(values)
    return {
        "count": len(ordered),
        "p50": ordered[max(0, math.ceil(len(ordered) * 0.50) - 1)] if ordered else None,
        "p95": ordered[max(0, math.ceil(len(ordered) * 0.95) - 1)] if ordered else None,
        "max": max(ordered) if ordered else None,
    }


def _call_metrics(
    calls: Sequence[dict[str, Any]], jobs: Mapping[str, dict[str, Any]]
) -> dict[str, Any]:
    latencies, waits = [], []
    for call in calls:
        job_id = call.get("job_id")
        job = jobs.get(job_id) if job_id else None
        if job is not None and job["status"] in TERMINAL_JOBS:
            latencies.append(float(job["latency_ms"]))
        elif not job_id and call.get("latency_ms") is not None:
            latencies.append(float(call["latency_ms"]))
        if call.get("queue_wait_ms") is not None:
            waits.append(float(call["queue_wait_ms"]))
    return {
        "call_records": len(calls),
        "requests": sum(call["requests"] for call in calls),
        "latency_ms": _distribution(latencies),
        "latency_missing_records": len(calls) - len(latencies),
        "queue_wait_ms": _distribution(waits),
        "queue_wait_missing_records": len(calls) - len(waits),
        "failures": dict(Counter(call["failure"] for call in calls if call["failure"])),
        "adopted": sum(call["adopted"] is True for call in calls),
        "discarded": sum(call["adopted"] is False for call in calls),
        "adoption_pending": sum(call["adopted"] is None for call in calls),
        "discard_reasons": dict(Counter(call["discarded"] for call in calls if call["discarded"])),
    }


def _metrics(observations: PublicSamples) -> dict[str, Any]:
    calls = list(observations.calls.values())
    token_fields = ("input_tokens", "output_tokens", "total_tokens", "reported_tokens")
    tokens = {}
    for field in token_fields:
        known = [call[field] for call in calls if call.get(field) is not None]
        tokens[field] = {
            "known_subtotal": sum(known) if known else None,
            "known_records": len(known),
            "unknown_records": len(calls) - len(known),
        }
    return {
        "all_calls": _call_metrics(calls, observations.jobs),
        "by_role": {
            role: _call_metrics(
                [call for call in calls if call["role"] == role],
                observations.jobs,
            )
            for role in sorted({call["role"] for call in calls})
        },
        "by_event": {
            identity: _call_metrics(
                [call for call in calls if call["event_id"] == identity],
                observations.jobs,
            )
            for identity in observations.event_ids
        },
        "model_ids_observed": sorted({call["model"] for call in calls if call["model"]}),
        "tokens": tokens,
        "unknown_usage_requests": sum(call["unknown_usage_requests"] for call in calls),
        "estimated_tokens": sum(call["estimated_tokens"] for call in calls),
        "cost": {"status": "unknown", "amount": None, "currency": None, "prices": None},
        "sampled_queue_peak": max(
            (row["scheduler"]["queued_calls"] for row in observations.samples), default=None
        ),
        "sampled_active_peak": max(
            (row["scheduler"]["active_calls"] for row in observations.samples), default=None
        ),
        "observed_job_failures": dict(
            Counter(job["failure"] for job in observations.jobs.values() if job["failure"])
        ),
    }


def summarize_npc_actions(
    npc_ids: Sequence[str], calls: Sequence[dict[str, Any]]
) -> dict[str, Any]:
    """Which NPCs had at least one adopted decision, from durable public usage records."""
    adopted = [
        call for call in calls if call["role"] == "npc_decision" and call.get("adopted") is True
    ]
    acted = {call["npc_id"] for call in adopted if call.get("npc_id")}
    return {
        "npc_count": len(npc_ids),
        "adopted_action_npc_count": len(acted & set(npc_ids)),
        "npcs_without_adopted_action": [item for item in npc_ids if item not in acted],
        "adopted_actions": len(adopted),
        # Records written before npc_id was preserved cannot be attributed to anyone.
        "actions_without_npc_id": sum(not call.get("npc_id") for call in adopted),
    }


def run_probe(
    options: ProbeOptions,
    db_path: Path,
    *,
    environ: Mapping[str, str] | None = None,
    stop_event: Event | None = None,
    prices: PriceBook | None = None,
) -> dict[str, Any]:
    """A fresh public session; fixture mode never consults live provider configuration."""
    report: dict[str, Any] = {
        "report_version": 1,
        "created_at_utc": datetime.now(UTC).isoformat(),
        "mode": "live" if options.live else "fixture",
        "status": "not_run",
        "reason": None,
        "capacity_verdict": "not_assessed",
        "quality_verdict": "not_run",
        "hardware": _hardware(),
        "code": _code_version(),
        "requested_duration_seconds": options.duration_seconds,
        "recommendation_seconds": 3600,
        "deviation": "Offline harness only; real model capacity and quality unmeasured."
        if not options.live
        else "Record actual duration and limitations before drawing any capacity conclusion.",
        "database": str(db_path.resolve()),
        "cleanup": {"paused": False, "saved": False},
        "fixture_policy": {
            "version": 1,
            "decision": "legal wait only",
            "reflection": "own existing sourced memory only",
            "goodwill": "fixed neutral 54; no quality inference",
            "tokens": "synthetic HTTP usage fields, not real billable consumption",
            "delay_seconds": options.fixture.delay_seconds,
            "failure_every": options.fixture.failure_every,
        }
        if not options.live
        else None,
        "coverage": {
            "usage": "durable /v1/usage, periodically refreshed and finally fetched",
            "jobs": "sampled diagnostics windows (last 100); unsampled history is incomplete",
            "peaks": "sampled peaks only; bursts between samples may be missed",
            "latency": "completed scheduler job work and commit; not isolated network RTT",
            "percentiles": "nearest rank; missing final job durations excluded, not assumed zero",
        },
    }
    if db_path.exists():
        report["reason"] = "fresh_database_required"
        return report
    local_token = secrets.token_urlsafe(24)
    if options.live:
        env = os.environ if environ is None else environ
        if env.get("CHOICE_AI_MODE") != "live":
            report["reason"] = "live_mode_and_complete_jev_llm_configuration_required"
            return report
        try:
            config = AIConfig.from_env(env)
        except ValueError:
            report["reason"] = "invalid_live_configuration"
            return report
        if config.ai_mode != "live":
            report["reason"] = "live_mode_and_complete_jev_llm_configuration_required"
            return report
        report["provider_config"] = {
            "jev": _safe_config(config.jev),
            "llm": _safe_config(config.llm),
        }
        try:
            app = create_app(db_path=db_path, ai_config=config, session_token=local_token)
        except Exception as error:
            report["reason"] = f"app_setup_error:{type(error).__name__}"
            return report
    else:
        models = OfflineModels(options.fixture)
        report["provider_config"] = {
            "jev": _safe_config(fixture_config("capacity-fixture-decision")),
            "llm": _safe_config(fixture_config("capacity-fixture-completion")),
        }
        try:
            app = create_app(
                db_path=db_path,
                providers=models.providers(),
                session_token=local_token,
                tick_interval_seconds=0.05,
            )
        except Exception as error:
            report["reason"] = f"app_setup_error:{type(error).__name__}"
            return report
    observations: PublicSamples | None = None
    measured_start: float | None = None
    measured_end: float | None = None
    try:
        with TestClient(app, headers={"Authorization": f"Bearer {local_token}"}) as client:
            identities = []
            try:
                catalog = client.get("/v1/catalog")
                catalog.raise_for_status()
                candidates = {entry["template_id"]: entry for entry in catalog.json()["events"]}
                report["catalog_sha256"] = hashlib.sha256(
                    json.dumps(catalog.json(), ensure_ascii=False, sort_keys=True).encode()
                ).hexdigest()
                client.post(
                    "/v1/session/pause",
                    json={
                        "paused": True,
                        "request_id": "capacity-prepare",
                    },
                ).raise_for_status()
                report["workload"] = []
                for index, template in enumerate((FOREGROUND, *BACKGROUNDS)):
                    if candidates[template]["generation_enabled"]:
                        raise ValueError("Capacity candidates must be already authored.")
                    response = client.post(
                        "/v1/events",
                        json={
                            "template_id": template,
                            "request_id": f"capacity-enter-{index}",
                        },
                    )
                    response.raise_for_status()
                    identity = response.json()["event_id"]
                    identities.append(identity)
                    report["workload"].append(
                        {
                            "event_id": identity,
                            "template_id": template,
                            "template_version": candidates[template]["template_version"],
                            "content_schema_version": candidates[template][
                                "content_schema_version"
                            ],
                            "npc_count": len(response.json()["npcs"]),
                            "npc_ids": [item["id"] for item in response.json()["npcs"]],
                            "expected_mode": "foreground" if index == 0 else "background",
                        }
                    )
                client.post(
                    "/v1/focus",
                    json={
                        "event_id": identities[0],
                        "request_id": "capacity-focus-foreground",
                    },
                ).raise_for_status()
                observations = PublicSamples(client, identities, options)
                observations.read(force_usage=True)
                measured_start = monotonic()
                observations.started = measured_start
                client.post(
                    "/v1/session/pause",
                    json={
                        "paused": False,
                        "request_id": "capacity-start",
                    },
                ).raise_for_status()
                report["status"] = "completed"
                while True:
                    elapsed = monotonic() - measured_start
                    if stop_event is not None and stop_event.is_set():
                        report.update(status="partial", reason="stop_requested")
                        break
                    if options.timeout_seconds is not None and elapsed >= options.timeout_seconds:
                        report.update(status="partial", reason="wall_timeout")
                        break
                    if elapsed >= options.duration_seconds:
                        break
                    client.post("/v1/session/heartbeat").raise_for_status()
                    observations.read()
                    remaining = options.duration_seconds - (monotonic() - measured_start)
                    sleep(max(0.0, min(options.sample_interval_seconds, remaining)))
                measured_end = monotonic()
            except KeyboardInterrupt:
                report.update(status="partial", reason="interrupted")
            except (TimeoutError, httpx.TimeoutException):
                report.update(status="partial", reason="timeout")
            except Exception as error:
                report.update(
                    status="partial", reason=f"public_session_error:{type(error).__name__}"
                )
            finally:
                measured_end = measured_end or monotonic()
                try:
                    paused = client.post(
                        "/v1/session/pause",
                        json={
                            "paused": True,
                            "request_id": "capacity-finish",
                        },
                    )
                    paused.raise_for_status()
                    report["cleanup"]["paused"] = paused.json()["paused"] is True
                    saved = client.post("/v1/session/shutdown")
                    saved.raise_for_status()
                    report["cleanup"]["saved"] = saved.json()["saved"] is True
                    if observations is not None:
                        deadline = monotonic() + 1.0
                        while True:
                            final = observations.read(force_usage=True)
                            if final["scheduler"]["active_calls"] == 0 or monotonic() >= deadline:
                                break
                            sleep(0.02)
                        report["cleanup"]["active_calls_at_final_sample"] = final["scheduler"][
                            "active_calls"
                        ]
                except Exception as error:
                    report["cleanup"]["error"] = type(error).__name__
                    report.update(status="partial", reason=report["reason"] or "cleanup_failed")
    except KeyboardInterrupt:
        report.update(status="partial", reason="interrupted")
    except Exception as error:
        report.update(status="partial", reason=f"session_lifetime_error:{type(error).__name__}")
    report["measured_wall_seconds"] = (
        max(0.0, (measured_end or monotonic()) - measured_start)
        if measured_start is not None
        else None
    )
    if observations is not None and observations.samples:
        report["metrics"] = _metrics(observations)
        report["samples"] = observations.samples
        report["calls"] = list(observations.calls.values())
        if prices is not None:
            report["metrics"]["cost"] = estimate_cost(
                report["calls"], prices, real_usage=options.live
            )
        report["sampled_jobs"] = list(observations.jobs.values())
        first, last = observations.samples[0], observations.samples[-1]
        for workload in report["workload"]:
            identity = workload["event_id"]
            start = next(row for row in first["events"] if row["event_id"] == identity)
            end = next(row for row in last["events"] if row["event_id"] == identity)
            history = [
                event["runtime"]
                for sample in observations.samples
                for event in sample["events"]
                if event["event_id"] == identity
            ]
            workload.update(
                simulated_ms=end["simulation_time_ms"] - start["simulation_time_ms"],
                actual_mode=end["simulation_mode"],
                paused=end["paused"],
                sampled_peak_lag_ms=max(row["lag_ms"] for row in history),
                sampled_peak_backlog=max(
                    row["active_calls"] + row["queued_calls"] for row in history
                ),
                final_lag_ms=end["runtime"]["lag_ms"],
                final_semantic_gap_ms=max(
                    0, end["simulation_time_ms"] - end["runtime"]["last_semantic_update_ms"]
                ),
                npc_actions=summarize_npc_actions(
                    workload["npc_ids"],
                    [call for call in report["calls"] if call["event_id"] == identity],
                ),
            )
    return report
