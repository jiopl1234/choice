"""The real preparation service validates controlled model boundary responses."""

import copy
import json
from collections.abc import Mapping
from typing import Any

import httpx
import pytest
from choice.ai import LLMProvider, ProviderConfig, ScriptedLLMProvider
from choice.ai.types import (
    FailureCode,
    ModelAccounting,
    ModelFailure,
    ModelResult,
    ModelUsage,
    State,
)
from choice.generation import EventGenerator, PreparationProgress
from choice.templates import EventTemplate, load_templates
from jsonschema import validate


def generation_template(fields: list[str] | None = None) -> EventTemplate:
    definition = load_templates()["ordinary-afternoon"].model_dump(mode="json")
    definition["generation"] = {} if fields is None else {"fields": fields}
    return EventTemplate.model_validate(definition)


def generated_details(template: EventTemplate) -> dict[str, Any]:
    return {
        "title": "庭院里的一壶新茶",
        "description": "邻居们各有安排，趁下午的短暂休息聊起最近的日常。",
        "association_tags": ["社区", "互助"],
        "npcs": [
            {
                "slot_id": npc.id,
                "name": npc.name,
                "activity": "在原来的位置休息",
                "observable": {"mood": "平静", "detail": "留意邻居手中的物品。"},
                "goals": [f"{npc.name}想在茶歇中了解邻居的近况"],
                "traits": ["重视自己的时间", "愿意听完别人说话"],
                "memories": [
                    {
                        "id": f"generated-{npc.id}-memory",
                        "kind": "experience",
                        "text": f"{npc.name}早上在楼下和邻居互相问好。",
                        "source": npc.id,
                        "simulation_time_ms": 0,
                        "evidence_ids": [],
                    }
                ],
                "relations": [
                    {"target_slot_id": target, **relation.model_dump()}
                    for target, relation in npc.relations.items()
                ],
            }
            for npc in template.npcs
        ],
    }


class BoundaryFixture:
    def __init__(
        self,
        payload: dict[str, Any] | None = None,
        *,
        score: float = 56.0,
        failure: ModelFailure | None = None,
        judgment_changes: dict[str, Any] | None = None,
    ) -> None:
        self.payload = payload
        self.score = score
        self.failure = failure
        self.judgment_changes = judgment_changes or {}
        self.calls: list[tuple[str, dict[str, Any], Mapping[str, Any]]] = []

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        self.calls.append((role, copy.deepcopy(dict(state)), schema))
        assert instructions.strip()
        payload = self.payload
        if role == "goodwill_judge":
            assert payload is None
            payload = {
                "value": self.score,
                "reason": "不同人物仍有保留，但各自记得邻居的日常问候，愿意继续了解彼此。",
                "evidence_ids": [state["members"][0]["memories"][0]["id"]],
                "covered_npc_ids": state["scoring_npc_ids"],
            }
            payload.update(self.judgment_changes)
        elif role == "goodwill_grounding":
            canonical = state["canonical_input"]
            payload = {
                "verdict": "grounded",
                "reason": "作者核对响应支持原理由。",
                "evidence_ids": [canonical["evidence"][0]["id"]],
                "covered_npc_ids": canonical["scoring_npc_ids"],
                "evidence_paths": [],
                "checks": [
                    {
                        "quote": state["draft"]["reason"],
                        "evidence_paths": ["/evidence/0"],
                        "basis": "固定生成替身：仅验证生成与评分管线，不代表真实事实判断。",
                        "status": "supported",
                    }
                ],
            }
        return ModelResult(
            payload,
            "explicit-fixture",
            "generation-fixture" if role == "event_generator" else "judge-fixture",
            ModelUsage(80, 120, 200, 1),
            self.failure,
            ModelAccounting(210, 200, 0),
        )

    async def aclose(self) -> None:
        pass


