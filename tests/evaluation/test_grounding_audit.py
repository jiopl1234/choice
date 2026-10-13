"""Mechanism and provenance checks; fixture verdicts do not test semantic accuracy."""

import asyncio
import json
import tempfile
from collections.abc import AsyncIterator, Iterator, Mapping
from contextlib import contextmanager
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from choice.ai.config import AIConfig, ProviderConfig
from choice.ai.llm import LLMProvider
from choice.ai.types import ModelCallCancelled, ModelResult
from choice.grounding import FactGroundingReviewer, GroundingDraft, GroundingVerdict
from choice.grounding_wire import encode_grounding
from choice.score_explanation import SourceBoundScorer

from tools import grounding_audit as audit

CORPUS = Path(__file__).resolve().parents[2] / "fixtures/evaluation/grounding-audit-cases.json"


def altered_suite(tmp_path: Path, data: dict[str, Any]) -> Path:
    path = tmp_path / "suite.json"
    path.write_text(json.dumps(data, ensure_ascii=False, allow_nan=False), encoding="utf-8")
    return path


def test_suite_preserves_full_inputs_and_balanced_controls() -> None:
    suite = audit.load_suite(CORPUS)
    assert len(suite.cases) == 16
    assert sum(c["expected"]["allowed_verdicts"] == ["grounded"] for c in suite.cases) == 8
    assert sum(c["expected"]["allowed_verdicts"] == ["unsupported"] for c in suite.cases) == 6
    assert (
        sum(c["expected"]["allowed_verdicts"] == ["grounded", "uncertain"] for c in suite.cases)
        == 2
    )
    for pair in {c["pair_id"] for c in suite.cases if c["pair_id"]}:
        controls = [c for c in suite.cases if c["pair_id"] == pair]
        assert len(controls) == 2
        assert controls[0]["source_input_id"] == controls[1]["source_input_id"]
    for source_id in ("twenty-declared-fv12", "twenty-reverse-fv24"):
        batch = suite.batches[source_id]
        assert len(batch.members) == len(batch.scoring_npc_ids) == 20
        helps = [e for e in batch.evidence if "完成过约好的收桌轮值" in e.text]
        assert len(helps) == 4
        assert all("连续两次没有来" in e.text for e in helps)
        assert any(not e.public for e in batch.evidence)
        assert any(e.public for e in batch.evidence)


@pytest.mark.parametrize(
    "damage", ["member", "hash", "score", "coverage", "draft_m", "span", "pointer"]
)
def test_malformed_or_changed_inputs_are_rejected(tmp_path: Path, damage: str) -> None:
    data = deepcopy(audit.load_suite(CORPUS).data)
    source = data["sources"][0]
    case = data["cases"][0]
    if damage == "member":
        source["canonical_input"]["members"].pop()
        source["canonical_input_sha256"] = audit.object_hash(source["canonical_input"])
    elif damage == "hash":
        source["canonical_input"]["evidence"][0]["text"] = "changed"
    elif damage == "score":
        source["historical_judgment"]["value"] = True
    elif damage == "coverage":
        case["draft"]["covered_npc_ids"].pop()
    elif damage == "draft_m":
        case["draft"]["value"] = 100
    elif damage == "span":
        case["expected"]["claims"][0]["reason_excerpt"] = "not present"
    else:
        case["expected"]["claims"][0]["evidence"][0]["json_pointer"] = "/members/999/name"
    with pytest.raises(ValueError):
        audit.load_suite(altered_suite(tmp_path, data))


def test_duplicate_json_keys_and_nonfinite_json_are_rejected(tmp_path: Path) -> None:
    path = tmp_path / "bad.json"
    for text in ('{"sources": [], "sources": []}', '{"sources": NaN}'):
        path.write_text(text, encoding="utf-8")
        with pytest.raises(ValueError):
            audit.load_suite(path)


