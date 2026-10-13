"""Source opinions affect the player's M only through the normal session boundary."""

import asyncio
import inspect
import json
from threading import Event
from time import monotonic, sleep

import httpx
import pytest
from choice.ai import AIProviders, LLMProvider, ModelResult, ProviderConfig
from choice.app import create_app
from fastapi.testclient import TestClient

TOKEN = "reviewed-score-session-fixture"
AUTH = {"Authorization": "Bearer " + TOKEN}


class WaitingNPCs:
    async def choose(self, state, question, options):
        return ModelResult("wait", "fixture", "waiting-npcs")

    async def aclose(self):
        pass


def reviewed_provider(
    calls,
    status="unsupported",
    value=86.25,
    review_reply=None,
    balance_transform=None,
    config=None,
    wire_hook=None,
):
    async def respond(request):
        body = json.loads(request.content)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        calls.append((role, state))
        if wire_hook is not None:
            custom = wire_hook(body, role)
            if custom is not None:
                return custom
        if role == "event_generator":
            payload = {"npcs": [{"slot_id": n["id"], "name": n["name"]} for n in state["slots"]]}
        elif role == "goodwill_judge:source_balance":
            canonical = state["canonical_input"]
            memories = canonical["members"][0]["memories"]
            source = memories[-1]["id"] if memories else canonical["evidence"][0]["id"]
            payload = {
                "value": value,
                "assessments": [
                    {
                        "dimension": dimension,
                        "evaluation": "positive",
                        "npc_ids": canonical["scoring_npc_ids"],
                        "positive_source_refs": [source],
                        "negative_source_refs": [],
                        "context_source_refs": [],
                    }
                    for dimension in ("friendliness", "trust", "cooperation")
                ],
                "covered_npc_ids": canonical["scoring_npc_ids"],
            }
            if balance_transform is not None:
                balance_transform(payload)
        else:
            assert role == "goodwill_grounding:polarity_batch_probe"
            assert len(state["questions"]) == 1
            question = state["questions"][0]
            if review_reply is not None:
                custom = review_reply(question, state)
                if inspect.isawaitable(custom):
                    custom = await custom
                if custom is not None:
                    return custom
            payload = {
                "checks": {
                    question["id"]: {
                        "status": status,
                        "basis_kind": "direct_relationship_action",
                        "basis_refs": question["claim"]["selected_source_refs"],
                    }
                }
            }
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100},
            },
        )

    return LLMProvider(
        config or ProviderConfig("fixture-key", "https://fixture.invalid/v1", "reviewed-fixture"),
        transport=httpx.MockTransport(respond),
    )


def wait_for(client, event_id, predicate):
    deadline = monotonic() + 4
    while monotonic() < deadline:
        snapshot = client.get(f"/v1/events/{event_id}/snapshot?view=full", headers=AUTH).json()
        usage = [
            call
            for call in client.get("/v1/usage", headers=AUTH).json()["calls"]
            if call["role"].startswith(("goodwill_judge", "goodwill_grounding"))
        ]
        if predicate(snapshot, usage):
            return snapshot, usage
        sleep(0.005)
    raise AssertionError(f"Expected reviewed score was not observed: {snapshot['m']}")


