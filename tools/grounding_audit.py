"""Evaluate frozen reason grounding without replaying a world or changing historical M."""

import argparse
import asyncio
import hashlib
import json
import math
import os
import sys
import tempfile
import time
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import asdict, dataclass, replace
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import uuid4

import httpx
from choice.ai._validation import check_json_depth
from choice.ai.config import AIConfig, ProviderConfig
from choice.ai.llm import LLMProvider
from choice.ai.types import CompletionProvider, ModelCallCancelled, ModelResult, State
from choice.grounding import FactGroundingReviewer, GroundingDraft, GroundingVerdict
from choice.grounding_wire import encode_grounding
from choice.judging import EvaluationBatch, Evidence, JudgeNPCView, RelationView, evaluation_input
from jsonschema import Draft202012Validator
from pydantic import ValidationError

SUITE_VERSION = "grounding-audit-cases-1"
VERDICTS = {"grounded", "unsupported", "uncertain"}


def object_hash(value: Any) -> str:
    encoded = json.dumps(
        value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def _object(value: Any, keys: set[str] | None = None) -> dict[str, Any]:
    if not isinstance(value, dict) or (keys is not None and set(value) != keys):
        raise ValueError("Invalid object shape.")
    return value


def _text(value: Any) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError("Expected nonempty text.")
    return value


def _texts(value: Any, *, unique: bool = False) -> list[str]:
    if not isinstance(value, list):
        raise ValueError("Expected a string list.")
    result = [_text(item) for item in value]
    if unique and len(set(result)) != len(result):
        raise ValueError("Duplicate identifiers.")
    return result


def _integer(value: Any) -> int:
    if type(value) is not int or value < 0:
        raise ValueError("Expected a nonnegative integer.")
    return value


def _number(value: Any) -> float:
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValueError("Expected a finite number.")
    return float(value)


def _evidence(value: Any) -> Evidence:
    item = _object(
        value, {"id", "kind", "text", "npc_ids", "simulation_time_ms", "public", "source_ids"}
    )
    if type(item["public"]) is not bool:
        raise ValueError("Invalid visibility.")
    return Evidence(
        _text(item["id"]),
        _text(item["kind"]),
        _text(item["text"]),
        tuple(_texts(item["npc_ids"], unique=True)),
        _integer(item["simulation_time_ms"]),
        item["public"],
        tuple(_texts(item["source_ids"], unique=True)),
    )


def canonical_batch(value: Any) -> EvaluationBatch:
    """Reject incomplete/malformed canonical input before any provider is created."""
    item = _object(
        value,
        {"batch_id", "event_id", "epoch", "fact_version", "scoring_npc_ids", "evidence", "members"},
    )
    scoring_ids = _texts(item["scoring_npc_ids"], unique=True)
    if not scoring_ids or not isinstance(item["evidence"], list):
        raise ValueError("A complete fixed batch is required.")
    if not isinstance(item["members"], list) or not item["members"]:
        raise ValueError("Missing members.")
    members: list[JudgeNPCView] = []
    for raw in item["members"]:
        member = _object(raw, {"npc_id", "name", "goals", "memories", "relations", "needs"})
        if not isinstance(member["memories"], list):
            raise ValueError("Invalid memories.")
        relations: dict[str, RelationView] = {}
        for npc_id, raw_relation in _object(member["relations"]).items():
            relation = _object(raw_relation, {"trust", "description"})
            trust = _number(relation["trust"])
            if not 0 <= trust <= 100:
                raise ValueError("Invalid historical trust.")
            relations[_text(npc_id)] = RelationView(
                relation["trust"], _text(relation["description"])
            )
        needs = _object(member["needs"])
        for key, number in needs.items():
            _text(key)
            _number(number)
        members.append(
            JudgeNPCView(
                _text(member["npc_id"]),
                _text(member["name"]),
                tuple(_texts(member["goals"])),
                tuple(_evidence(memory) for memory in member["memories"]),
                relations,
                needs,
            )
        )
    if len(members) != len(scoring_ids) or {m.npc_id for m in members} != set(scoring_ids):
        raise ValueError("Members do not match the fixed scoring set.")
    batch = EvaluationBatch(
        _text(item["batch_id"]),
        _text(item["event_id"]),
        _integer(item["epoch"]),
        _integer(item["fact_version"]),
        tuple(scoring_ids),
        tuple(_evidence(evidence) for evidence in item["evidence"]),
        tuple(members),
    )
    available = [e.id for e in batch.evidence]
    if len(set(available)) != len(available) or not available:
        raise ValueError("Duplicate or absent batch evidence.")
    # Rebuilding must preserve every supplied field, including private records and ordering.
    if object_hash(evaluation_input(batch)) != object_hash(value):
        raise ValueError("Canonical reconstruction changed input.")
    return batch


def _pointer(value: Any, pointer: str) -> Any:
    if not pointer.startswith("/"):
        raise ValueError("Invalid JSON pointer.")
    try:
        for part in pointer[1:].split("/"):
            key = part.replace("~1", "/").replace("~0", "~")
            value = value[int(key)] if isinstance(value, list) else value[key]
    except (KeyError, IndexError, TypeError, ValueError):
        raise ValueError("Unresolved annotation pointer.") from None
    return value


def _unique_json(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    result: dict[str, Any] = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate JSON key.")
        result[key] = value
    return result


def _reject_constant(value: str) -> None:
    raise ValueError("Nonfinite JSON constant.")


@dataclass(frozen=True)
class GroundingSuite:
    sha256: str
    data: dict[str, Any]
    sources: dict[str, dict[str, Any]]
    batches: dict[str, EvaluationBatch]
    cases: tuple[dict[str, Any], ...]


def load_suite(path: Path) -> GroundingSuite:
    raw = path.read_bytes()
    if len(raw) > 2_000_000:
        raise ValueError("Suite is too large.")
    data = _object(
        json.loads(raw, object_pairs_hook=_unique_json, parse_constant=_reject_constant),
        {
            "schema_version",
            "purpose",
            "label_provenance",
            "hash_format",
            "protocol_limits",
            "sources",
            "cases",
        },
    )
    if data["schema_version"] != SUITE_VERSION:
        raise ValueError("Unsupported suite version.")
    if not isinstance(data["sources"], list) or not isinstance(data["cases"], list):
        raise ValueError("Missing sources or cases.")
    if not 1 <= len(data["cases"]) <= 16:
        raise ValueError("The suite must be finite, with at most 16 cases.")
    sources: dict[str, dict[str, Any]] = {}
    batches: dict[str, EvaluationBatch] = {}
    for source in data["sources"]:
        source = _object(source)
        source_id = _text(source["id"])
        if source_id in sources:
            raise ValueError("Duplicate source identifier.")
        canonical = source["canonical_input"]
        if object_hash(canonical) != source["canonical_input_sha256"]:
            raise ValueError("Changed frozen canonical input.")
        batch = canonical_batch(canonical)
        if batch.batch_id != source["batch_id"]:
            raise ValueError("Source batch identifier mismatch.")
        historical = _object(source["historical_judgment"])
        if not 0 <= _number(historical["value"]) <= 100:
            raise ValueError("Invalid historical score.")
        payload = {k: historical[k] for k in ("value", "reason", "evidence_ids", "covered_npc_ids")}
        if object_hash(payload) != source["historical_judgment_sha256"]:
            raise ValueError("Changed historical judgment.")
        legend = _object(source["trusted_wire_alias_to_id"])
        if object_hash(legend) != source["trusted_wire_alias_to_id_sha256"]:
            raise ValueError("Changed recorded wire alias legend.")
        for alias, identifier in legend.items():
            _text(alias)
            _text(identifier)
        sources[source_id] = source
        batches[source_id] = batch
    identifiers: set[str] = set()
    pairs: dict[str, str] = {}
    for case in data["cases"]:
        case = _object(case)
        case_id = _text(case["id"])
        if case_id in identifiers:
            raise ValueError("Duplicate case identifier.")
        identifiers.add(case_id)
        source_id = _text(case["source_input_id"])
        if source_id not in sources:
            raise ValueError("Unknown source input.")
        draft = _object(case["draft"], {"reason", "evidence_ids", "covered_npc_ids"})
        reason = _text(draft["reason"])
        if hashlib.sha256(reason.encode("utf-8")).hexdigest() != case["draft_reason_sha256"]:
            raise ValueError("Changed frozen draft reason.")
        batch = batches[source_id]
        available = {e.id for e in batch.evidence}
        available.update(e.id for member in batch.members for e in member.memories)
        if not set(_texts(draft["evidence_ids"], unique=True)) <= available:
            raise ValueError("Draft references unavailable evidence.")
        if set(_texts(draft["covered_npc_ids"], unique=True)) != set(batch.scoring_npc_ids):
            raise ValueError("Draft coverage is incomplete.")
        expected = _object(case["expected"])
        allowed = _texts(expected["allowed_verdicts"], unique=True)
        if not allowed or not set(allowed) <= VERDICTS:
            raise ValueError("Invalid expected grounding labels.")
        for claim in expected["claims"]:
            if _text(claim["reason_excerpt"]) not in reason:
                raise ValueError("Claim annotation is outside the draft.")
            for reference in claim["evidence"]:
                supplied = _pointer(
                    sources[source_id]["canonical_input"], reference["json_pointer"]
                )
                if "quote" in reference:
                    if not isinstance(supplied, str) or reference["quote"] not in supplied:
                        raise ValueError("Unmatched evidence quotation.")
                elif supplied != reference["value"]:
                    raise ValueError("Unmatched evidence field.")
        pair = case["pair_id"]
        if pair is not None:
            pair = _text(pair)
            if pair in pairs and pairs[pair] != source_id:
                raise ValueError("Paired controls changed their canonical input.")
            pairs[pair] = source_id
        if case["reason_provenance"] == "unchanged_provider_return":
            if draft != {k: sources[source_id]["historical_judgment"][k] for k in draft}:
                raise ValueError("Provider-return provenance is inaccurate.")
        elif case["reason_provenance"] != "agent_authored_control":
            raise ValueError("Unclear draft provenance.")
    return GroundingSuite(
        hashlib.sha256(raw).hexdigest(), data, sources, batches, tuple(data["cases"])
    )


def validation_report(suite: GroundingSuite) -> dict[str, Any]:
    """No verdict is inferred by reading author-written expected labels."""
    return {
        "schema_version": "grounding-audit-report-1",
        "status": "inputs_validated",
        "mode": "validation_only",
        "suite_sha256": suite.sha256,
        "component_only": True,
        "public_world_replayed": False,
        "historical_m_written": False,
        "semantic_quality_status": "not_run",
        "semantic_quality_passed": None,
        "provider_requests": 0,
        "cases": [{"id": c["id"], "status": "not_run"} for c in suite.cases],
    }


def _result_record(result: ModelResult[Any]) -> dict[str, Any]:
    failure = None
    if result.failure is not None:
        failure = asdict(result.failure)
        # A typed code and accounting are retained; no remote body or diagnostic text is stored.
        failure.pop("message")
        failure.pop("detail")
    payload = result.payload
    if isinstance(payload, GroundingVerdict):
        payload = payload.model_dump(mode="json")
    return {
        "payload": payload,
        "provider": result.provider,
        "model": result.model,
        "usage": asdict(result.usage),
        "failure": failure,
        "accounting": asdict(result.accounting),
        "output_reference_legend": dict(result.output_reference_legend),
    }


def _contract_metadata(payload: dict[str, Any], state: Mapping[str, Any]) -> dict[str, Any]:
    """Observe fixed contract flags, without retaining or repairing provider prose."""
    codec = encode_grounding(state)
    quotes = "".join(check["quote"] for check in payload["checks"])
    statuses = {check["status"] for check in payload["checks"]}
    expected = (
        "unsupported"
        if "unsupported" in statuses
        else "uncertain"
        if "uncertain" in statuses
        else "grounded"
    )
    result: dict[str, Any] = {
        "status": "checked",
        "draft_coverage_complete": quotes == state["draft"]["reason"],
        "draft_characters": len(state["draft"]["reason"]),
        "quote_characters": len(quotes),
        "checks_verdict_consistent": payload["verdict"] == expected,
        "typed_ids_eligible": (
            set(payload["evidence_ids"]) <= codec.canonical_codec.evidence_aliases
            and set(payload["covered_npc_ids"]) <= codec.canonical_codec.scoring_aliases
        ),
        "member_coverage_complete": (
            set(payload["covered_npc_ids"]) == codec.canonical_codec.scoring_aliases
        ),
        "reference_lists_unique": all(
            len(values) == len(set(values))
            for values in (
                payload["evidence_ids"],
                payload["covered_npc_ids"],
                payload["evidence_paths"],
                *(check["evidence_paths"] for check in payload["checks"]),
            )
        ),
        "top_reference_present": bool(payload["evidence_ids"] or payload["evidence_paths"]),
        "paths_resolve": None,
    }
    if result["typed_ids_eligible"]:
        try:
            codec.restore_response(payload)
        except (ValueError, KeyError, TypeError):
            result["paths_resolve"] = False
        else:
            result["paths_resolve"] = True
    return result


def _bounded_json(content: str | bytes) -> Any:
    """Parse with the adapter's explicit nesting bound, never the platform C stack limit."""
    try:
        value = json.loads(content)
    except RecursionError:
        raise ValueError("JSON nesting is too deep.") from None
    check_json_depth(value)
    return value


def _response_metadata(
    response: httpx.Response,
    state: Mapping[str, Any] | None = None,
    role: str | None = None,
    requested_schema: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Keep bounded shape diagnostics, never provider text or hidden reasoning."""
    result: dict[str, Any] = {
        "http_status": response.status_code,
        "body_bytes": len(response.content),
        "diagnostic_status": "body_too_large",
        "finish_reason": None,
        "visible_content_type": None,
        "visible_content_chars": None,
        "visible_content_json_valid": None,
        "requested_schema_valid": None,
        "grounding_schema_valid": None,
        "grounding_contract": None,
        "reasoning_content_chars": None,
    }
    if len(response.content) > 2_000_000:
        return result
    try:
        decoded = _bounded_json(response.content)
    except (ValueError, UnicodeError):
        result["diagnostic_status"] = "invalid_envelope_json"
        return result
    if not isinstance(decoded, dict) or not isinstance(decoded.get("choices"), list):
        result["diagnostic_status"] = "invalid_envelope_shape"
        return result
    choices = decoded["choices"]
    if not choices or not isinstance(choices[0], dict):
        result["diagnostic_status"] = "invalid_envelope_shape"
        return result
    result["diagnostic_status"] = "parsed"
    finish = choices[0].get("finish_reason")
    result["finish_reason"] = (
        finish
        if isinstance(finish, str)
        and finish in {"stop", "length", "content_filter", "tool_calls", "function_call"}
        else None
        if finish is None
        else "other"
    )
    message = choices[0].get("message")
    if not isinstance(message, dict):
        result["diagnostic_status"] = "invalid_envelope_shape"
        return result
    content = message.get("content")
    result["visible_content_type"] = {
        str: "string",
        list: "array",
        dict: "object",
        int: "number",
        float: "number",
        bool: "boolean",
        type(None): "null",
    }[type(content)]
    reasoning = message.get("reasoning_content")
    if isinstance(reasoning, str):
        result["reasoning_content_chars"] = len(reasoning)
    if isinstance(content, str):
        result["visible_content_chars"] = len(content)
        result["visible_content_json_valid"] = False
        result["grounding_schema_valid"] = False
        try:
            payload = _bounded_json(content)
        except (ValueError, UnicodeError):
            return result
        result["visible_content_json_valid"] = True
        if requested_schema is not None:
            result["requested_schema_valid"] = Draft202012Validator(requested_schema).is_valid(
                payload
            )
        if role in {
            "goodwill_judge:source_bound",
            "goodwill_judge:source_balance",
            "goodwill_grounding:polarity_batch_probe",
        }:
            result["grounding_schema_valid"] = None
            return result
        if role == "goodwill_grounding:bound_source":
            from choice.grounding_bound import BoundResponse, validate_bound_response

            result["grounding_schema_valid"] = None
            result["bound_source_schema_valid"] = False
            result["bound_source_contract_valid"] = None
            try:
                BoundResponse.model_validate(payload)
            except ValidationError:
                return result
            result["bound_source_schema_valid"] = True
            if state is not None:
                try:
                    canonical = encode_grounding(state).restore_response(payload)
                    validate_bound_response(
                        canonical, state["canonical_input"], state["draft"]["reason"]
                    )
                except (ValueError, KeyError, TypeError):
                    result["bound_source_contract_valid"] = False
                else:
                    result["bound_source_contract_valid"] = True
            return result
        if role == "goodwill_grounding:source_witness":
            from choice.grounding_witness import WitnessResponse, validate_witness_response

            result["grounding_schema_valid"] = None
            result["source_witness_schema_valid"] = False
            result["source_witness_contract_valid"] = None
            try:
                WitnessResponse.model_validate(payload)
            except ValidationError:
                return result
            result["source_witness_schema_valid"] = True
            if state is not None:
                try:
                    canonical = encode_grounding(state).restore_response(payload)
                    validate_witness_response(
                        canonical, state["canonical_input"], state["draft"]["reason"]
                    )
                except (ValueError, KeyError, TypeError):
                    result["source_witness_contract_valid"] = False
                else:
                    result["source_witness_contract_valid"] = True
            return result
        try:
            GroundingVerdict.model_validate(payload)
        except ValidationError:
            return result
        result["grounding_schema_valid"] = True
        if state is not None:
            try:
                result["grounding_contract"] = _contract_metadata(payload, state)
            except Exception:
                # Observation failure cannot replace the adapter result or HTTP metadata.
                result["grounding_contract"] = {"status": "unavailable"}
    return result


class RecordedTransport(httpx.AsyncBaseTransport):
    """Capture prompts and safe response shape, with no URL, headers or response text."""

    def __init__(self, inner: httpx.AsyncBaseTransport, calls: list[dict[str, Any]]) -> None:
        self.inner = inner
        self.calls = calls
        self.on_record: Callable[[], None] | None = None

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        allowed = {
            "model",
            "messages",
            "response_format",
            "max_tokens",
            "max_completion_tokens",
            "reasoning_effort",
            "temperature",
        }
        captured = {key: value for key, value in body.items() if key in allowed}
        record = self.calls[-1]
        record["transport_request"] = {
            "body_sha256": hashlib.sha256(request.content).hexdigest(),
            "captured_body": captured,
            "all_body_fields_captured": set(body) <= allowed,
            "headers_and_endpoint_recorded": False,
        }
        if self.on_record is not None:
            self.on_record()
        response = await self.inner.handle_async_request(request)
        record["transport_response"] = {
            "http_status": response.status_code,
            "diagnostic_status": "body_not_read",
        }
        try:
            await response.aread()
        except BaseException:
            # Until this method returns, the wrapper owns the response; HTTPX
            # cannot close it after a failed read or cancellation on our behalf.
            await response.aclose()
            raise
        try:
            record["transport_response"] = _response_metadata(
                response,
                record.get("state"),
                record.get("role"),
                body.get("response_format", {}).get("json_schema", {}).get("schema"),
            )
        except Exception:
            # Optional observation must never replace the adapter's typed
            # result, known usage or cancellation behavior.
            record["transport_response"] = {
                "http_status": response.status_code,
                "body_bytes": len(response.content),
                "diagnostic_status": "unavailable",
            }
        if self.on_record is not None:
            self.on_record()
        return response

    async def aclose(self) -> None:
        await self.inner.aclose()


class RecordedCompletion:
    def __init__(
        self, inner: CompletionProvider, calls: list[dict[str, Any]], on_record: Callable[[], None]
    ) -> None:
        self.inner = inner
        self.calls = calls
        self.on_record = on_record

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        recorded_state = deepcopy(dict(state) if isinstance(state, Mapping) else state)
        record: dict[str, Any] = {
            "role": role,
            "state": recorded_state,
            "state_sha256": object_hash(recorded_state),
            "instructions": instructions,
            "instructions_sha256": hashlib.sha256(instructions.encode("utf-8")).hexdigest(),
            "schema": deepcopy(dict(schema)),
            "schema_sha256": object_hash(schema),
        }
        self.calls.append(record)
        self.on_record()
        started = time.monotonic()
        try:
            result = await self.inner.complete(role, state, instructions, schema)
        except ModelCallCancelled as cancelled:
            record["result"] = _result_record(cancelled.result)
            raise
        except BaseException:
            record["boundary_exception"] = "completion did not return; diagnostics omitted"
            raise
        else:
            record["result"] = _result_record(result)
            return result
        finally:
            record["wall_seconds"] = round(time.monotonic() - started, 6)
            self.on_record()

    async def aclose(self) -> None:
        await self.inner.aclose()


def _fixture_response(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    state = json.loads(body["messages"][1]["content"])
    canonical = state["canonical_input"]
    payload = {
        "verdict": "grounded",
        "reason": "机制 fixture：未进行事实语义判断。",
        "evidence_ids": [canonical["evidence"][0]["id"]],
        "covered_npc_ids": canonical["scoring_npc_ids"],
        "evidence_paths": ["/evidence/0/text"],
        "checks": [
            {
                "quote": state["draft"]["reason"],
                "evidence_paths": ["/evidence/0/text"],
                "basis": "机制 fixture：固定依据占位，未进行事实语义判断。",
                "status": "supported",
            }
        ],
    }
    return httpx.Response(
        200,
        json={
            "model": "fixture-grounding",
            "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
            "usage": {"prompt_tokens": 11, "completion_tokens": 7, "total_tokens": 18},
        },
    )


def _write_report(output: Path, report: dict[str, Any]) -> None:
    if "actual_calls" in report:
        calls = report["actual_calls"]
        returned = [c["result"] for c in calls if "result" in c]
        unaccounted = sum("transport_request" in c and "result" not in c for c in calls)
        report["usage"] = {
            "origin": "reported_provider" if report["mode"] == "live" else "synthetic_fixture",
            "requests": sum(r["usage"]["requests"] for r in returned) + unaccounted,
            "reported_token_subtotal": sum(
                r["accounting"]["reported_tokens"] or 0 for r in returned
            ),
            "unknown_usage_requests": sum(
                r["accounting"]["unknown_usage_requests"] for r in returned
            )
            + unaccounted,
            "completion_calls_without_result": sum("result" not in c for c in calls),
            "unaccounted_transport_attempts": unaccounted,
        }
        report["provider_requests"] = report["usage"]["requests"] if report["mode"] == "live" else 0
    encoded = json.dumps(report, ensure_ascii=False, indent=2, allow_nan=False) + "\n"
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=output,
            prefix=".report-",
            suffix=".tmp",
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(encoded)
            stream.flush()
            os.fsync(stream.fileno())
        temporary.replace(output / "report.json")
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)


class AuditExecutionError(Exception):
    """Carry safe run state when final persistence or cleanup itself fails."""

    def __init__(self, report: dict[str, Any]) -> None:
        super().__init__("The audit ended before its report could be fully finalized.")
        self.report = report


class AuditCancelled(ModelCallCancelled):
    def __init__(self, cancelled: ModelCallCancelled, report: dict[str, Any]) -> None:
        super().__init__(cancelled.result, role=cancelled.role)
        self.report = report


def _runtime_sources() -> dict[str, str]:
    result: dict[str, str] = {}
    for name in (
        __name__,
        "choice.grounding",
        "choice.grounding_witness",
        "choice.grounding_bound",
        "choice.ai.llm",
        "choice.ai.config",
        "choice.ai._calls",
        "choice.ai._quota",
        "choice.ai._send_guard",
    ):
        module = sys.modules.get(name)
        path = getattr(module, "__file__", None)
        if isinstance(path, str):
            result[name] = hashlib.sha256(Path(path).read_bytes()).hexdigest()
    return result


async def evaluate_suite(
    suite: GroundingSuite,
    output: Path,
    provider: CompletionProvider,
    calls: list[dict[str, Any]],
    *,
    mode: str,
    config_record: dict[str, Any] | None = None,
    transport: RecordedTransport | None = None,
    reviewer_type: type[FactGroundingReviewer] = FactGroundingReviewer,
) -> dict[str, Any]:
    """One reviewer call per frozen case, with each actual failure left in the report."""
    report = validation_report(suite)
    report.update(
        status="running",
        mode=mode,
        semantic_quality_status="requires_review" if mode == "live" else "not_run",
        config=config_record,
        cost_status="unknown" if mode == "live" else "not_applicable",
        suite=suite.data,
        started_at=datetime.now(UTC).isoformat(),
        actual_calls=calls,
        cases=[],
        runtime_source_sha256=_runtime_sources(),
        reviewer_type=reviewer_type.__module__ + "." + reviewer_type.__qualname__,
    )

    def persist() -> None:
        _write_report(output, report)

    if transport is not None:
        transport.on_record = persist
    reviewer = reviewer_type(RecordedCompletion(provider, calls, persist))
    cancellation: ModelCallCancelled | None = None
    finalization_error = False
    try:
        _write_report(output, report)
        for case in suite.cases:
            report["active_case_id"] = case["id"]
            source = suite.sources[case["source_input_id"]]
            draft_data = case["draft"]
            draft = GroundingDraft(
                draft_data["reason"],
                tuple(draft_data["evidence_ids"]),
                tuple(draft_data["covered_npc_ids"]),
                tuple(source["trusted_wire_alias_to_id"].items()),
            )
            row: dict[str, Any] = {
                "id": case["id"],
                "source_input_id": source["id"],
                "source_call_id": source["adoption_trace"]["call_id"],
                "canonical_input_sha256": source["canonical_input_sha256"],
                "draft_reason_sha256": case["draft_reason_sha256"],
                "status": "running",
                "actual_call_start_index": len(calls),
                "completion_calls": 0,
            }
            report["cases"].append(row)
            _write_report(output, report)
            before = len(calls)
            result = await reviewer.review(source["canonical_input"], draft)
            row.update(
                status="returned" if result.failure is None else "failed",
                result=_result_record(result),
                completion_calls=len(calls) - before,
                expected_allowed_verdicts=case["expected"]["allowed_verdicts"],
                expectation_match=(
                    result.payload.verdict in case["expected"]["allowed_verdicts"]
                    if mode == "live" and result.payload is not None and result.failure is None
                    else None
                ),
                grounding_basis_status="requires_review" if mode == "live" else "not_run",
            )
            if len(calls) - before > 1 or result.usage.requests > 1:
                raise ValueError("The one-request case bound was exceeded.")
            if object_hash(source["canonical_input"]) != source["canonical_input_sha256"]:
                raise ValueError("The frozen input was mutated.")
            _write_report(output, report)
        report["status"] = "completed"
    except ModelCallCancelled as cancelled:
        report["status"] = "cancelled"
        row = report["cases"][-1]
        row.update(
            status="cancelled",
            result=_result_record(cancelled.result),
            completion_calls=len(calls) - row["actual_call_start_index"],
        )
        cancellation = cancelled
    except (asyncio.CancelledError, KeyboardInterrupt) as interrupted:
        report["status"] = "interrupted"
        report["error_type"] = type(interrupted).__name__
        if report["cases"] and report["cases"][-1]["status"] == "running":
            row = report["cases"][-1]
            row.update(
                status="interrupted", completion_calls=len(calls) - row["actual_call_start_index"]
            )
        finalization_error = True
    except Exception as error:
        report["status"] = "partial" if calls else "failed"
        report["error_type"] = type(error).__name__
        if report["cases"] and report["cases"][-1]["status"] == "running":
            row = report["cases"][-1]
            row.update(
                status="failed", completion_calls=len(calls) - row["actual_call_start_index"]
            )
    finally:
        report["finished_at"] = datetime.now(UTC).isoformat()
        try:
            report["final_report_persisted"] = True
            _write_report(output, report)
        except Exception as error:
            report["status"] = "partial" if calls else "failed"
            report["persistence_error_type"] = type(error).__name__
            report["final_report_persisted"] = False
            finalization_error = True
        try:
            await provider.aclose()
        except Exception as error:
            report["status"] = "partial" if calls else "failed"
            report["cleanup_error_type"] = type(error).__name__
            finalization_error = True
            try:
                report["final_report_persisted"] = True
                _write_report(output, report)
            except Exception as persistence_error:
                report["persistence_error_type"] = type(persistence_error).__name__
                report["final_report_persisted"] = False
    if cancellation is not None:
        raise AuditCancelled(cancellation, report) from None
    if finalization_error:
        raise AuditExecutionError(report) from None
    return report


async def _run(
    suite: GroundingSuite,
    output: Path,
    *,
    live: bool,
    env_file: Path,
    reviewer_type: type[FactGroundingReviewer] = FactGroundingReviewer,
) -> dict[str, Any]:
    # Validate input and reserve a fresh output before reading credentials or creating transport.
    await asyncio.to_thread(output.mkdir, parents=True, exist_ok=False)
    calls: list[dict[str, Any]] = []
    if live:
        from dotenv import load_dotenv

        try:
            load_dotenv(env_file, override=False)
            configured = AIConfig.from_env()
            if configured.mode != "live" or not configured.llm.configured:
                raise ValueError("Explicit live LLM configuration is required.")
        except (ValueError, OSError):
            report = validation_report(suite)
            report.update(status="not_run", mode="live", reason="显式真实模型配置无效。")
            _write_report(output, report)
            raise
        config = replace(configured.llm, max_attempts=1, max_concurrency=1)
        inner: httpx.AsyncBaseTransport = httpx.AsyncHTTPTransport()
    else:
        config = ProviderConfig(
            api_key="fixture-key",
            base_url="https://fixture.invalid/v1",
            model="fixture-grounding",
            max_attempts=1,
            max_context_bytes=2_000_000,
            max_tokens_per_window=100_000_000,
        )
        inner = httpx.MockTransport(_fixture_response)
    safe = {
        key: getattr(config, key)
        for key in (
            "model",
            "timeout_seconds",
            "max_attempts",
            "max_concurrency",
            "max_queue_size",
            "max_context_bytes",
            "max_output_tokens",
            "default_output_tokens",
            "output_token_parameter",
            "max_requests_per_window",
            "max_tokens_per_window",
            "quota_window_seconds",
            "grounding_reasoning_effort",
        )
    }
    recorded_transport = RecordedTransport(inner, calls)
    provider = LLMProvider(config, transport=recorded_transport)
    return await evaluate_suite(
        suite,
        output,
        provider,
        calls,
        mode="live" if live else "fixture",
        config_record=safe,
        transport=recorded_transport,
        reviewer_type=reviewer_type,
    )


def main() -> int:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description="冻结理由的事实依据核对；默认只验证输入。")
    parser.add_argument(
        "--corpus", type=Path, default=root / "fixtures/evaluation/grounding-audit-cases.json"
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--live", action="store_true", help="显式启用真实审校，每case最多1请求。")
    mode.add_argument("--fixture", action="store_true", help="正式适配器MockTransport机制检查。")
    parser.add_argument("--env-file", type=Path, default=root / ".env")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    try:
        suite = load_suite(args.corpus)
        if args.live or args.fixture:
            output = args.output or root / "artifacts/runtime/grounding-audit" / (
                datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ") + "-" + uuid4().hex[:8]
            )
            report = asyncio.run(_run(suite, output, live=args.live, env_file=args.env_file))
        else:
            report = validation_report(suite)
    except (AuditExecutionError, AuditCancelled) as interrupted:
        report = interrupted.report
    except Exception:
        print(
            json.dumps({"status": "not_run", "reason": "冻结输入或参数无效。"}, ensure_ascii=False)
        )
        return 2
    summary = {
        key: report[key]
        for key in ("status", "mode", "semantic_quality_status", "provider_requests")
    }
    if "final_report_persisted" in report:
        summary["final_report_persisted"] = report["final_report_persisted"]
    print(json.dumps(summary, ensure_ascii=False))
    return 0 if report["status"] in {"completed", "inputs_validated"} else 1


if __name__ == "__main__":
    raise SystemExit(main())