def test_default_validation_never_reads_config_or_creates_provider(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Default validation must not read credentials or create a provider.")

    monkeypatch.setattr(AIConfig, "from_env", forbidden)
    monkeypatch.setattr(LLMProvider, "__init__", forbidden)
    monkeypatch.setattr("dotenv.load_dotenv", forbidden)
    monkeypatch.setattr("sys.argv", ["grounding_audit.py", "--corpus", str(CORPUS)])
    assert audit.main() == 0
    report = json.loads(capsys.readouterr().out)
    assert report["mode"] == "validation_only"
    assert report["semantic_quality_status"] == "not_run"
    assert report["provider_requests"] == 0


async def test_fixture_records_actual_prompts_without_scores_or_quality_claims(
    tmp_path: Path,
) -> None:
    suite = audit.load_suite(CORPUS)
    report = await audit._run(suite, tmp_path / "fixture", live=False, env_file=tmp_path / ".env")
    assert report["status"] == "completed"
    assert report["semantic_quality_status"] == "not_run"
    assert report["semantic_quality_passed"] is None
    assert report["provider_requests"] == 0
    assert report["usage"]["origin"] == "synthetic_fixture"
    assert report["usage"]["requests"] == 16
    assert len(report["actual_calls"]) == 16
    assert all(c["completion_calls"] == 1 for c in report["cases"])
    assert all(c["expectation_match"] is None for c in report["cases"])
    for case, call in zip(suite.cases, report["actual_calls"], strict=True):
        source = suite.sources[case["source_input_id"]]
        assert call["state"]["canonical_input"] == source["canonical_input"]
        assert call["state"]["draft"] == case["draft"]
        assert set(call["state"]["draft"]) == {"reason", "evidence_ids", "covered_npc_ids"}
        assert "historical_judgment" not in call["state"]
        assert "expected" not in call["state"]
        request = call["transport_request"]
        assert request["all_body_fields_captured"]
        assert request["headers_and_endpoint_recorded"] is False
        body = request["captured_body"]
        sent = json.loads(body["messages"][1]["content"])
        assert encode_grounding(call["state"]).restore_state(sent) == call["state"]
        assert sent["draft"]["reason"] == call["state"]["draft"]["reason"]
    encoded = json.dumps(report, ensure_ascii=False)
    assert "fixture-key" not in encoded
    assert "fixture.invalid" not in encoded
    assert "Authorization" not in encoded


@pytest.mark.parametrize("extra_unrecognized_field", [False, True])
async def test_recorder_keeps_zero_temperature_without_capturing_unrecognized_fields(
    extra_unrecognized_field: bool,
) -> None:
    body: dict[str, Any] = {"model": "fixture", "messages": [], "temperature": 0}
    if extra_unrecognized_field:
        body["private_extension"] = "unrecognized-sensitive-field"
    calls: list[dict[str, Any]] = [{}]
    sent = []

    def respond(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return httpx.Response(200, json={"choices": []})

    transport = audit.RecordedTransport(httpx.MockTransport(respond), calls)
    async with httpx.AsyncClient(transport=transport) as client:
        await client.post(
            "https://fixture.invalid/v1/chat/completions",
            headers={"Authorization": "Bearer fixture-key"},
            json=body,
        )
    assert sent == [body]
    recorded = calls[0]["transport_request"]
    assert recorded["captured_body"]["temperature"] == 0
    assert recorded["all_body_fields_captured"] is (not extra_unrecognized_field)
    assert recorded["headers_and_endpoint_recorded"] is False
    encoded = json.dumps(calls)
    for private in ("unrecognized-sensitive-field", "fixture-key", "fixture.invalid"):
        assert private not in encoded


async def test_recorder_preserves_source_bound_mapping_at_the_model_boundary() -> None:
    suite = audit.load_suite(CORPUS)
    canonical = next(iter(suite.sources.values()))["canonical_input"]
    calls: list[dict[str, Any]] = []
    checkpoints: list[str] = []
    sent: list[dict[str, Any]] = []

    def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        state = json.loads(body["messages"][1]["content"])
        sent.append(state)
        wire = state["canonical_input"]
        payload = {
            "value": 56.25,
            "assessments": [
                {
                    "dimension": dimension,
                    "evaluation": "unknown",
                    "npc_ids": wire["scoring_npc_ids"],
                    "evidence_ids": [wire["evidence"][0]["id"]],
                }
                for dimension in ("friendliness", "trust", "cooperation")
            ],
            "covered_npc_ids": wire["scoring_npc_ids"],
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
                "usage": {"prompt_tokens": 13, "completion_tokens": 7, "total_tokens": 20},
            },
        )

    provider = LLMProvider(
        ProviderConfig(
            api_key="fixture-key",
            base_url="https://fixture.invalid/v1",
            model="fixture",
            max_context_bytes=2_000_000,
        ),
        transport=audit.RecordedTransport(httpx.MockTransport(respond), calls),
    )
    recorded = audit.RecordedCompletion(
        provider, calls, lambda: checkpoints.append(json.dumps(calls, ensure_ascii=False))
    )
    try:
        result = await SourceBoundScorer(recorded).evaluate(canonical)
    finally:
        await recorded.aclose()
    assert result.ok and result.payload is not None
    assert result.payload.value == 56.25
    assert result.payload.view("full")["member_contexts"] == canonical["members"]
    assert result.usage.requests == 1 and result.usage.total_tokens == 20
    assert len(calls) == len(sent) == 1
    assert calls[0]["state"] == sent[0]
    assert calls[0]["state_sha256"] == audit.object_hash(sent[0])
    assert json.loads(checkpoints[-1])[0]["state"] == sent[0]


async def test_valid_unsupported_is_kept_as_a_verdict_and_429_is_not_retried(
    tmp_path: Path,
) -> None:
    suite = audit.load_suite(CORPUS)
    limited = audit.GroundingSuite(
        suite.sha256, suite.data, suite.sources, suite.batches, suite.cases[:2]
    )
    sent = 0

    def respond(request: httpx.Request) -> httpx.Response:
        nonlocal sent
        sent += 1
        if sent == 2:
            return httpx.Response(429, text="raw provider diagnostics must not be recorded")
        response = audit._fixture_response(request)
        decoded = response.json()
        payload = json.loads(decoded["choices"][0]["message"]["content"])
        payload["verdict"] = "unsupported"
        payload["checks"][0]["status"] = "unsupported"
        decoded["choices"][0]["message"]["content"] = json.dumps(payload)
        return httpx.Response(200, json=decoded)

    calls: list[dict[str, Any]] = []
    provider = LLMProvider(
        ProviderConfig(
            api_key="test-key",
            base_url="https://test.invalid/v1",
            model="fixture",
            max_attempts=3,
            max_context_bytes=2_000_000,
        ),
        transport=audit.RecordedTransport(httpx.MockTransport(respond), calls),
    )
    output = tmp_path / "result"
    output.mkdir()
    report = await audit.evaluate_suite(limited, output, provider, calls, mode="fixture")
    assert sent == 2
    assert report["cases"][0]["status"] == "returned"
    assert report["cases"][0]["result"]["payload"]["verdict"] == "unsupported"
    failure = report["cases"][1]["result"]["failure"]
    assert failure["code"] == "rate_limit"
    assert failure["attempts"] == 1
    assert report["usage"]["requests"] == 2
    assert report["usage"]["unknown_usage_requests"] == 1
    assert "raw provider diagnostics" not in json.dumps(report)
    assert "message" not in failure


@pytest.mark.parametrize(
    "fault", ["length", "invalid_json", "schema", "unknown_finish", "oversize", "nested_content"]
)
async def test_wire_diagnostics_keep_effort_and_failure_shape_without_remote_text(
    tmp_path: Path, fault: str
) -> None:
    suite = audit.load_suite(CORPUS)
    limited = audit.GroundingSuite(
        suite.sha256, suite.data, suite.sources, suite.batches, suite.cases[:1]
    )
    secret = "remote-sensitive-diagnostic"

    def respond(request: httpx.Request) -> httpx.Response:
        decoded = audit._fixture_response(request).json()
        choice = decoded["choices"][0]
        choice["message"]["reasoning_content"] = secret
        if fault == "length":
            choice["finish_reason"] = "length"
            choice["message"]["content"] = ""
        elif fault == "invalid_json":
            choice["message"]["content"] = "{"
        elif fault == "schema":
            choice["message"]["content"] = "{}"
        elif fault == "unknown_finish":
            choice["finish_reason"] = secret
        elif fault == "nested_content":
            choice["message"]["content"] = "[" * 4000 + "0" + "]" * 4000
        else:
            choice["message"]["reasoning_content"] = secret * 100_000
        return httpx.Response(200, json=decoded)

    calls: list[dict[str, Any]] = []
    transport = audit.RecordedTransport(httpx.MockTransport(respond), calls)
    provider = LLMProvider(
        ProviderConfig(
            api_key="test-key",
            base_url="https://test.invalid/v1",
            model="fixture",
            max_attempts=1,
            max_context_bytes=2_000_000,
            grounding_reasoning_effort="none",
        ),
        transport=transport,
    )
    output = tmp_path / fault
    output.mkdir()
    report = await audit.evaluate_suite(
        limited, output, provider, calls, mode="fixture", transport=transport
    )
    assert len(calls) == report["usage"]["requests"] == 1
    if fault == "nested_content":
        result = report["cases"][0]["result"]
        assert result["usage"]["requests"] == 1
        assert result["failure"]["code"] == "invalid_response"
        assert result["accounting"]["reported_tokens"] == 18
    request = calls[0]["transport_request"]
    assert request["captured_body"]["reasoning_effort"] == "none"
    assert request["all_body_fields_captured"]
    response = calls[0]["transport_response"]
    assert response["http_status"] == 200
    assert response["body_bytes"] > 0
    if fault == "oversize":
        assert response["diagnostic_status"] == "body_too_large"
        assert response["visible_content_chars"] is None
    else:
        assert response["diagnostic_status"] == "parsed"
        assert response["reasoning_content_chars"] == len(secret)
        assert response["visible_content_type"] == "string"
        assert response["finish_reason"] == (
            "length" if fault == "length" else "other" if fault == "unknown_finish" else "stop"
        )
        assert response["visible_content_json_valid"] is (fault in {"schema", "unknown_finish"})
        assert response["grounding_schema_valid"] is (fault == "unknown_finish")
    encoded = json.dumps(report, ensure_ascii=False)
    assert secret not in encoded and "test-key" not in encoded and "test.invalid" not in encoded


@pytest.mark.parametrize(
    "role", ["goodwill_judge:source_balance", "goodwill_grounding:polarity_batch_probe"]
)
@pytest.mark.parametrize("fault", ["length", "invalid_json", "schema", "valid"])
async def test_source_diagnostics_distinguish_truncation_json_and_requested_schema(role, fault):
    hidden = "private-provider-reasoning-must-not-be-saved"

    def respond(request):
        content = {
            "length": "",
            "invalid_json": "{",
            "schema": '{"ok":"wrong"}',
            "valid": '{"ok":true}',
        }[fault]
        return httpx.Response(
            200,
            json={
                "usage": {"prompt_tokens": 30, "completion_tokens": 20, "total_tokens": 50},
                "choices": [
                    {
                        "finish_reason": "length" if fault == "length" else "stop",
                        "message": {"content": content, "reasoning_content": hidden},
                    }
                ],
            },
        )

    calls = []
    recorder = audit.RecordedCompletion(
        LLMProvider(
            ProviderConfig("fixture-key", "https://fixture.invalid/v1", "fixture"),
            transport=audit.RecordedTransport(httpx.MockTransport(respond), calls),
        ),
        calls,
        lambda: None,
    )
    try:
        result = await recorder.complete(
            role,
            {},
            "Only JSON.",
            {
                "type": "object",
                "required": ["ok"],
                "additionalProperties": False,
                "properties": {"ok": {"type": "boolean"}},
            },
        )
    finally:
        await recorder.aclose()
    assert result.ok is (fault == "valid")
    assert result.usage.requests == 1 and result.usage.total_tokens == 50
    response = calls[0]["transport_response"]
    assert response["finish_reason"] == ("length" if fault == "length" else "stop")
    assert response["visible_content_json_valid"] is (fault in {"schema", "valid"})
    assert response["requested_schema_valid"] is (
        None if fault in {"length", "invalid_json"} else fault == "valid"
    )
    assert response["reasoning_content_chars"] == len(hidden)
    assert hidden not in json.dumps(calls)


@pytest.mark.parametrize("fault", ["read_error", "decoding_error", "cancelled"])
async def test_response_read_failure_or_cancellation_closes_stream_and_keeps_provider_result(
    fault: str,
) -> None:
    results: list[ModelResult[dict[str, Any]]] = []
    for recorded in (False, True):

        class BrokenStream(httpx.AsyncByteStream):
            closed = False

            async def __aiter__(self) -> AsyncIterator[bytes]:
                yield b"not-gzip" if fault == "decoding_error" else b"{"
                if fault == "cancelled":
                    raise asyncio.CancelledError
                raise httpx.ReadError("remote text must not escape")

            async def aclose(self) -> None:
                self.closed = True

        stream = BrokenStream()

        def respond(request: httpx.Request, stream: BrokenStream = stream) -> httpx.Response:
            headers = {"content-encoding": "gzip"} if fault == "decoding_error" else {}
            return httpx.Response(200, headers=headers, stream=stream)

        transport: httpx.AsyncBaseTransport = httpx.MockTransport(respond)
        if recorded:
            transport = audit.RecordedTransport(transport, [{}])
        provider = LLMProvider(
            ProviderConfig(
                api_key="test-key",
                base_url="https://test.invalid/v1",
                model="fixture",
                max_attempts=1,
            ),
            transport=transport,
        )
        try:
            result = await provider.complete(
                "goodwill_grounding",
                {},
                "shape check",
                {
                    "type": "object",
                    "properties": {"ok": {"type": "boolean"}},
                    "required": ["ok"],
                    "additionalProperties": False,
                },
            )
        except ModelCallCancelled as cancelled:
            assert fault == "cancelled"
            result = cancelled.result
        finally:
            await provider.aclose()
        assert stream.closed
        assert result.usage.requests == 1
        assert result.accounting.unknown_usage_requests == 1
        results.append(result)
    assert results[0].failure == results[1].failure
    assert results[0].usage == results[1].usage
    assert results[0].accounting == results[1].accounting


@pytest.mark.parametrize(
    "fault", ["none", "quote_gap", "unknown_id", "missing_member", "path", "verdict", "duplicate"]
)
async def test_contract_diagnostics_locate_invalid_response_without_repair_or_prose(
    tmp_path: Path, fault: str
) -> None:
    suite = audit.load_suite(CORPUS)
    limited = audit.GroundingSuite(
        suite.sha256, suite.data, suite.sources, suite.batches, suite.cases[:1]
    )
    remote_text = "untrusted response text must not become a diagnostic label"

    def respond(request: httpx.Request) -> httpx.Response:
        decoded = audit._fixture_response(request).json()
        message = decoded["choices"][0]["message"]
        payload = json.loads(message["content"])
        payload["reason"] = remote_text
        if fault == "quote_gap":
            payload["checks"][0]["quote"] = payload["checks"][0]["quote"][:-1]
        elif fault == "unknown_id":
            payload["evidence_ids"] = [remote_text]
        elif fault == "missing_member":
            payload["covered_npc_ids"] = payload["covered_npc_ids"][:-1]
        elif fault == "path":
            payload["checks"][0]["evidence_paths"] = ["/evidence/9999/text"]
        elif fault == "verdict":
            payload["checks"][0]["status"] = "unsupported"
        elif fault == "duplicate":
            payload["checks"][0]["evidence_paths"] *= 2
        message["content"] = json.dumps(payload)
        return httpx.Response(200, json=decoded)

    calls: list[dict[str, Any]] = []
    transport = audit.RecordedTransport(httpx.MockTransport(respond), calls)
    provider = LLMProvider(
        ProviderConfig("test-key", "https://test.invalid/v1", "fixture", max_attempts=1),
        transport=transport,
    )
    output = tmp_path / fault
    output.mkdir()
    report = await audit.evaluate_suite(
        limited, output, provider, calls, mode="fixture", transport=transport
    )
    assert report["usage"]["requests"] == 1
    assert report["usage"]["reported_token_subtotal"] == 18
    metadata = calls[0]["transport_response"]["grounding_contract"]
    assert metadata["status"] == "checked"
    assert metadata["draft_coverage_complete"] is (fault != "quote_gap")
    assert metadata["typed_ids_eligible"] is (fault != "unknown_id")
    assert metadata["member_coverage_complete"] is (fault != "missing_member")
    assert metadata["checks_verdict_consistent"] is (fault != "verdict")
    assert metadata["reference_lists_unique"] is (fault != "duplicate")
    assert metadata["paths_resolve"] is (None if fault == "unknown_id" else fault != "path")
    assert remote_text not in json.dumps(metadata)
    result = report["cases"][0]["result"]
    if fault == "none":
        assert result["failure"] is None
    else:
        assert result["payload"] is None
        assert result["failure"]["code"] == "invalid_response"


async def test_existing_output_is_preserved_before_config_access(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    output = tmp_path / "existing"
    output.mkdir()
    report_path = output / "report.json"
    report_path.write_text("frozen", encoding="utf-8")

    def forbidden(*args: Any, **kwargs: Any) -> None:
        raise AssertionError("Existing outputs must fail before any live config access.")

    monkeypatch.setattr(AIConfig, "from_env", forbidden)
    monkeypatch.setattr("dotenv.load_dotenv", forbidden)
    with pytest.raises(FileExistsError):
        await audit._run(audit.load_suite(CORPUS), output, live=True, env_file=tmp_path / ".env")
    assert report_path.read_text(encoding="utf-8") == "frozen"


async def test_inflight_prompt_is_durable_and_cancelled_usage_remains_unknown(
    tmp_path: Path,
) -> None:
    suite = audit.load_suite(CORPUS)
    limited = audit.GroundingSuite(
        suite.sha256, suite.data, suite.sources, suite.batches, suite.cases[:1]
    )
    output = tmp_path / "cancelled"
    output.mkdir()

    async def cancel_after_dispatch(request: httpx.Request) -> httpx.Response:
        persisted = json.loads((output / "report.json").read_text(encoding="utf-8"))
        assert persisted["cases"][0]["status"] == "running"
        assert persisted["actual_calls"][0]["transport_request"]["captured_body"]["messages"]
        assert persisted["usage"]["requests"] == 1
        assert persisted["usage"]["unknown_usage_requests"] == 1
        raise asyncio.CancelledError

    calls: list[dict[str, Any]] = []
    transport = audit.RecordedTransport(httpx.MockTransport(cancel_after_dispatch), calls)
    provider = LLMProvider(
        ProviderConfig(api_key="test-key", base_url="https://test.invalid/v1", model="fixture"),
        transport=transport,
    )
    with pytest.raises(ModelCallCancelled):
        await audit.evaluate_suite(
            limited, output, provider, calls, mode="fixture", transport=transport
        )
    persisted = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert persisted["status"] == "cancelled"
    assert persisted["cases"][0]["result"]["failure"]["code"] == "cancelled"
    assert persisted["usage"]["requests"] == 1
    assert persisted["usage"]["unknown_usage_requests"] == 1
    assert persisted["usage"]["reported_token_subtotal"] == 0
    assert persisted["usage"]["unaccounted_transport_attempts"] == 0


@pytest.mark.parametrize("failure_point", ["partial_write", "replace"])
def test_atomic_report_keeps_previous_call_evidence_on_write_failure(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, failure_point: str
) -> None:
    old = {
        "status": "running",
        "mode": "live",
        "actual_calls": [
            {
                "result": {
                    "usage": {"requests": 1},
                    "accounting": {"reported_tokens": 18, "unknown_usage_requests": 0},
                }
            }
        ],
    }
    audit._write_report(tmp_path, old)
    original = (tmp_path / "report.json").read_bytes()
    if failure_point == "replace":

        def broken_replace(path: Path, target: Any) -> Path:
            assert path.parent == tmp_path
            assert json.loads(path.read_text(encoding="utf-8"))["status"] == "partial"
            raise OSError("raw diagnostic must not replace prior evidence")

        monkeypatch.setattr(Path, "replace", broken_replace)
    else:
        original_temporary = tempfile.NamedTemporaryFile

        @contextmanager
        def interrupted_write(*args: Any, **kwargs: Any) -> Iterator[SimpleNamespace]:
            with original_temporary(*args, **kwargs) as stream:

                def write_half(text: str) -> int:
                    stream.write(text[: len(text) // 2])
                    stream.flush()
                    raise OSError("raw diagnostic during partial temporary write")

                yield SimpleNamespace(
                    name=stream.name,
                    write=write_half,
                    flush=stream.flush,
                    fileno=stream.fileno,
                )

        monkeypatch.setattr(tempfile, "NamedTemporaryFile", interrupted_write)
    with pytest.raises(OSError):
        audit._write_report(tmp_path, {**old, "status": "partial"})
    assert (tmp_path / "report.json").read_bytes() == original
    assert json.loads(original)["usage"]["requests"] == 1
    assert not list(tmp_path.glob(".report-*.tmp"))


def test_main_reports_partial_after_midrun_exception_and_keeps_usage(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    original_review = FactGroundingReviewer.review
    attempts = 0

    async def fail_after_second_return(
        self: FactGroundingReviewer, canonical: Mapping[str, Any], draft: GroundingDraft
    ) -> ModelResult[GroundingVerdict]:
        nonlocal attempts
        attempts += 1
        result = await original_review(self, canonical, draft)
        if attempts == 2:
            raise ValueError("api_key=raw diagnostic must not be printed")
        return result

    monkeypatch.setattr(FactGroundingReviewer, "review", fail_after_second_return)
    output = tmp_path / "partial"
    monkeypatch.setattr(
        "sys.argv",
        ["grounding_audit.py", "--fixture", "--corpus", str(CORPUS), "--output", str(output)],
    )
    assert audit.main() == 1
    printed = capsys.readouterr().out
    assert json.loads(printed)["status"] == "partial"
    report = json.loads((output / "report.json").read_text(encoding="utf-8"))
    assert report["status"] == "partial"
    assert report["error_type"] == "ValueError"
    assert report["finished_at"]
    assert len(report["actual_calls"]) == 2
    assert report["usage"]["requests"] == 2
    assert report["usage"]["reported_token_subtotal"] == 36
    assert report["usage"]["unknown_usage_requests"] == 0
    assert [c["completion_calls"] for c in report["cases"]] == [1, 1]
    assert report["cases"][0]["status"] == "returned"
    assert report["cases"][1]["status"] == "failed"
    assert "raw diagnostic" not in printed + json.dumps(report)