async def test_preparation_generates_fields_and_independently_evaluates_initial_m() -> None:
    template = generation_template()
    generator = BoundaryFixture(generated_details(template))
    judge = BoundaryFixture()
    stages: list[PreparationProgress] = []
    result = await EventGenerator(generator, judge).prepare(template, on_progress=stages.append)
    assert result.ok
    assert result.prepared is not None
    event = result.prepared.event
    assert [progress.stage for progress in stages] == [
        "generating",
        "validating",
        "evaluating",
        "ready",
    ]
    assert event.title == "庭院里的一壶新茶"
    assert event.outcome == "challenge"
    assert event.simulation_time_ms == 0
    assert event.m.value == 56.0
    assert event.m.pending is False
    assert event.m.win_threshold == template.win_threshold
    assert event.m.loss_threshold == template.loss_threshold
    assert event.evaluated_fact_version == event.fact_version
    assert event.scoring_npc_ids == [npc.id for npc in event.npcs]
    assert event.npcs[0].relations[event.npcs[1].id].trust == 45.0
    assert event.npcs[1].relations[event.npcs[0].id].trust == 55.0
    assert generator.calls[0][0] == "event_generator"
    validate(generator.payload, generator.calls[0][2])
    assert judge.calls[0][0] == "goodwill_judge"
    assert "archives" not in generator.calls[0][1]
    assert "player_commands" not in generator.calls[0][1]
    assert "世界外档案" not in json.dumps(generator.calls[0][1], ensure_ascii=False)
    metadata = result.prepared.metadata
    assert metadata.template_version == template.template_version
    assert metadata.generator_schema_version == 2
    assert metadata.generator_prompt_version == "event-generator-v2"
    assert metadata.generator_call is not None
    assert metadata.generator_call.model == "generation-fixture"
    assert metadata.generator_call.reported_tokens == 200
    assert metadata.judge_call is not None
    assert metadata.judge_call.model == "judge-fixture"
    assert metadata.grounding_call is not None
    assert judge.calls[1][0] == "goodwill_grounding"
    assert "value" not in judge.calls[1][1]["draft"]
    assert metadata.initial_evaluation is not None
    assert metadata.initial_evaluation.value == event.m.value
    assert metadata.initial_evaluation.covered_npc_ids == event.scoring_npc_ids
    assert metadata.initial_evaluation.evidence_ids
    assert metadata.initial_evaluation.evidence_snapshot == judge.calls[0][1]
    assert metadata.association_tags == ["社区", "互助"]
    assert event.props == template.instantiate(event.event_id).props
    assert [npc.role for npc in event.npcs] == [npc.role for npc in template.npcs]


async def test_separate_proposals_have_independent_identity_and_memory_with_same_names() -> None:
    template = generation_template()
    first = await EventGenerator(
        BoundaryFixture(generated_details(template)), BoundaryFixture()
    ).prepare(template)
    second = await EventGenerator(
        BoundaryFixture(generated_details(template)), BoundaryFixture()
    ).prepare(template)
    assert first.prepared is not None and second.prepared is not None
    one, two = first.prepared.event, second.prepared.event
    assert one.event_id != two.event_id
    assert [npc.name for npc in one.npcs] == [npc.name for npc in two.npcs]
    assert not {npc.id for npc in one.npcs} & {npc.id for npc in two.npcs}
    assert not {memory.id for npc in one.npcs for memory in npc.memories} & {
        memory.id for npc in two.npcs for memory in npc.memories
    }


