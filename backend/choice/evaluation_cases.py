"""Public-session replay for labelled Chinese evidence, never a second judge."""

import asyncio
import hashlib
import json
import math
import sys
from collections.abc import Mapping, Sequence
from dataclasses import asdict
from importlib.metadata import version
from pathlib import Path
from threading import Event, Lock
from time import monotonic, sleep
from typing import Any, Literal

import httpx
import httpx2
from fastapi.testclient import TestClient
from jsonschema import SchemaError
from pydantic import Field, model_validator

from choice.ai import AIConfig, AIProviders, JevDecisionProvider, LLMProvider, ProviderConfig
from choice.ai.config import GoodwillProfile
from choice.ai.types import ModelCallCancelled, ModelResult, State
from choice.app import create_app
from choice.grounding_wire import uses_grounding_wire
from choice.judge_wire import encode_goodwill, uses_goodwill_wire, wire_prompt
from choice.polarity_review import POLARITY_ROLE, FrozenPolarityInput
from choice.pricing import PriceBook, estimate_cost
from choice.score_explanation import SCORE_ROLE, FrozenScoreInput
from choice.source_balance import BALANCE_ROLE
from choice.templates import load_templates
from choice.values import ValueModel

EVALUATION_VERSION = "chinese-public-replay-10"
RUNNER_VERSION = "profile-aware-bounded-admission-drain-6"
SCRIPT_VERSION = "authored-experience-transport-2"
TOKEN = "evaluation-local-fixture-credential"
AUTH = {"Authorization": f"Bearer {TOKEN}"}
SEEDS = ("lin", "chen", "zhou")
SCORE_ROLES = {"goodwill_judge", "goodwill_grounding", SCORE_ROLE, BALANCE_ROLE, POLARITY_ROLE}
JUDGE_ROLES = SCORE_ROLES | {"detection_verifier"}


def result_record(result: ModelResult[Any]) -> dict[str, Any]:
    """Keep in-memory and saved reports identical, including tuple alias legends."""
    parsed = json.loads(json.dumps(asdict(result), ensure_ascii=False))
    assert isinstance(parsed, dict)
    if parsed.get("failure"):
        # Provider diagnostics belong to operational logs, not portable quality reports.
        parsed["failure"].pop("detail", None)
    return dict(parsed)


def portable_usage(usage: dict[str, Any]) -> dict[str, Any]:
    """The public usage ledger for a portable report, without provider diagnostics."""
    return {
        **usage,
        "calls": [
            {key: value for key, value in call.items() if key != "failure_detail"}
            for call in usage["calls"]
        ],
    }


class Annotation(ValueModel):
    relationship: str = Field(min_length=1, max_length=2000)
    detection: Literal["not_supported", "supported", "pending", "invalid", "locked", "stale"]
    basis: list[str] = Field(min_length=1, max_length=16)
    uncertainty: str = Field(min_length=1, max_length=2000)
    comparison_case: str | None = None
    relative_expectation: Literal["higher", "lower", "no_fixed_order"] = "no_fixed_order"


class SpeechLine(ValueModel):
    speaker: Literal["lin", "chen"]
    text: str = Field(min_length=1, max_length=4000)


class FixtureJudgment(ValueModel):
    initial_value: float = Field(default=55.0, ge=0, le=100)
    later_value: float = Field(default=55.0, ge=0, le=100)
    verified: bool = False
    failure: Literal["none", "verification_timeout", "invalid_reference"] = "none"
    usage_known: bool = True


class EvaluationCase(ValueModel):
    id: str = Field(pattern=r"^ZH[0-9]{2}$")
    title: str = Field(min_length=1, max_length=200)
    category: Literal[
        "neutral",
        "help",
        "exclusion",
        "pressure",
        "doubt",
        "public_organization",
        "detection",
        "updates",
    ]
    narrative: str = Field(min_length=1, max_length=4000)
    adaptation: str = Field(min_length=1, max_length=4000)
    experiences: dict[str, list[str]]
    goals: dict[str, list[str]] = Field(default_factory=dict)
    speech: list[SpeechLine] = Field(default_factory=list, max_length=2)
    reflection: dict[str, str]
    candidate_seed: Literal["lin", "chen"] | None = None
    claim: str = Field(default="", max_length=4000)
    intervention: Literal["none", "delivery", "invitation", "discussion"] = "none"
    player_text: str = Field(default="", max_length=4000)
    scenario: Literal["ordinary", "success_locked", "tie", "late"] = "ordinary"
    social_behavior: Literal["none", "invite", "invite_withdraw", "rules"] = "none"
    nearby_seeds: list[Literal["lin", "chen", "zhou"]] = ["lin", "chen"]
    annotation: Annotation
    fixture: FixtureJudgment = Field(default_factory=FixtureJudgment)

    @model_validator(mode="after")
    def complete_authorship(self) -> "EvaluationCase":
        if set(self.experiences) != set(SEEDS) or set(self.reflection) != set(SEEDS):
            raise ValueError("Each fixed NPC needs its own authored experience and reflection.")
        if any(not records or len(records) > 8 for records in self.experiences.values()):
            raise ValueError("Authored experience lists must contain 1..8 records.")
        if any(
            not text.strip() or len(text) > 4000
            for rows in self.experiences.values()
            for text in rows
        ):
            raise ValueError("Authored experiences must be meaningful and bounded.")
        if any(not text.strip() or len(text) > 4000 for text in self.reflection.values()):
            raise ValueError("Reflections must be meaningful and bounded.")
        if not set(self.goals) <= set(SEEDS) or bool(self.candidate_seed) != bool(self.claim):
            raise ValueError("Candidate and goal identities must be the actual authored NPCs.")
        if self.speech and [line.speaker for line in self.speech] != ["lin", "chen"]:
            raise ValueError(
                "The bounded public dialogue has one actual turn from each participant."
            )
        if (self.intervention != "none") != bool(self.player_text):
            raise ValueError("Actual intervention replays require an explicit player command.")
        if len(set(self.nearby_seeds)) != len(self.nearby_seeds) or not {"lin", "chen"} <= set(
            self.nearby_seeds
        ):
            raise ValueError("Dialogue participants must be nearby distinct actual NPCs.")
        if (
            self.social_behavior in {"invite", "invite_withdraw"}
            and self.intervention != "invitation"
        ):
            raise ValueError("Invitation choices require an actual public invitation.")
        if self.social_behavior == "rules" and self.intervention != "discussion":
            raise ValueError("Rule choices require an actual public discussion.")
        return self


class EvaluationCorpus(ValueModel):
    version: str = Field(min_length=1, max_length=100)
    label_version: str = Field(min_length=1, max_length=100)
    cases: list[EvaluationCase] = Field(min_length=1, max_length=200)

    @model_validator(mode="after")
    def unique_cases(self) -> "EvaluationCorpus":
        identities = [case.id for case in self.cases]
        if len(set(identities)) != len(identities):
            raise ValueError("Case identities must be unique.")
        for case in self.cases:
            if (
                case.annotation.comparison_case is not None
                and case.annotation.comparison_case not in identities
            ):
                raise ValueError("Relative labels must reference another case in this corpus.")
        return self