@pytest.mark.parametrize("value", [86.25, 5.75])
@pytest.mark.parametrize("evaluation", ["positive", "negative", "mixed", "unknown"])
def test_single_person_directional_source_cannot_settle_a_relationship_score(
    tmp_path, value, evaluation
):
    calls = []
    database = tmp_path / "world.sqlite3"

    def single_person_source(payload):
        # The invalid scope is last: no earlier, otherwise valid source may be sent.
        item = payload["assessments"][-1]
        item["npc_ids"] = item["npc_ids"][:1]
        item["evaluation"] = evaluation
        if evaluation in {"negative", "mixed"}:
            item["negative_source_refs"] = item["positive_source_refs"][:]
        if evaluation == "negative":
            item["positive_source_refs"] = []

    with TestClient(
        create_app(
            db_path=database,
            session_token=TOKEN,
            providers=AIProviders(
                WaitingNPCs(),
                reviewed_provider(
                    calls, "supported", value=value, balance_transform=single_person_source
                ),
                "fixture",
                "source_reviewed",
            ),
            clock=lambda: 0.0,
            tick_interval_seconds=0.005,
        )
    ) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "singleton-relationship"},
        )
        assert created.status_code == 201
        identity = created.json()["event_id"]
        snapshot, usage = wait_for(
            client,
            identity,
            lambda s, u: not s["m"]["pending"] or "未通过" in s["m"]["reason"],
        )
        assert snapshot["m"]["value"] == 50.0 and snapshot["m"]["pending"]
        assert "初始值" in snapshot["m"]["reason"]
        assert "最近有效值" not in snapshot["m"]["reason"]
        assert snapshot["outcome"] == "challenge" and not snapshot["m"].get("explanation")
        assert [role for role, _ in calls] == ["goodwill_judge:source_balance"]
        assert sum(c["requests"] for c in usage) == 1
        assert sum(c["reported_tokens"] for c in usage) == 100
        assert sum(c["unknown_usage_requests"] for c in usage) == 0
    with TestClient(create_app(db_path=database, session_token=TOKEN)) as recovered:
        restored = recovered.get(f"/v1/events/{identity}/snapshot?view=full", headers=AUTH).json()
        assert restored["m"] == snapshot["m"] and restored["outcome"] == "challenge"


def test_one_person_unknown_background_does_not_erase_valid_relationship_sources(tmp_path):
    calls = []

    def unknown_background(payload):
        item = payload["assessments"][-1]
        item["npc_ids"] = item["npc_ids"][:1]
        item["evaluation"] = "unknown"
        item["context_source_refs"] = item["positive_source_refs"]
        item["positive_source_refs"] = []

    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=AIProviders(
                WaitingNPCs(),
                reviewed_provider(
                    calls, "supported", value=61.375, balance_transform=unknown_background
                ),
                "fixture",
                "source_reviewed",
            ),
            clock=lambda: 0.0,
            tick_interval_seconds=0.005,
        )
    ) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "singleton-background"},
        )
        snapshot, usage = wait_for(
            client, created.json()["event_id"], lambda s, u: not s["m"]["pending"]
        )
        assert snapshot["m"]["value"] == 61.375 and snapshot["outcome"] == "challenge"
        explanation = snapshot["m"]["explanation"]
        background = explanation["assessments"][-1]
        assert len(background["npc_ids"]) == 1 and background["evaluation"] == "unknown"
        assert background["context_sources"] and not background["positive_sources"]
        assert len(explanation["source_review"]["checks"]) == 2
        assert len(calls) == sum(c["requests"] for c in usage) == 3
        assert sum(c["reported_tokens"] for c in usage) == 300


@pytest.mark.parametrize("maximum", [4096, 8192])
def test_reviewed_roles_use_the_configured_ceiling_without_overriding_it(tmp_path, maximum):
    calls, limits = [], []

    def response_budget(body, role):
        limit = body["max_tokens"]
        limits.append((role, limit))
        if limit < 6207:
            return httpx.Response(
                200,
                json={
                    "usage": {
                        "prompt_tokens": 80,
                        "completion_tokens": limit,
                        "total_tokens": 80 + limit,
                    },
                    "choices": [{"finish_reason": "length", "message": {"content": "{"}}],
                },
            )
        return None

    config = ProviderConfig(
        "fixture-key",
        "https://fixture.invalid/v1",
        "reviewed-fixture",
        default_output_tokens=4096,
        max_output_tokens=maximum,
    )
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=AIProviders(
                WaitingNPCs(),
                reviewed_provider(calls, "supported", config=config, wire_hook=response_budget),
                "fixture",
                "source_reviewed",
            ),
            clock=lambda: 0.0,
            tick_interval_seconds=0.005,
        )
    ) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "ordinary-afternoon",
                "request_id": "review-output-budget",
            },
        )
        snapshot, usage = wait_for(
            client,
            created.json()["event_id"],
            lambda s, u: (
                not s["m"]["pending"]
                or (
                    "暂不可用" in s["m"]["reason"]
                    and any(c["failure"] == "invalid_response" for c in u)
                )
            ),
        )
        assert all(limit == maximum for _, limit in limits)
        assert sum(c["requests"] for c in usage) == len(limits)
        if maximum == 8192:
            assert snapshot["outcome"] == "success" and snapshot["m"]["value"] == 86.25
            assert len(limits) == 4
        else:
            assert snapshot["outcome"] == "challenge" and snapshot["m"]["pending"]
            assert snapshot["m"]["value"] != 86.25 and len(limits) == 1
            assert "初始值" in snapshot["m"]["reason"]
            assert "最近有效值" not in snapshot["m"]["reason"]