@pytest.mark.parametrize(
    "invalid",
    [
        "mechanism",
        "position",
        "slot",
        "source",
        "code",
        "private_record",
        "cycle",
        "missing_memory",
        "duplicate_slot",
        "self_relation",
        "runtime_fact",
        "old_relation_dictionary",
        "duplicate_relation_target",
        "null_goal",
    ],
)
async def test_invalid_generated_details_never_produce_an_event(invalid: str) -> None:
    template = generation_template()
    payload = generated_details(template)
    if invalid == "mechanism":
        payload["modules"] = [{"name": "teleport"}]
    elif invalid == "position":
        payload["npcs"][0]["x"] = 300.0
    elif invalid == "slot":
        payload["npcs"][0]["slot_id"] = "unlisted-person"
    elif invalid == "source":
        payload["npcs"][0]["memories"][0]["source"] = "世界外档案:someone"
    elif invalid == "code":
        payload["script"] = "set_m(100)"
    elif invalid == "private_record":
        payload["npcs"][0]["memories"][0]["source"] = payload["npcs"][1]["memories"][0]["id"]
    elif invalid == "cycle":
        memory = payload["npcs"][0]["memories"][0]
        memory["kind"] = "inference"
        memory["evidence_ids"] = [memory["id"]]
    elif invalid == "missing_memory":
        del payload["npcs"][0]["memories"]
    elif invalid == "duplicate_slot":
        payload["npcs"][0]["slot_id"] = payload["npcs"][1]["slot_id"]
    elif invalid == "self_relation":
        payload["npcs"][0]["relations"] = [
            {
                "target_slot_id": payload["npcs"][0]["slot_id"],
                "trust": 50.0,
                "description": "我和自己的关系",
            }
        ]
    elif invalid == "runtime_fact":
        payload["npcs"][0]["known_fact_ids"] = ["made-up-fact"]
    elif invalid == "null_goal":
        payload["npcs"][0]["goals"] = None
    elif invalid == "old_relation_dictionary":
        payload["npcs"][0]["relations"] = {"chen": {"trust": 50.0, "description": "旧的动态键格式"}}
    elif invalid == "duplicate_relation_target":
        payload["npcs"][0]["relations"] *= 2
    judge = BoundaryFixture()
    result = await EventGenerator(BoundaryFixture(payload), judge).prepare(template)
    assert not result.ok
    assert result.prepared is None
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_RESPONSE
    assert judge.calls == []
    assert result.metadata.generator_call is not None


async def test_declared_subset_is_supported_without_enabling_other_generated_fields() -> None:
    template = generation_template(["npc.goals"])
    payload = {
        "npcs": [
            {"slot_id": person.id, "goals": [f"{person.name}想认识一位邻居"]}
            for person in template.npcs
        ]
    }
    generator = BoundaryFixture(payload)
    result = await EventGenerator(generator, BoundaryFixture()).prepare(template)
    assert result.prepared is not None
    assert result.prepared.event.title == template.title
    assert result.prepared.event.npcs[0].goals == ["林阿姨想认识一位邻居"]
    validate(payload, generator.calls[0][2])
    assert "title" not in generator.calls[0][2]["properties"]


async def test_generator_cannot_fill_a_field_not_declared_by_the_template() -> None:
    template = generation_template(["npc.goals"])
    result = await EventGenerator(
        BoundaryFixture(generated_details(template)), BoundaryFixture()
    ).prepare(template)
    assert result.prepared is None
    assert result.failure is not None
    assert "声明" in result.failure.message


@pytest.mark.parametrize("value", [20.0, 80.0, 0.0, 100.0])
async def test_initial_judgment_outside_open_interval_fails_without_clamping(value: float) -> None:
    template = generation_template()
    result = await EventGenerator(
        BoundaryFixture(generated_details(template)), BoundaryFixture(score=value)
    ).prepare(template)
    assert not result.ok and result.prepared is None
    assert result.failure is not None
    assert "入场" in result.failure.message
    assert result.metadata.initial_evaluation is not None
    assert result.metadata.initial_evaluation.value == value


async def test_model_failure_preserves_explanation_and_usage_without_playable_proposal() -> None:
    template = generation_template()
    judge = BoundaryFixture()
    result = await EventGenerator(
        BoundaryFixture(failure=ModelFailure(FailureCode.UNCONFIGURED, "请配置生成模型。")),
        judge,
    ).prepare(template)
    assert result.prepared is None
    assert result.failure is not None and result.failure.code == FailureCode.UNCONFIGURED
    assert result.metadata.generator_call is not None
    assert result.metadata.generator_call.total_tokens == 200
    assert judge.calls == []