def load_cases(path: Path) -> EvaluationCorpus:
    return EvaluationCorpus.model_validate_json(path.read_text(encoding="utf-8"))


def fingerprint(value: Any) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True).encode()
    ).hexdigest()


class ReplayClock:
    def __init__(self) -> None:
        self.now = 0.0
        self.lock = Lock()

    def __call__(self) -> float:
        with self.lock:
            return self.now

    def advance(self, seconds: float) -> None:
        with self.lock:
            self.now += seconds


def write_template(case: EvaluationCase, path: Path, *, reverse: bool) -> None:
    """Author a legal template before admission, including honest past experiences."""
    scene = load_templates()["ordinary-afternoon"].model_dump(mode="json")
    scene.update(template_id=f"evaluation-{case.id}", title=case.title, description=case.narrative)
    scene["generation"] = None
    for npc in scene["npcs"]:
        seed = npc["id"]
        npc.update(
            x=220.0 + SEEDS.index(seed) * 5 if seed in case.nearby_seeds else 750.0,
            y=200.0,
            goals=case.goals.get(seed, ["根据自己的实际经历决定是否交流，尊重彼此边界。"]),
            traits=[],
            relations={},
            memories=[
                {
                    "id": f"{seed}-case-{index}",
                    "kind": "experience",
                    "text": text,
                    "source": seed,
                    "simulation_time_ms": 0,
                    "evidence_ids": [],
                }
                for index, text in enumerate(case.experiences[seed])
            ],
        )
    if reverse:
        scene["npcs"].reverse()
    for prop in scene["props"]:
        if prop["id"] in {"common-table", "bench"}:
            prop.update(x=220.0, y=200.0)
    scene["supply_sources"][0].update(x=120.0, y=200.0)
    if case.intervention in {"invitation", "discussion"}:
        scene["modules"].append(
            {
                "name": "social",
                "version": "1",
                "dependencies": ["movement", "facilities", "conversation", "delivery"],
            }
        )
        scene["capabilities"].extend(
            ["publish_invitation", "open_resource_discussion", "social_choice", "timed_seat"]
        )
        scene["social"] = {
            "notices": [{"source_id": "store", "facility_ids": ["common-table", "bench"]}],
            "meeting_profiles": [
                {
                    "id": "quality_meeting",
                    "facility_ids": ["common-table"],
                    "response_window_ms": 8000,
                    "activity_window_ms": 12000,
                    "required_stay_ms": 3000,
                }
            ],
            "governance": [
                {
                    "resource_id": "bench",
                    "owner_id": "lin",
                    "proposer_ids": list(SEEDS),
                    "voter_ids": list(SEEDS),
                    "user_ids": list(SEEDS),
                    "turn_options_ms": [3000, 6000],
                    "nomination_ms": 6000,
                    "voting_ms": 6000,
                    "authorization_ms": 6000,
                    "quorum": 2,
                    "approval_votes": 2,
                    "version": "1",
                }
            ],
        }
    path.write_text(json.dumps({"events": [scene]}, ensure_ascii=False), encoding="utf-8")