@pytest.mark.parametrize("member_order", ["same", "reversed", "rotated"])
def test_identical_evidence_is_reviewed_once_before_the_original_m_is_adopted(
    tmp_path, member_order
):
    calls, seen = [], set()

    def duplicate_assessment(payload):
        duplicate = dict(payload["assessments"][0])
        if member_order == "reversed":
            duplicate["npc_ids"] = list(reversed(duplicate["npc_ids"]))
        elif member_order == "rotated":
            duplicate["npc_ids"] = duplicate["npc_ids"][1:] + duplicate["npc_ids"][:1]
        payload["assessments"].append(duplicate)

    def differing_repeat(question, state):
        claim = question["claim"]
        key = json.dumps({**claim, "npc_ids": sorted(claim["npc_ids"])}, sort_keys=True)
        repeated = key in seen
        seen.add(key)
        return httpx.Response(
            200,
            json={
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "checks": {
                                        question["id"]: {
                                            "status": "unsupported" if repeated else "supported",
                                            "basis_kind": "direct_relationship_action",
                                            "basis_refs": question["claim"]["selected_source_refs"],
                                        }
                                    }
                                }
                            )
                        },
                    }
                ],
                "usage": {"prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100},
            },
        )

    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=AIProviders(
                WaitingNPCs(),
                reviewed_provider(
                    calls,
                    review_reply=differing_repeat,
                    balance_transform=duplicate_assessment,
                ),
                "fixture",
                "source_reviewed",
            ),
            clock=lambda: 0.0,
            tick_interval_seconds=0.005,
        )
    ) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "identical-evidence"},
        )
        snapshot, usage = wait_for(
            client,
            created.json()["event_id"],
            lambda s, u: not s["m"]["pending"] or "未通过" in s["m"]["reason"],
        )
        assert snapshot["outcome"] == "success" and snapshot["m"]["value"] == 86.25
        assert len(calls) == sum(c["requests"] for c in usage) == 4
        assert sum(c["reported_tokens"] for c in usage) == 400
        explanation = snapshot["m"]["explanation"]
        assert len(explanation["assessments"]) == 4
        assert len(explanation["source_review"]["checks"]) == 3
        original_scope = explanation["assessments"][0]["npc_ids"]
        expected_scope = original_scope
        if member_order == "reversed":
            expected_scope = list(reversed(original_scope))
        elif member_order == "rotated":
            expected_scope = original_scope[1:] + original_scope[:1]
        assert explanation["assessments"][-1]["npc_ids"] == expected_scope
        assert (
            explanation["source_review"]["checks"]["a00-positive.s0"]["claim"]["npc_ids"]
            == original_scope
        )