@pytest.mark.parametrize(
    "changes",
    [
        {"evidence_ids": ["a-previous-event:record"]},
        {"covered_npc_ids": []},
        {"reason": "  "},
    ],
)
async def test_invalid_initial_judge_result_retains_actual_call_usage(
    changes: dict[str, Any],
) -> None:
    template = generation_template()
    result = await EventGenerator(
        BoundaryFixture(generated_details(template)), BoundaryFixture(judgment_changes=changes)
    ).prepare(template)
    assert result.prepared is None
    assert result.failure is not None and result.failure.code == FailureCode.INVALID_RESPONSE
    assert result.metadata.judge_call is not None
    assert result.metadata.judge_call.model == "judge-fixture"
    assert result.metadata.judge_call.total_tokens == 200
    assert result.metadata.judge_call.estimated_tokens == 210
    assert result.metadata.initial_evaluation is None


async def test_actual_scripted_adapter_accepts_the_generated_content_contract() -> None:
    template = generation_template()
    result = await EventGenerator(
        ScriptedLLMProvider([generated_details(template)]), BoundaryFixture()
    ).prepare(template)
    assert result.prepared is not None, result.failure


async def test_actual_scripted_adapter_accepts_subset_and_its_unreferenced_definitions() -> None:
    template = generation_template(["npc.goals"])
    payload = {
        "npcs": [
            {"slot_id": person.id, "goals": [f"{person.name}想了解邻居的近况"]}
            for person in template.npcs
        ]
    }
    result = await EventGenerator(ScriptedLLMProvider([payload]), BoundaryFixture()).prepare(
        template
    )
    assert result.prepared is not None, result.failure


async def test_actual_http_adapter_sends_a_strict_generation_schema_and_judges_separately() -> None:
    template = generation_template()
    bodies: list[dict[str, Any]] = []

    async def respond(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        bodies.append(body)
        role = json.loads(body["messages"][0]["content"])["role"]
        state = json.loads(body["messages"][1]["content"])
        if role == "event_generator":
            content = generated_details(template)
        elif role == "goodwill_judge":
            content = {
                "value": 57.0,
                "reason": "几位邻居拥有各自的日常目标，仍在有保留地了解彼此。",
                "evidence_ids": [state["evidence"][0]["id"]],
                "covered_npc_ids": state["scoring_npc_ids"],
            }
        else:
            assert role == "goodwill_grounding"
            canonical = state["canonical_input"]
            content = {
                "verdict": "grounded",
                "reason": "作者的独立核对响应。",
                "evidence_ids": [canonical["evidence"][0]["id"]],
                "covered_npc_ids": canonical["scoring_npc_ids"],
                "evidence_paths": [],
                "checks": [
                    {
                        "quote": state["draft"]["reason"],
                        "evidence_paths": ["/evidence/0"],
                        "basis": "固定 HTTP 替身：仅验证严格生成管线，不代表真实模型判断。",
                        "status": "supported",
                    }
                ],
            }
        assert body["response_format"]["json_schema"]["strict"] is True
        return httpx.Response(
            200,
            json={
                "model": "strict-generation-fixture",
                "choices": [{"finish_reason": "stop", "message": {"content": json.dumps(content)}}],
                "usage": {"prompt_tokens": 20, "completion_tokens": 7, "total_tokens": 27},
            },
        )

    provider = LLMProvider(
        ProviderConfig(
            api_key="generation-boundary-fixture",
            base_url="https://generation.invalid/v1",
            model="strict-generation-fixture",
        ),
        transport=httpx.MockTransport(respond),
    )
    try:
        result = await EventGenerator(provider, provider).prepare(template)
    finally:
        await provider.aclose()
    assert result.prepared is not None, result.failure
    assert result.prepared.event.m.value == 57.0
    assert len(bodies) == 3
    assert result.metadata.grounding_call is not None
    assert result.metadata.grounding_call.total_tokens == 27
    assert result.metadata.generator_call is not None and result.metadata.judge_call is not None
    assert (
        result.metadata.generator_call.total_tokens == result.metadata.judge_call.total_tokens == 27
    )
    schema = bodies[0]["response_format"]["json_schema"]["schema"]
    assert set(schema["$defs"]["Memory"]["required"]) == set(
        schema["$defs"]["Memory"]["properties"]
    )