class ReplayBoundary:
    """Authored external replies and exact public provider calls, no world access."""

    def __init__(
        self,
        case: EvaluationCase,
        *,
        live_config: ProviderConfig | None = None,
        live_transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.case = case
        self.calls: list[dict[str, Any]] = []
        self.lock = Lock()
        self.talked = False
        self.spoken: set[str] = set()
        self.reflected: set[str] = set()
        self.started = False
        self.late_started = Event()
        self.late_release = Event()
        self.late_returned = Event()
        self.late_epoch: int | None = None
        self.reverse = False
        fixture_config = ProviderConfig(
            "evaluation-fixture-key",
            "https://evaluation.invalid/v1",
            "authored-external-response-1",
            max_attempts=1,
            max_tokens_per_window=10_000_000,
            max_requests_per_window=10000,
            max_context_bytes=1_000_000,
        )
        self.scripted = LLMProvider(fixture_config, transport=httpx.MockTransport(self.completion))
        self.live = (
            LLMProvider(live_config, transport=live_transport) if live_config is not None else None
        )
        self.live_is_real = self.live is not None and live_transport is None
        self.decision = JevDecisionProvider(
            fixture_config, transport=httpx2.MockTransport(self.decision_reply)
        )

    async def decision_reply(self, request: httpx2.Request) -> httpx2.Response:
        body = json.loads(request.content)
        state = body["state"]
        options = list(body["questions"]["decision"]["criteria"])
        seed = state["npc_id"].rsplit(":", 1)[-1]
        code = "wait"
        if self.started and self.case.speech:
            if seed == "lin" and not self.talked:
                candidate = f"talk:{state['event_id']}:chen"
                if candidate in options:
                    code = candidate
            elif seed == "chen" and seed not in self.spoken:
                code = next((option for option in options if option.startswith("reply:")), "wait")
            else:
                code = next((option for option in options if option.startswith("end:")), "wait")
        if (
            self.started
            and not self.case.speech
            and seed in {"lin", "chen"}
            and seed not in self.spoken
        ):
            target = f"use:{state['event_id']}:{'flowerbed' if seed == 'lin' else 'bench'}"
            code = target if target in options else "wait"
            if code != "wait":
                self.spoken.add(seed)
        if self.started and self.case.social_behavior != "none":
            prefixes: list[str]
            if self.case.social_behavior in {"invite", "invite_withdraw"}:
                prefixes = (
                    ["withdraw_commitment:", "promise_attendance:"]
                    if self.case.social_behavior == "invite_withdraw" and seed == "lin"
                    else ["promise_attendance:"]
                    if seed == "lin"
                    else ["decline_invitation:"]
                    if seed == "chen"
                    else []
                )
            else:
                prefixes = (
                    ["propose_rule:", "vote_rule:", "authorize_rule:"]
                    if seed == "lin"
                    else ["vote_rule:"]
                    if seed == "chen"
                    else ["oppose_rules:"]
                )
            social_code = next(
                (option for prefix in prefixes for option in options if option.startswith(prefix)),
                None,
            )
            if social_code is not None:
                code = social_code
        if code.startswith("talk:"):
            self.talked = True
        return httpx2.Response(
            200,
            json={
                "model": "authored-external-response-1",
                "usage": {"input_tokens": 10, "output_tokens": 1},
                "answers": {
                    "decision": {
                        "type": "choice",
                        "choice": code,
                        "confidence": 1.0,
                        "probabilities": {item: float(item == code) for item in options},
                    }
                },
            },
        )

    async def completion(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        output: dict[str, Any]
        if role in {"goodwill_judge", SCORE_ROLE, BALANCE_ROLE}:
            if role in {SCORE_ROLE, BALANCE_ROLE}:
                state = state["canonical_input"]
            if self.case.scenario == "late" and self.started and self.late_epoch is None:
                self.late_epoch = state["epoch"]
                self.late_started.set()
                gate_deadline = monotonic() + 2
                while not self.late_release.is_set() and monotonic() < gate_deadline:
                    try:
                        await asyncio.sleep(0.002)
                    except asyncio.CancelledError:
                        # Deliberately model a remote response that ignores cancellation.
                        continue
                self.late_returned.set()
            if self.case.scenario == "tie" and self.started and self.reverse:
                await asyncio.sleep(0.04)
            memories = [memory for member in state["members"] for memory in member["memories"]]
            later = any(
                self.case.reflection[seed] in memory["text"]
                for memory in memories
                for seed in SEEDS
            )
            output = {
                "value": self.case.fixture.later_value
                if later
                else self.case.fixture.initial_value,
                "reason": "固定响应验证：只依据实际传入材料，不证明模型中文质量。",
                "evidence_ids": [memories[0]["id"]],
                "covered_npc_ids": state["scoring_npc_ids"],
            }
            if self.case.scenario == "late" and state["epoch"] == self.late_epoch:
                output["value"] = 95.0
            if role in {SCORE_ROLE, BALANCE_ROLE}:
                output = {
                    "value": output["value"],
                    "assessments": [
                        {
                            "dimension": dimension,
                            "evaluation": "unknown",
                            "npc_ids": state["scoring_npc_ids"],
                            "evidence_ids": [memories[0]["id"]],
                        }
                        for dimension in ("friendliness", "trust", "cooperation")
                    ],
                    "covered_npc_ids": state["scoring_npc_ids"],
                }
                if role == BALANCE_ROLE:
                    for assessment in output["assessments"]:
                        assessment["evaluation"] = "positive"
                        assessment["positive_source_refs"] = assessment.pop("evidence_ids")
                        assessment["negative_source_refs"] = []
                        assessment["context_source_refs"] = []
        elif role == POLARITY_ROLE:
            output = {
                "checks": {
                    question["id"]: {
                        "status": "supported",
                        "basis_kind": "direct_relationship_action",
                        "basis_refs": question["claim"]["selected_source_refs"],
                    }
                    for question in state["questions"]
                }
            }
        elif role == "goodwill_grounding":
            canonical = state["canonical_input"]
            output = {
                "verdict": "grounded",
                "reason": "固定核对回复只验证管线，不证明语义正确。",
                "evidence_ids": [canonical["evidence"][0]["id"]],
                "covered_npc_ids": canonical["scoring_npc_ids"],
                "evidence_paths": [],
                "checks": [
                    {
                        "quote": state["draft"]["reason"],
                        "evidence_paths": ["/evidence/0"],
                        "basis": "固定核对回复：只验证回放管线，不代表真实语义依据。",
                        "status": "supported",
                    }
                ],
            }
        elif role == "detection_verifier":
            if self.case.scenario == "tie" and not self.reverse:
                await asyncio.sleep(0.04)
            if self.case.fixture.failure == "verification_timeout":
                raise httpx.ReadTimeout("Offline authored verification timeout", request=request)
            output = {
                "verified": self.case.fixture.verified,
                "reason": "固定响应核验；人工标注与真实模型结果须另行比较。",
                "evidence_ids": state["candidate"]["evidence_ids"],
            }
        elif role == "administrator":
            identity = state["request"]["event_id"]
            step: dict[str, Any]
            if self.case.intervention == "delivery":
                step = {
                    "kind": "delivery",
                    "source_id": f"{identity}:store",
                    "destination_id": f"{identity}:common-table",
                    "item_kind": "tea",
                    "quantity": 2,
                }
            elif self.case.intervention == "invitation":
                step = {
                    "kind": "publish_invitation",
                    "source_id": f"{identity}:store",
                    "facility_id": f"{identity}:common-table",
                    "audience_ids": [f"{identity}:{seed}" for seed in SEEDS],
                    "title": "公开邀请，参加与拒绝均自主",
                    "topic": self.case.player_text,
                    "profile_id": "quality_meeting",
                }
            else:
                step = {
                    "kind": "open_resource_discussion",
                    "source_id": f"{identity}:store",
                    "resource_id": f"{identity}:bench",
                    "topic": self.case.player_text,
                    "governance_version": "1",
                }
            output = {
                "status": "accepted",
                "reason": "使用已声明的公开能力。",
                "alternative": "",
                "steps": [step],
            }
        else:
            seed = state["npc_id"].rsplit(":", 1)[-1]
            if role == "npc_dialogue":
                line = next(item for item in self.case.speech if item.speaker == seed)
                output = {"text": line.text}
                self.spoken.add(seed)
            elif role == "npc_reflection":
                original = [
                    item
                    for item in state["self"]["memories"]
                    if ":case-" in item["id"] or "-case-" in item["id"]
                ]
                evidence = [original[0]["id"]] if original else [state["observations"][0]["id"]]
                candidate = (
                    self.started
                    and self.case.candidate_seed == seed
                    and not any(
                        memory["text"] == self.case.claim for memory in state["self"]["memories"]
                    )
                    and not (
                        self.case.fixture.failure == "invalid_reference" and seed in self.reflected
                    )
                )
                if candidate and self.case.fixture.failure == "invalid_reference":
                    evidence = ["unrelated-event:unavailable-memory"]
                output = {
                    "memory": {
                        "kind": "inference",
                        "text": self.case.reflection[seed],
                        "evidence_ids": evidence,
                    },
                    "relation_updates": [],
                    "detection": {
                        "explicit": candidate,
                        "claim": self.case.claim if candidate else "",
                        "evidence_ids": evidence if candidate else [],
                    },
                }
                if candidate:
                    self.reflected.add(seed)
            else:
                return httpx.Response(503)
        response: dict[str, Any] = {
            "model": "authored-external-response-1",
            "choices": [
                {
                    "finish_reason": "stop",
                    "message": {"content": json.dumps(output, ensure_ascii=False)},
                }
            ],
        }
        if self.case.fixture.usage_known:
            response["usage"] = {"total_tokens": 30}
        return httpx.Response(200, json=response)

    async def choose(self, state: State, question: str, options: Sequence[str]) -> ModelResult[str]:
        record: dict[str, Any] = {
            "role": "npc_decision",
            "input": state,
            "question": question,
            "options": list(options),
            "prompt_hash": fingerprint(question),
            "usage_origin": "scripted_fixture",
            "cost_status": "unknown",
        }
        with self.lock:
            self.calls.append(record)
        started = monotonic()
        result = await self.decision.choose(state, question, options)
        record.update(
            result_record(result),
            output=result.payload,
            status="returned",
            elapsed_seconds=monotonic() - started,
            returned_at_monotonic_seconds=monotonic(),
        )
        return result

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        record: dict[str, Any] = {
            "role": role,
            "input": state.audit_input()
            if isinstance(state, (FrozenScoreInput, FrozenPolarityInput))
            else state,
            "input_representation": "canonical_source_questions"
            if isinstance(state, FrozenPolarityInput)
            else "canonical_from_frozen_score_input"
            if isinstance(state, FrozenScoreInput)
            else "canonical_provider_argument",
            "instructions": instructions,
            "instructions_representation": "canonical_provider_argument",
            "prompt_hash": fingerprint(instructions),
            "schema": schema,
            "schema_hash": fingerprint(schema),
            "cost_status": "unknown",
            "usage_origin": ("reported_provider" if self.live_is_real else "test_transport_fixture")
            if self.live is not None and role in JUDGE_ROLES
            else "scripted_fixture",
        }
        with self.lock:
            self.calls.append(record)
        provider = self.live if self.live is not None and role in JUDGE_ROLES else self.scripted
        if isinstance(state, FrozenPolarityInput):
            record["polarity_wire"] = {
                "alias_to_id": dict(state.reference_legend),
                "canonical_sha256": fingerprint(state.audit_input()),
                "wire_sha256": fingerprint(dict(state)),
                "input": dict(state),
                "status": "prepared_representation_not_transport_confirmation",
            }
        if isinstance(state, FrozenScoreInput):
            record["score_wire"] = {
                "alias_to_id": dict(state.reference_legend),
                "canonical_sha256": fingerprint(state.audit_input()),
                "wire_sha256": fingerprint(dict(state)),
                "input_reconstruction": "canonical_input: encode_goodwill(input).wire_json",
                "status": "prepared_representation_not_transport_confirmation",
            }
        if (
            isinstance(provider, LLMProvider)
            and uses_goodwill_wire(role, state)
            and isinstance(state, Mapping)
        ):
            try:
                wire = encode_goodwill(state)
                record["wire"] = {
                    **wire.audit_manifest(),
                    "instructions": wire_prompt(instructions),
                    "prompt_hash": fingerprint(wire_prompt(instructions)),
                    "input_reconstruction": "encode_goodwill(input).wire_json",
                    "status": "prepared_representation_not_transport_confirmation",
                }
                record["wire_audit_status"] = "prepared"
            except (ValueError, TypeError, KeyError, RecursionError, OverflowError):
                # Audit reconstruction cannot preempt the adapter's budget,
                # credential checks or typed result, even for oversized inputs.
                record["wire_audit_status"] = "unavailable"
        if isinstance(provider, LLMProvider) and uses_grounding_wire(role, state):
            try:
                prepared = provider.prepare_completion(role, state, instructions, schema)
                record["grounding_wire"] = {
                    **prepared.audit_manifest(),
                    "input_reconstruction": "encode_grounding(input).wire_json",
                    "status": "prepared_representation_not_transport_confirmation",
                }
                record["grounding_wire_audit_status"] = "prepared"
            except (ValueError, TypeError, KeyError, SchemaError, RecursionError, OverflowError):
                # Local preparation is an audit, never a send or an alternative
                # decision about credentials, context limits or quota admission.
                record["grounding_wire_audit_status"] = "unavailable"
        started = monotonic()
        try:
            result = await provider.complete(role, state, instructions, schema)
        except ModelCallCancelled as error:
            record["transport_status"] = (
                "transport_attempted" if error.result.usage.requests else "not_sent"
            )
            for profile in ("wire", "grounding_wire", "score_wire", "polarity_wire"):
                if profile in record:
                    record[profile].update(
                        status="transport_attempted" if error.result.usage.requests else "not_sent",
                        request_attempts=error.result.usage.requests,
                    )
            record.update(
                result_record(error.result),
                status="cancelled",
                elapsed_seconds=monotonic() - started,
            )
            raise
        record["transport_status"] = "transport_attempted" if result.usage.requests else "not_sent"
        for profile in ("wire", "grounding_wire", "score_wire", "polarity_wire"):
            if profile in record:
                record[profile].update(
                    status="transport_attempted" if result.usage.requests else "not_sent",
                    request_attempts=result.usage.requests,
                )
        record.update(
            result_record(result),
            output=result.payload,
            status="returned",
            elapsed_seconds=monotonic() - started,
            returned_at_monotonic_seconds=monotonic(),
        )
        return result

    async def aclose(self) -> None:
        try:
            await self.scripted.aclose()
        finally:
            try:
                await self.decision.aclose()
            finally:
                if self.live is not None:
                    await self.live.aclose()


class ReplayDecision:
    def __init__(self, boundary: ReplayBoundary) -> None:
        self.boundary = boundary

    async def choose(self, state: State, question: str, options: Sequence[str]) -> ModelResult[str]:
        return await self.boundary.choose(state, question, options)

    async def aclose(self) -> None:
        # The common owner closes both actual adapters exactly once.
        pass


def snapshot(client: TestClient, event_id: str) -> dict[str, Any]:
    response = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH)
    response.raise_for_status()
    value: dict[str, Any] = response.json()
    return value


def evidence_chain(snap: dict[str, Any], calls: list[dict[str, Any]]) -> dict[str, Any]:
    """Audit actually submitted provenance and individual contexts, not the labels."""
    errors: list[str] = []
    entities = {item["id"] for key in ("npcs", "props", "supply_sources") for item in snap[key]}
    facts = {fact["id"]: fact for fact in snap["facts"]}
    memories = {memory["id"]: memory for npc in snap["npcs"] for memory in npc["memories"]}
    available = entities | facts.keys() | memories.keys()
    for record in [*facts.values(), *memories.values()]:
        if record["source"] not in available or not set(record["evidence_ids"]) <= available:
            errors.append(f"Unresolved provenance: {record['id']}")
    for call in calls:
        state = call["input"]
        if call["role"].startswith("npc_"):
            own = state["npc_id"]
            if any(
                own not in fact["witnesses"]
                for fact in state["observations"]
                if "witnesses" in fact
            ):
                errors.append("NPC received an unwitnessed runtime fact.")
            if any(
                other["id"] != own
                and any(
                    memory["id"] in json.dumps(state, ensure_ascii=False)
                    for memory in other["memories"]
                )
                for other in snap["npcs"]
            ):
                errors.append("NPC received another person's private memory ID.")
        if call["role"] in {"goodwill_judge", SCORE_ROLE, BALANCE_ROLE}:
            if set(state["scoring_npc_ids"]) != {npc["id"] for npc in snap["npcs"]}:
                errors.append("A fixed scoring member was omitted.")
        if call["role"] == "goodwill_grounding":
            canonical = state["canonical_input"]
            if set(canonical["scoring_npc_ids"]) != {npc["id"] for npc in snap["npcs"]}:
                errors.append("A factual review omitted a fixed member.")
            if "value" in state["draft"] or "m" in canonical:
                errors.append("A factual reviewer received the score.")
        if call["role"] == POLARITY_ROLE:
            canonical = state["canonical_input"]
            if set(canonical["scoring_npc_ids"]) != {npc["id"] for npc in snap["npcs"]}:
                errors.append("A source review omitted a fixed member.")
            if "value" in state or "m" in canonical or "draft" in state:
                errors.append("A source reviewer received the score.")
        if call["role"] == "detection_verifier":
            if not set(state["candidate"]["evidence_ids"]) <= {
                item["id"] for item in state["evidence"]
            }:
                errors.append("Verifier received unavailable candidate evidence.")
    return {"valid": not errors, "errors": errors, "facts": len(facts), "memories": len(memories)}


def progress_snapshot_key(current: Mapping[str, Any], checkpoints: Mapping[str, bool]) -> str:
    """Select report samples without projecting or modifying the stored snapshot."""
    return fingerprint(
        {
            **{
                field: current[field]
                for field in (
                    "epoch",
                    "fact_version",
                    "m",
                    "outcome",
                    "simulation_mode",
                    "paused",
                    "archive",
                    "outcome_reason",
                )
            },
            "interventions": [
                (row["request_id"], row["status"]) for row in current["interventions"]
            ],
            "dialogue_turn_ids": [row["id"] for row in current["dialogue_turns"]],
            "people": [(npc["id"], npc["x"], npc["y"], npc["activity"]) for npc in current["npcs"]],
            "checkpoints": dict(checkpoints),
        }
    )


def replay_case(
    case: EvaluationCase,
    directory: Path,
    *,
    reverse: bool = False,
    live_config: ProviderConfig | None = None,
    live_transport: httpx.AsyncBaseTransport | None = None,
    phase_timeout_seconds: float | None = None,
    goodwill_profile: GoodwillProfile = "grounded_text",
) -> dict[str, Any]:
    if goodwill_profile not in ("grounded_text", "source_bound", "source_reviewed"):
        raise ValueError("Unsupported goodwill profile.")
    scoring_stages = (
        [BALANCE_ROLE, POLARITY_ROLE]
        if goodwill_profile == "source_reviewed"
        else [SCORE_ROLE]
        if goodwill_profile == "source_bound"
        else ["goodwill_judge", "goodwill_grounding"]
    )
    phase_limit = 90.0 if live_config else 5.0
    if phase_timeout_seconds is not None and (
        not math.isfinite(phase_timeout_seconds) or not 0 < phase_timeout_seconds <= phase_limit
    ):
        raise ValueError("Replay phase timeout must be positive and within the default limit.")
    initial_timeout = max(60.0, 2 * live_config.timeout_seconds + 5) if live_config else 3.0
    # Both later phases may observe a sequential draft and grounding request.
    # This finite observation budget does not guarantee all world actions or a
    # technical recovery. Drain has one bounded scoring-admission observation
    # before fixing the external simulation clock for outstanding replies.
    default_phase_timeout = (
        max(phase_limit, 2 * live_config.timeout_seconds + 5) if live_config else phase_limit
    )
    phase_timeout = (
        default_phase_timeout if phase_timeout_seconds is None else phase_timeout_seconds
    )
    drain_timeout = phase_timeout
    directory.mkdir(parents=True, exist_ok=True)
    template = directory / "template.json"
    write_template(case, template, reverse=reverse)
    clock = ReplayClock()
    boundary = ReplayBoundary(case, live_config=live_config, live_transport=live_transport)
    boundary.reverse = reverse
    report: dict[str, Any] = {
        "case_id": case.id,
        "title": case.title,
        "annotation": case.annotation.model_dump(),
        "adaptation": case.adaptation,
        "status": "failed",
        "order": "reverse" if reverse else "declared",
        "goodwill_profile": goodwill_profile,
        "construction": (
            "真实裁判、脚本构造经历" if boundary.live_is_real else "裁判接口HTTP替身、脚本构造经历"
        )
        if live_config is not None
        else "离线固定响应、公开会话构造经历",
        "snapshots": [],
        "calls": boundary.calls,
        "commands": [],
        "cost_status": "unknown",
        "template_hash": fingerprint(json.loads(template.read_text(encoding="utf-8"))),
        "replay_protocol": {
            "version": RUNNER_VERSION,
            "initial_timeout_seconds": initial_timeout,
            "construction_timeout_seconds": phase_timeout,
            "drain_timeout_seconds": drain_timeout,
            "scoring_stages": scoring_stages,
            "clock_during_drain": "bounded_scoring_admission_then_fixed_external_replay_clock",
            "drain_started": False,
            "admission_limit_simulation_ms": 5000,
            "admission_advanced_simulation_ms": 0,
            "admission_status": "not_started",
            "admission_steps": [],
            "clock_frozen": False,
        },
        "snapshot_sampling": {
            "version": "observed-semantic-transitions-1",
            "selection": (
                "epoch/facts/M/outcome/mode/pause/archive/intervention-status/"
                "dialogue/positions/activity/checkpoints"
            ),
            "stored_representation": "original_complete_snapshot",
            "polled_progress_snapshots": 0,
            "retained_progress_snapshots": 0,
        },
    }
    started = monotonic()
    with TestClient(
        create_app(
            db_path=directory / "world.sqlite3",
            template_path=template,
            session_token=TOKEN,
            providers=AIProviders(
                ReplayDecision(boundary),
                boundary,
                "live" if live_config else "fixture",
                goodwill_profile,
            ),
            clock=clock,
            tick_interval_seconds=0.005,
            heartbeat_timeout_seconds=300.0,
        )
    ) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": f"evaluation-{case.id}", "request_id": "evaluation-enter"},
        )
        created.raise_for_status()
        created_payload: dict[str, Any] = created.json()
        identity = created_payload["event_id"]
        initial = snapshot(client, identity)
        report["commands"].append(
            {
                "path": "/v1/events",
                "body": {"template_id": f"evaluation-{case.id}", "request_id": "evaluation-enter"},
                "status_code": created.status_code,
                "response": created_payload,
            }
        )
        report["snapshots"].append({"stage": "admitted", "snapshot": initial})
        # Get an initial real judgment before activating scripted ordinary actions.
        deadline = monotonic() + initial_timeout
        current = initial
        while monotonic() < deadline:
            client.post("/v1/session/heartbeat", headers=AUTH).raise_for_status()
            clock.advance(0.1)
            sleep(0.01)
            current = snapshot(client, identity)
            jobs = client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
            if not current["m"]["pending"] or any(
                job["role"] == "goodwill_judge"
                and job.get("failure")
                and job["status"] in {"discarded", "failed"}
                for job in jobs
            ):
                break
        report["snapshots"].append({"stage": "initial_judgment", "snapshot": current})
        boundary.started = True
        if case.intervention != "none" and current["simulation_mode"] != "stopped":
            command: dict[str, Any] = {
                "text": case.player_text,
                "request_id": "evaluation-intervention",
            }
            response = client.post(
                f"/v1/events/{identity}/interventions", headers=AUTH, json=command
            )
            report["commands"].append(
                {
                    "path": "/interventions",
                    "body": command,
                    "status_code": response.status_code,
                    "response": response.json(),
                }
            )
        previous_progress_key: str | None = None
        late_cancelled = False
        draining = False
        admission_clock_start: float | None = None
        deadline = monotonic() + phase_timeout
        while monotonic() < deadline:
            client.post("/v1/session/heartbeat", headers=AUTH).raise_for_status()
            admission_step_ms = 0
            if not draining:
                clock.advance(0.5)
            elif not report["replay_protocol"]["clock_frozen"]:
                protocol = report["replay_protocol"]
                admission_step_ms = min(
                    500,
                    protocol["admission_limit_simulation_ms"]
                    - protocol["admission_advanced_simulation_ms"],
                )
                if admission_step_ms:
                    clock.advance(admission_step_ms / 1000)
                    assert admission_clock_start is not None
                    protocol["admission_advanced_simulation_ms"] = round(
                        (clock() - admission_clock_start) * 1000
                    )
            sleep(0.015)
            current = snapshot(client, identity)
            if admission_step_ms:
                report["replay_protocol"]["admission_steps"].append(
                    {
                        "requested_simulation_ms": admission_step_ms,
                        "advanced_total_simulation_ms": report["replay_protocol"][
                            "admission_advanced_simulation_ms"
                        ],
                        "elapsed_seconds": monotonic() - started,
                        "simulation_time_ms": current["simulation_time_ms"],
                        "epoch": current["epoch"],
                        "fact_version": current["fact_version"],
                    }
                )
                report["snapshots"].append(
                    {"stage": "scoring_admission_progress", "snapshot": current}
                )
            if (
                case.scenario == "late"
                and live_config is None
                and boundary.late_started.is_set()
                and not late_cancelled
            ):
                for paused in (True, False):
                    command = {"paused": paused, "request_id": f"evaluation-lifecycle-{paused}"}
                    response = client.post("/v1/session/pause", headers=AUTH, json=command)
                    response.raise_for_status()
                    report["commands"].append(
                        {"path": "/v1/session/pause", "body": command, "response": response.json()}
                    )
                report["superseded_epoch"] = boundary.late_epoch
                command = {
                    "request_id": "evaluation-explicit-policy",
                    "decision": "use_current_models",
                }
                response = client.post(
                    f"/v1/events/{identity}/version-policy", headers=AUTH, json=command
                )
                response.raise_for_status()
                report["commands"].append(
                    {"path": "/version-policy", "body": command, "response": response.json()}
                )
                boundary.late_release.set()
                late_cancelled = True
            archive_batch_id = (current["archive"] or {}).get("batch_id")
            usage_calls = client.get("/v1/usage", headers=AUTH).json()["calls"]
            jobs = client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
            current_grade_jobs = {
                call.get("job_id")
                for call in usage_calls
                if call["role"] in SCORE_ROLES
                and call.get("fact_version") == current["fact_version"]
                and (
                    call.get("evaluation_epoch") == current["epoch"]
                    or call.get("batch_id") == archive_batch_id
                )
            }
            current_grade_call = next(
                (
                    call
                    for call in boundary.calls
                    if call["role"] in SCORE_ROLES
                    and call["input"].get("canonical_input", call["input"])["fact_version"]
                    == current["fact_version"]
                    and (
                        call["input"].get("canonical_input", call["input"])["epoch"]
                        == current["epoch"]
                        or call["input"].get("canonical_input", call["input"])["batch_id"]
                        == archive_batch_id
                    )
                ),
                None,
            )
            current_grade_job = next(
                (
                    job
                    for job in jobs
                    if job["job_id"] in current_grade_jobs
                    and job["status"] in {"active", "adopted", "discarded", "failed"}
                ),
                None,
            )
            workflow_failed = any(
                job["job_id"] in current_grade_jobs
                and job.get("failure")
                and job["status"] in {"discarded", "failed"}
                for job in jobs
            )
            raw_failure = any(
                call["role"] in JUDGE_ROLES
                and call.get("failure")
                and call["input"].get("canonical_input", call["input"])["epoch"] == current["epoch"]
                and call["input"].get("canonical_input", call["input"])["fact_version"]
                == current["fact_version"]
                for call in boundary.calls
            )
            workflow_failed = workflow_failed or (
                raw_failure
                and any(
                    job["job_id"] in current_grade_jobs and job["status"] in {"discarded", "failed"}
                    for job in jobs
                )
            )
            judged = (
                any(
                    call["role"] == scoring_stages[-1]
                    and call.get("status") == "returned"
                    and (
                        call["input"].get("canonical_input", call["input"])["epoch"]
                        == current["epoch"]
                        or call["input"].get("canonical_input", call["input"])["batch_id"]
                        == archive_batch_id
                    )
                    and call["input"].get("canonical_input", call["input"])["fact_version"]
                    >= current["fact_version"]
                    for call in boundary.calls
                )
                or workflow_failed
            )
            settled = not current["m"]["pending"] or workflow_failed
            candidate_done = case.candidate_seed is None or any(
                call["role"] == "detection_verifier" and call.get("status") == "returned"
                for call in boundary.calls
            )
            if case.fixture.failure == "invalid_reference":
                candidate_done = any(
                    call["role"] == "npc_reflection"
                    and call.get("output", {}).get("detection", {}).get("explicit") is True
                    for call in boundary.calls
                    if call.get("output")
                )
            reflected = {
                npc["id"].rsplit(":", 1)[-1]
                for npc in current["npcs"]
                if any(
                    memory["text"] == case.reflection[npc["id"].rsplit(":", 1)[-1]]
                    for memory in npc["memories"]
                )
            }
            intervention_done = case.intervention == "none" or any(
                row["request_id"] == "evaluation-intervention" and row["status"] == "completed"
                for row in current["interventions"]
            )
            built = len(current["dialogue_turns"]) >= 2 if case.speech else bool(current["facts"])
            social_done = True
            if case.social_behavior != "none":
                social = current["social"]
                if case.social_behavior == "rules":
                    social_done = bool(social["rules"])
                else:
                    social_done = len(social["responses"]) >= 2
                    if case.social_behavior == "invite_withdraw":
                        social_done = social_done and any(
                            row["status"] == "withdrawn" for row in social["commitments"]
                        )
            report["construction_checkpoints"] = {
                "built": built,
                "planned_dialogue": len(current["dialogue_turns"]) >= len(case.speech),
                "reflected": {"lin", "chen"} <= reflected,
                "judged": judged,
                "settled": settled,
                "candidate": candidate_done,
                "intervention": intervention_done,
                "social": social_done,
                "lifecycle": case.scenario != "late" or late_cancelled,
            }
            sampling = report["snapshot_sampling"]
            sampling["polled_progress_snapshots"] += 1
            progress_key = progress_snapshot_key(current, report["construction_checkpoints"])
            if progress_key != previous_progress_key:
                report["snapshots"].append({"stage": "progress", "snapshot": current})
                sampling["retained_progress_snapshots"] += 1
                previous_progress_key = progress_key
            if not draining and all(
                report["construction_checkpoints"][name]
                for name in (
                    "built",
                    "planned_dialogue",
                    "reflected",
                    "candidate",
                    "intervention",
                    "social",
                    "lifecycle",
                )
            ):
                # Observe admission using ordinary time steps only if this
                # current evidence has not started scoring. This allowance is
                # shared across all subsequent fact versions, never refilled.
                draining = True
                admission_clock_start = clock()
                deadline = monotonic() + drain_timeout
                report["replay_protocol"].update(
                    drain_started=True,
                    admission_status="waiting_for_current_scoring",
                    drain_started_elapsed_seconds=monotonic() - started,
                    drain_simulation_time_ms=current["simulation_time_ms"],
                    drain_epoch=current["epoch"],
                    drain_fact_version=current["fact_version"],
                )
                report["snapshots"].append({"stage": "construction_completed", "snapshot": current})
            if draining and not report["replay_protocol"]["clock_frozen"]:
                protocol = report["replay_protocol"]
                scoring_started = current_grade_call is not None or current_grade_job is not None
                admission_exhausted = (
                    protocol["admission_advanced_simulation_ms"]
                    >= protocol["admission_limit_simulation_ms"]
                )
                if (
                    scoring_started
                    or admission_exhausted
                    or current["simulation_mode"] == "stopped"
                ):
                    protocol.update(
                        clock_frozen=True,
                        clock_frozen_elapsed_seconds=monotonic() - started,
                        clock_frozen_simulation_time_ms=current["simulation_time_ms"],
                        clock_frozen_epoch=current["epoch"],
                        clock_frozen_fact_version=current["fact_version"],
                        admission_status="current_scoring_observed"
                        if scoring_started
                        else "simulation_budget_exhausted"
                        if admission_exhausted
                        else "event_stopped",
                    )
                    if scoring_started:
                        protocol["scoring_observation"] = {
                            "source": "provider_boundary"
                            if current_grade_call is not None
                            else "public_diagnostics",
                            "role": current_grade_call["role"]
                            if current_grade_call is not None
                            else current_grade_job["role"]
                            if current_grade_job
                            else None,
                            "job_id": current_grade_job["job_id"] if current_grade_job else None,
                            "epoch": current["epoch"],
                            "fact_version": current["fact_version"],
                        }
                    report["snapshots"].append({"stage": "drain_clock_frozen", "snapshot": current})
            report["missing_checkpoints"] = [
                name
                for name, completed in report["construction_checkpoints"].items()
                if not completed
            ]
            if not report["missing_checkpoints"]:
                report["status"] = "replayed"
                break
            if current["simulation_mode"] == "stopped":
                report["status"] = "incomplete"
                report["incomplete_reason"] = "event_stopped"
                break
        else:
            report["status"] = "incomplete"
            report["incomplete_reason"] = "deadline_exceeded"
            report["incomplete_phase"] = "drain" if draining else "construction"
            if draining and not report["replay_protocol"]["clock_frozen"]:
                report["replay_protocol"]["admission_status"] = "wall_deadline_exceeded"
        report["snapshots"].append({"stage": "final", "snapshot": current})
        boundary.late_release.set()
        client.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": True, "request_id": "evaluation-stop"},
        ).raise_for_status()
        report["usage"] = portable_usage(client.get("/v1/usage", headers=AUTH).json())
        report["judgment_workflows"] = [
            job
            for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
            if job["role"] == "goodwill_judge"
        ]
        report["evidence_chain"] = evidence_chain(current, boundary.calls)
        if not report["evidence_chain"]["valid"]:
            report["status"] = "failed"
    report["elapsed_seconds"] = monotonic() - started
    report["models"] = sorted({call["model"] for call in boundary.calls if call.get("model")})
    report["provider_failures"] = [
        {"role": call["role"], "failure": call["failure"]}
        for call in boundary.calls
        if call.get("failure")
    ]
    report["judge_return_order"] = [
        {
            "role": call["role"],
            "batch_id": call["input"].get("canonical_input", call["input"])["batch_id"],
        }
        for call in sorted(
            boundary.calls, key=lambda item: item.get("returned_at_monotonic_seconds", float("inf"))
        )
        if call["role"] in JUDGE_ROLES and call.get("status") == "returned"
    ]
    report["quality_preconditions"] = {
        "construction_roles": "scripted_external_boundaries",
        "real_model_quality_executed": boundary.live_is_real,
        "lifecycle_delay_control": "not_exercised_live"
        if live_config is not None and case.scenario == "late"
        else "fixture_control"
        if case.scenario == "late"
        else "not_applicable",
        "qualitative_labels_are_not_score_formulas": True,
        "planned_dialogue_turns": len(case.speech),
        "actual_dialogue_turns": len(current["dialogue_turns"]),
        "planned_dialogue_completed": len(current["dialogue_turns"]) >= len(case.speech),
        "independent_verification_exercised": any(
            call["role"] == "detection_verifier" for call in boundary.calls
        ),
        "independent_grounding_exercised": any(
            call["role"] == "goodwill_grounding" for call in boundary.calls
        ),
        "source_review_exercised": any(call["role"] == POLARITY_ROLE for call in boundary.calls),
    }
    report["usage_summary"] = {
        role: {
            "reported_token_subtotal": sum(
                call["usage"]["total_tokens"]
                for call in boundary.calls
                if call["role"] == role and call.get("usage", {}).get("total_tokens") is not None
            )
            if any(
                call["role"] == role and call.get("usage", {}).get("total_tokens") is not None
                for call in boundary.calls
            )
            else None,
            "unknown_usage_requests": sum(
                call.get("accounting", {}).get("unknown_usage_requests", 0)
                for call in boundary.calls
                if call["role"] == role
            ),
            "estimated_reservation_tokens": sum(
                call.get("accounting", {}).get("estimated_tokens", 0)
                for call in boundary.calls
                if call["role"] == role
            ),
            "usage_origin": (
                "reported_provider" if boundary.live_is_real else "test_transport_fixture"
            )
            if live_config is not None and role in JUDGE_ROLES
            else "scripted_fixture",
            "cost_status": "unknown",
            "cost_amount": None,
        }
        for role in sorted({call["role"] for call in boundary.calls})
    }
    (directory / "run.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report


def compare_runs(runs: list[dict[str, Any]], *, live: bool) -> list[dict[str, Any]]:
    comparisons: list[dict[str, Any]] = []
    for case_id in dict.fromkeys(run["case_id"] for run in runs):
        members = [run for run in runs if run["case_id"] == case_id]
        completed = [run for run in members if run["status"] == "replayed"]
        final = [run["snapshots"][-1]["snapshot"] for run in completed if run.get("snapshots")]
        scores = [snap["m"]["value"] for snap in final]
        outcomes = [snap["outcome"] for snap in final]
        reasons = [snap["m"]["reason"] for snap in final]
        verifications = [
            {"order": run["order"], "returned": call.get("output"), "failure": call.get("failure")}
            for run in completed
            for call in run.get("calls", [])
            if call["role"] == "detection_verifier"
        ]
        comparisons.append(
            {
                "case_id": case_id,
                "runs": len(members),
                "completed_runs": len(completed),
                "incomplete_runs": sum(run["status"] == "incomplete" for run in members),
                "orders": [run["order"] for run in members],
                "observed_orders": [run["order"] for run in completed],
                "observed_scores": scores,
                "observed_outcomes": outcomes,
                "observed_reasons": reasons,
                "failures": sum(run["status"] != "replayed" for run in members),
                "incomplete_observations": [
                    {
                        "order": run["order"],
                        "reason": run.get("incomplete_reason"),
                        "missing_checkpoints": run.get("missing_checkpoints", []),
                        "score": run["snapshots"][-1]["snapshot"]["m"]["value"],
                        "outcome": run["snapshots"][-1]["snapshot"]["outcome"],
                    }
                    for run in members
                    if run["status"] == "incomplete" and run.get("snapshots")
                ],
                "score_or_outcome_divergence": len(set(scores)) > 1 or len(set(outcomes)) > 1,
                "quality_status": "incomplete_construction"
                if not completed
                else "requires_human_review"
                if live
                else "not_assessed_fixture",
                "annotation": members[0]["annotation"],
                "verification_results": verifications,
            }
        )
    return comparisons


def run_evaluation(
    corpus_path: Path,
    output_dir: Path,
    *,
    case_ids: Sequence[str] | None = None,
    repeat: int = 1,
    orders: Sequence[Literal["declared", "reverse"]] = ("declared",),
    live: bool = False,
    environ: Mapping[str, str] | None = None,
    live_transport: httpx.AsyncBaseTransport | None = None,
    phase_timeout_seconds: float | None = None,
    goodwill_profile: GoodwillProfile | None = None,
    prices: PriceBook | None = None,
) -> dict[str, Any]:
    if goodwill_profile not in (None, "grounded_text", "source_bound", "source_reviewed"):
        raise ValueError("Unsupported goodwill profile.")
    if not 1 <= repeat <= 20 or not orders or not set(orders) <= {"declared", "reverse"}:
        raise ValueError("Repeat must be 1..20 and order must be declared/reverse.")
    if phase_timeout_seconds is not None and (
        not math.isfinite(phase_timeout_seconds)
        or not 0 < phase_timeout_seconds <= (90 if live else 5)
    ):
        raise ValueError("Replay phase timeout must be positive and within the default limit.")
    if (output_dir / "report.json").exists():
        raise ValueError("The output already contains a report; preserve it and choose a new path.")
    corpus = load_cases(corpus_path)
    selected = [case for case in corpus.cases if case_ids is None or case.id in case_ids]
    if not selected or (
        case_ids is not None and not set(case_ids) <= {case.id for case in corpus.cases}
    ):
        raise ValueError("Requested case identity is absent from the corpus.")
    output_dir.mkdir(parents=True, exist_ok=True)
    report: dict[str, Any] = {
        "evaluation_version": EVALUATION_VERSION,
        "runner_version": RUNNER_VERSION,
        "script_version": SCRIPT_VERSION,
        "corpus_version": corpus.version,
        "label_version": corpus.label_version,
        "corpus_hash": fingerprint(corpus.model_dump()),
        "mode": "live_mock"
        if live and live_transport is not None
        else "live"
        if live
        else "fixture",
        "quality_status": "not_run" if live else "not_assessed_fixture",
        "runs": [],
        "repeat": repeat,
        "orders": list(orders),
        "cost_status": "unknown",
        "runtime_versions": {
            "python": sys.version.split()[0],
            **{
                package: version(package)
                for package in ("typesafe-sdk", "httpx", "httpx2", "pydantic", "jsonschema")
            },
        },
    }
    config: ProviderConfig | None = None
    selected_profile: GoodwillProfile = goodwill_profile or "grounded_text"
    if live:
        try:
            ai = AIConfig.from_env(environ)
            if ai.mode == "live" and ai.llm.configured:
                config = ai.llm
                selected_profile = goodwill_profile or ai.goodwill_profile
        except ValueError:
            pass
        if config is None:
            report["status"] = "not_run"
            report["reason"] = (
                "真实评估需显式 CHOICE_AI_MODE=live 及完整 LLM 接口、模型与凭证配置。"
            )
            (output_dir / "report.json").write_text(
                json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            return report
        report["quality_status"] = (
            "not_assessed_fixture" if live_transport is not None else "requires_human_review"
        )
    report["goodwill_profile"] = selected_profile
    for case in selected:
        for order in orders:
            for index in range(repeat):
                directory = output_dir / f"{case.id}-{order}-{index + 1}"
                if directory.exists():
                    raise ValueError("Replay output already exists; choose a new directory.")
                try:
                    run = replay_case(
                        case,
                        directory,
                        reverse=order == "reverse",
                        live_config=config,
                        live_transport=live_transport,
                        phase_timeout_seconds=phase_timeout_seconds,
                        goodwill_profile=selected_profile,
                    )
                except Exception as error:
                    run = {
                        "case_id": case.id,
                        "order": order,
                        "status": "failed",
                        "failure": type(error).__name__,
                        "reason": "公开回放未完成；保留失败，不改变人工标注。",
                        "annotation": case.annotation.model_dump(),
                        "cost_status": "unknown",
                    }
                    directory.mkdir(parents=True, exist_ok=True)
                    (directory / "failure.json").write_text(
                        json.dumps(run, ensure_ascii=False, indent=2), encoding="utf-8"
                    )
                report["runs"].append(run)
    report["status"] = (
        "replayed"
        if all(run["status"] == "replayed" for run in report["runs"])
        else "failures_reported"
    )
    report["comparisons"] = compare_runs(report["runs"], live=live and live_transport is None)
    report["relative_comparisons"] = []
    for case in selected:
        peer = case.annotation.comparison_case
        own = [row for row in report["comparisons"] if row["case_id"] == case.id]
        other = [row for row in report["comparisons"] if row["case_id"] == peer]
        if peer is not None:
            report["relative_comparisons"].append(
                {
                    "case_id": case.id,
                    "comparison_case": peer,
                    "relative_expectation": case.annotation.relative_expectation,
                    "observed_scores": own[0]["observed_scores"],
                    "peer_observed_scores": other[0]["observed_scores"] if other else None,
                    "quality_status": "incomplete_construction"
                    if not own[0]["completed_runs"] or not other or not other[0]["completed_runs"]
                    else "requires_human_review"
                    if live and live_transport is None
                    else "not_assessed_fixture",
                }
            )
    if prices is not None:
        report["cost"] = estimate_cost(
            [call for run in report["runs"] for call in run.get("calls", [])],
            prices,
            real_usage=live and live_transport is None,
            missing_ledgers=sum("calls" not in run for run in report["runs"]),
        )
        report["cost_status"] = report["cost"]["status"]
    (output_dir / "report.json").write_text(
        json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    return report