@pytest.mark.parametrize("difference", ["scope", "direction", "source"])
def test_shared_source_does_not_merge_different_relationship_questions(tmp_path, difference):
    calls = []

    def add_distinct_question(payload):
        assessment = dict(payload["assessments"][0])
        if difference == "scope":
            assessment["npc_ids"] = assessment["npc_ids"][:2]
        elif difference == "source":
            assessment["positive_source_refs"] = ["member:" + assessment["npc_ids"][0]]
        else:
            assessment["evaluation"] = "negative"
            assessment["negative_source_refs"] = assessment["positive_source_refs"]
            assessment["positive_source_refs"] = []
        payload["assessments"].append(assessment)

    def reject_distinct_question(question, state):
        claim = question["claim"]
        if (
            claim["polarity"] != "negative"
            and len(claim["npc_ids"]) != 2
            and not claim["selected_source_refs"][0].startswith("member:")
        ):
            return None
        output = {
            "checks": {
                question["id"]: {
                    "status": "unsupported",
                    "basis_kind": "wrong_people_or_time",
                    "basis_refs": claim["selected_source_refs"],
                }
            }
        }
        return httpx.Response(
            200,
            json={
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(output)}}],
                "usage": {"prompt_tokens": 80, "completion_tokens": 20, "total_tokens": 100},
            },
        )

    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=AIProviders(
                WaitingNPCs(),
                reviewed_provider(
                    calls,
                    "supported",
                    review_reply=reject_distinct_question,
                    balance_transform=add_distinct_question,
                ),
                "fixture",
                "source_reviewed",
            ),
            clock=lambda: 0.0,
            tick_interval_seconds=0.005,
        )
    ) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "different-question"},
        )
        snapshot, usage = wait_for(
            client, created.json()["event_id"], lambda s, u: "未通过" in s["m"]["reason"]
        )
        assert snapshot["outcome"] == "challenge" and snapshot["m"]["pending"]
        assert snapshot["m"]["value"] != 86.25
        assert len(calls) == sum(c["requests"] for c in usage) == 5
        assert sum(c["reported_tokens"] for c in usage) == 500


def test_rejected_sources_cannot_turn_a_proposed_winning_m_into_success(tmp_path):
    calls = []
    app = create_app(
        db_path=tmp_path / "world.sqlite3",
        session_token=TOKEN,
        providers=AIProviders(
            WaitingNPCs(), reviewed_provider(calls), "fixture", "source_reviewed"
        ),
        clock=lambda: 0.0,
        tick_interval_seconds=0.005,
    )
    with TestClient(app) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "ordinary-afternoon",
                "request_id": "reviewed-score-rejection",
            },
        )
        assert created.status_code == 201
        identity = created.json()["event_id"]
        snapshot, usage = wait_for(
            client,
            identity,
            lambda s, u: len(u) == 4 and "未通过" in s["m"]["reason"],
        )
        assert snapshot["outcome"] == "challenge" and snapshot["m"]["pending"]
        assert snapshot["m"]["value"] != 86.25
        assert not snapshot["m"].get("explanation")
        assert len(calls) == 4
        assert sum(c["reported_tokens"] for c in usage) == 400
        assert {c["role"] for c in usage} == {
            "goodwill_judge:source_balance",
            "goodwill_grounding:polarity_batch_probe",
        }


def test_supported_score_is_visible_with_original_sources_and_exact_policy(tmp_path):
    calls = []
    database = tmp_path / "world.sqlite3"
    with TestClient(
        create_app(
            db_path=database,
            session_token=TOKEN,
            providers=AIProviders(
                WaitingNPCs(), reviewed_provider(calls, "supported"), "fixture", "source_reviewed"
            ),
            clock=lambda: 0.0,
            tick_interval_seconds=0.005,
        )
    ) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "ordinary-afternoon",
                "request_id": "reviewed-score-supported",
            },
        )
        assert created.status_code == 201
        identity = created.json()["event_id"]
        snapshot, usage = wait_for(client, identity, lambda s, u: not s["m"]["pending"])
        assert snapshot["m"]["value"] == 86.25 and snapshot["outcome"] == "success"
        explanation = snapshot["m"]["explanation"]
        assert explanation["version"] == "source-reviewed-score-v1"
        assert explanation["source_review"]["status"] == "supported"
        assert len(explanation["source_review"]["checks"]) == 3
        assert {c["status"] for c in explanation["source_review"]["checks"].values()} == {
            "supported"
        }
        assert len(calls) == 4 and sum(c["reported_tokens"] for c in usage) == 400
        policy = snapshot["history_provenance"]["policies"][-1]
        assert policy["evaluation_version"] == "source-reviewed-score-v1"
        assert set(policy["prompt_versions"]) >= {c["role"] for c in usage}
        for call in usage:
            assert call["evaluation_version"] == "source-reviewed-score-v1"
            assert call["prompt_version"] == policy["prompt_versions"][call["role"]]
        limited = client.get(f"/v1/events/{identity}/snapshot?view=limited", headers=AUTH).json()
        assert limited["m"]["value"] == 86.25 and "explanation" not in limited["m"]
    with TestClient(create_app(db_path=database, session_token=TOKEN)) as recovered:
        restored = recovered.get(f"/v1/events/{identity}/snapshot?view=full", headers=AUTH).json()
        assert restored["m"] == snapshot["m"]
        assert restored["outcome"] == "success"


def test_technical_recovery_keeps_completed_opinions_and_the_original_m_proposal(tmp_path):
    calls = []
    counts = {}
    now = [0.0]

    def interrupt_one(question, _state):
        identity = question["id"]
        counts[identity] = counts.get(identity, 0) + 1
        if identity == "a02-positive.s0" and counts[identity] == 1:
            return httpx.Response(503, json={"error": "busy"})
        if identity == "a00-positive.s0" and counts[identity] > 1:
            return httpx.Response(
                200,
                json={
                    "choices": [
                        {
                            "finish_reason": "stop",
                            "message": {
                                "content": json.dumps(
                                    {
                                        "checks": {
                                            identity: {
                                                "status": "unsupported",
                                                "basis_kind": "background_only",
                                                "basis_refs": question["claim"][
                                                    "selected_source_refs"
                                                ],
                                            }
                                        }
                                    }
                                )
                            },
                        }
                    ],
                    "usage": {"total_tokens": 100},
                },
            )
        return None

    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=AIProviders(
                WaitingNPCs(),
                reviewed_provider(calls, "supported", review_reply=interrupt_one),
                "fixture",
                "source_reviewed",
            ),
            clock=lambda: now[0],
            tick_interval_seconds=0.005,
        )
    ) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "ordinary-afternoon",
                "request_id": "reviewed-score-recovery",
            },
        )
        assert created.status_code == 201
        identity = created.json()["event_id"]
        pending, _ = wait_for(
            client,
            identity,
            lambda s, u: any(
                job["status"] == "discarded" and job["failure"] == "overloaded"
                for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
            ),
        )
        assert pending["m"]["pending"] and pending["outcome"] == "challenge"
        now[0] = 6.0
        recovered, usage = wait_for(
            client,
            identity,
            lambda s, u: (
                counts.get("a02-positive.s0") == 2
                and (not s["m"]["pending"] or "未通过" in s["m"]["reason"])
            ),
        )
        assert recovered["fact_version"] == pending["fact_version"]
        assert recovered["outcome"] == "success" and recovered["m"]["value"] == 86.25
        assert counts == {"a00-positive.s0": 1, "a01-positive.s0": 1, "a02-positive.s0": 2}
        assert len([r for r, _ in calls if r == "goodwill_judge:source_balance"]) == 1
        assert sum(c["requests"] for c in usage) == 5
        assert sum(c["reported_tokens"] or 0 for c in usage) == 400
        assert sum(c["unknown_usage_requests"] for c in usage) == 1


def test_generated_candidate_records_every_initial_source_review_in_metadata(tmp_path):
    from test_source_bound_session import catalog_with_private_memory

    calls = []
    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            template_path=catalog_with_private_memory(tmp_path, generated=True),
            providers=AIProviders(
                WaitingNPCs(),
                reviewed_provider(calls, "supported", 63.25),
                "fixture",
                "source_reviewed",
            ),
            clock=lambda: 0.0,
            tick_interval_seconds=0.005,
        )
    ) as client:
        request_id = "generated-reviewed-score"
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "ordinary-afternoon",
                "request_id": request_id,
            },
        )
        assert created.status_code == 202
        deadline = monotonic() + 4
        while monotonic() < deadline:
            preparation = client.get(f"/v1/preparations/{request_id}", headers=AUTH).json()
            if preparation["status"] in {"ready", "failed"}:
                break
            sleep(0.005)
        assert preparation["status"] == "ready", preparation
        snapshot, usage = wait_for(
            client, preparation["event_id"], lambda s, u: not s["m"]["pending"]
        )
        assert snapshot["m"]["value"] == 63.25
        metadata = snapshot["preparation"]
        assert metadata["judge_call"]["role"] == "goodwill_judge:source_balance"
        assert metadata["grounding_call"]["role"] == "goodwill_grounding:polarity_batch_probe"
        assert metadata["grounding_call"]["requests"] == 3
        assert metadata["grounding_call"]["reported_tokens"] == 300
        assert metadata["initial_evaluation"]["evidence_version"] == "source-reviewed-score-v1"
        policy = snapshot["history_provenance"]["policies"][-1]
        for call in usage:
            assert call["evaluation_version"] == "source-reviewed-score-v1"
            assert call["prompt_version"] == policy["prompt_versions"][call["role"]]
        assert len(calls) == 5 and sum(c["requests"] for c in usage) == 4


@pytest.mark.parametrize("status", ["unsupported", "uncertain"])
def test_known_rejection_survives_another_sources_technical_failure(tmp_path, status):
    calls = []
    now = [0.0]

    def fail_last(question, _state):
        if question["id"] == "a02-positive.s0":
            return httpx.Response(503, json={"error": "busy"})
        return None

    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=AIProviders(
                WaitingNPCs(),
                reviewed_provider(calls, status, review_reply=fail_last),
                "fixture",
                "source_reviewed",
            ),
            clock=lambda: now[0],
            tick_interval_seconds=0.005,
        )
    ) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "reject-and-fail"},
        )
        identity = created.json()["event_id"]
        pending, usage = wait_for(client, identity, lambda s, u: "未通过" in s["m"]["reason"])
        assert pending["outcome"] == "challenge" and pending["m"]["pending"]
        assert pending["m"]["value"] != 86.25
        assert sum(c["requests"] for c in usage) == 4
        assert sum(c["unknown_usage_requests"] for c in usage) == 1
        now[0] = 6.0
        sleep(0.06)
        assert len(calls) == 4, "A known rejection must wait for new facts, not new opinions."


def test_unexpected_source_exception_cannot_erase_a_sent_request_from_the_game_ledger(tmp_path):
    calls = []

    def fail_last(question, _state):
        if question["id"] == "a02-positive.s0":
            raise RuntimeError("private completion boundary detail")
        return None

    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=AIProviders(
                WaitingNPCs(),
                reviewed_provider(calls, "supported", review_reply=fail_last),
                "fixture",
                "source_reviewed",
            ),
            clock=lambda: 0.0,
            tick_interval_seconds=0.005,
        )
    ) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "unexpected-source-error"},
        )
        snapshot, usage = wait_for(
            client,
            created.json()["event_id"],
            lambda s, u: any(
                job["status"] == "discarded" and job["failure"] == "provider_error"
                for job in client.get("/v1/diagnostics", headers=AUTH).json()["jobs"]
            ),
        )
        assert snapshot["m"]["value"] == 50.0 and snapshot["m"]["pending"]
        assert snapshot["outcome"] == "challenge" and not snapshot["m"].get("explanation")
        assert len(calls) == sum(c["requests"] for c in usage) == 4
        assert sum(c["reported_tokens"] or 0 for c in usage) == 300
        assert sum(c["unknown_usage_requests"] for c in usage) == 1
        assert "private completion boundary" not in json.dumps(snapshot)
        assert "private completion boundary" not in json.dumps(usage)


@pytest.mark.parametrize("generated", [False, True])
def test_cancelling_parallel_reviews_keeps_each_sent_call_exactly_once(tmp_path, generated):
    from test_source_bound_session import catalog_with_private_memory

    calls = []
    started = Event()
    review_count = 0

    async def block_review(question, _state):
        nonlocal review_count
        review_count += 1
        if review_count == 3:
            started.set()
        await asyncio.Future()

    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            template_path=catalog_with_private_memory(tmp_path, generated=generated),
            session_token=TOKEN,
            providers=AIProviders(
                WaitingNPCs(),
                reviewed_provider(calls, "supported", 63.25, review_reply=block_review),
                "fixture",
                "source_reviewed",
            ),
            clock=lambda: 0.0,
            tick_interval_seconds=0.005,
        )
    ) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={"template_id": "ordinary-afternoon", "request_id": "cancel-reviews"},
        )
        assert created.status_code == (202 if generated else 201)
        assert started.wait(3), "Every source request must have reached the external boundary."
        stopped = client.post(
            "/v1/session/pause",
            headers=AUTH,
            json={"paused": True, "request_id": "pause-reviews"},
        )
        assert stopped.json() == {"paused": True}
        deadline = monotonic() + 3
        while monotonic() < deadline:
            usage = [
                call
                for call in client.get("/v1/usage", headers=AUTH).json()["calls"]
                if call["requests"]
            ]
            if len(usage) == (5 if generated else 4):
                break
            sleep(0.005)
        assert len(usage) == len(calls) == (5 if generated else 4)
        assert sum(c["requests"] for c in usage) == len(calls)
        assert sum(c["reported_tokens"] or 0 for c in usage) == (200 if generated else 100)
        assert sum(c["unknown_usage_requests"] for c in usage) == 3
        reviews = [c for c in usage if c["role"] == "goodwill_grounding:polarity_batch_probe"]
        assert len(reviews) == 3 and all(c["failure"] == "cancelled" for c in reviews)
        if generated:
            preparation = client.get("/v1/preparations/cancel-reviews", headers=AUTH).json()
            assert preparation["status"] == "cancelled" and preparation["event_id"] is None
            assert client.get("/v1/events", headers=AUTH).json()["events"] == []
        else:
            identity = created.json()["event_id"]
            snapshot = client.get(f"/v1/events/{identity}/snapshot?view=full", headers=AUTH).json()
            assert snapshot["outcome"] == "challenge" and snapshot["m"]["pending"]


def test_review_only_private_sources_keep_their_owner_in_the_player_explanation(tmp_path):
    calls = []

    def cite_other_memory(question, state):
        identity = state["canonical_input"]["members"][1]["memories"][-1]["id"]
        payload = {
            "checks": {
                question["id"]: {
                    "status": "supported",
                    "basis_kind": "actual_motive_or_history",
                    "basis_refs": [identity],
                }
            }
        }
        return httpx.Response(
            200,
            json={
                "usage": {"total_tokens": 100},
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(payload)}}],
            },
        )

    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=AIProviders(
                WaitingNPCs(),
                reviewed_provider(calls, "supported", review_reply=cite_other_memory),
                "fixture",
                "source_reviewed",
            ),
            clock=lambda: 0.0,
            tick_interval_seconds=0.005,
        )
    ) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "ordinary-afternoon",
                "request_id": "other-private-source",
            },
        )
        snapshot, _ = wait_for(
            client, created.json()["event_id"], lambda s, u: not s["m"]["pending"]
        )
        explanation = snapshot["m"]["explanation"]
        member = explanation["member_contexts"][1]
        source = next(s for s in explanation["sources"] if s["path"] == "/members/1/memories/0")
        assert source["memory_owner_npc_id"] == member["npc_id"]
        assert source["memory_owner_name"] == member["name"]
        assert source["record"] == member["memories"][0]
        assert len(explanation["sources"]) == 2


@pytest.mark.parametrize("value", [0.0, 56.75, 95.0])
def test_background_only_score_keeps_m_pending_without_triggering_a_result(tmp_path, value):
    calls = []

    def unknown(payload):
        for item in payload["assessments"]:
            item["evaluation"] = "unknown"
            item["context_source_refs"] = item["positive_source_refs"]
            item["positive_source_refs"] = []

    with TestClient(
        create_app(
            db_path=tmp_path / "world.sqlite3",
            session_token=TOKEN,
            providers=AIProviders(
                WaitingNPCs(),
                reviewed_provider(calls, value=value, balance_transform=unknown),
                "fixture",
                "source_reviewed",
            ),
            clock=lambda: 0.0,
            tick_interval_seconds=0.005,
        )
    ) as client:
        created = client.post(
            "/v1/events",
            headers=AUTH,
            json={
                "template_id": "ordinary-afternoon",
                "request_id": "unknown-direction",
            },
        )
        snapshot, usage = wait_for(
            client,
            created.json()["event_id"],
            lambda s, u: u and (not s["m"]["pending"] or "未通过" in s["m"]["reason"]),
        )
        assert snapshot["m"]["value"] == 50.0 and snapshot["m"]["pending"]
        assert snapshot["outcome"] == "challenge" and snapshot["archive"] is None
        assert not snapshot["m"].get("explanation")
        assert all(not c["adopted"] for c in usage)
        assert len(calls) == 1 and sum(c["requests"] for c in usage) == 1
        assert sum(c["reported_tokens"] for c in usage) == 100
