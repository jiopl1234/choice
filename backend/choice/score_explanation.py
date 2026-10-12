"""Isolated scoring experiment; no game role or persistence policy selects it."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from .ai.types import CompletionProvider, FailureCode, ModelFailure, ModelResult
from .judge_wire import JudgeWire, encode_goodwill
from .judging import GOODWILL_INSTRUCTIONS

SCORE_ROLE = "goodwill_judge:source_bound"
EXPLANATION_VERSION = "source-bound-score-v2"


class ScoreAssessment(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    dimension: Literal["friendliness", "trust", "cooperation"]
    evaluation: Literal["positive", "negative", "mixed", "unknown"]
    npc_ids: Annotated[list[str], Field(min_length=1)]
    evidence_ids: Annotated[list[str], Field(max_length=6)]


class ScoreResponse(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid", frozen=True)
    value: Annotated[float, Field(ge=0, le=100, allow_inf_nan=False)]
    assessments: Annotated[list[ScoreAssessment], Field(min_length=1, max_length=12)]
    covered_npc_ids: Annotated[list[str], Field(min_length=1)]


SCORE_INSTRUCTIONS = (
    GOODWILL_INSTRUCTIONS.split("reason 简洁说明", 1)[0]
    + """
本次只输出 M、结构化关系评价和来源引用，不生成自由文字的事实概述或理由。
canonical_input 是完整冻结材料，ID 经过无损传输编码，列表顺序和原文保留；
所有 npc_ids/covered_npc_ids 只取其中 scoring_npc_ids，evidence_ids 只取
其中 evidence 和 members.memories 记录的 id。不要猜短号、生成姓名或改写记录。
assessments 按对 M 判断的重要性排列，至多12项，必须覆盖友善 friendliness、
信任 trust、合作意愿 cooperation 三个维度；它们是解释维度，不是额外计分公式。
每项 evaluation 是你对列明人物相关关系的评价：positive 偏正向，negative
偏负向，mixed 正负并存，unknown 依据不明确。不是事实认证或某个人的心理自述。
评价对象是固定成员彼此的关系，不是整件事的情绪气氛。npc_ids 表示被评价关系
涉及的人物，不能因为谁持有记录、谁在场、谁受害，就把记录中别人的恶意归给他。
尤其须区分名单外的人与固定成员：若第三方欺骗、操控或制造冲突，不能直接把
第三方的行为当成固定成员彼此敌意或不信任的证据。外部风险可影响综合 M，但
判断名单内关系恶化须有相应的人际材料；共同查明第三方行为本身不是互相敌视。
unknown 是对该人物范围、该维度缺少足够关系依据，不等于 negative。
mixed 必须有同一评价范围内实质性的正向与负向关系依据；正向加未知、已知加
未记录、历史与今天不同、表情拘谨或疲惫，都不自动成为正负并存。
合理拒绝、尚未到期的承诺、距离、沉默和一般个人偏好不能单独充当负向关系依据。
只有部分成员的关系未知时应保留相应范围，不用泛化的未知抹去其他已有依据的关系。
每项列出适用的固定 npc_ids，程序按原映射显示姓名，不表示这些人互相做过什么。
各项合起来须涉及所有固定成员，不遗漏沉默或受排斥者；covered_npc_ids 也须完整。
每项 evidence_ids 选至多6条决定性原始资料，可为空（例如只有人物背景或关系未知）。
所列人物的完整目标、记忆、关系与需要会同样绑定到这项评价供复查。少量引用不表示
忽略其余资料；独立动机、少数人的处境、相反经历与时间范围必须影响你的综合判断。
不同人物或不同依据可以分列同一维度，不能用总体评价抹平少数人处境。
M 由你结合全部资料决定，不由评价标签加减计算，也不按例子套固定分数。
程序从冻结原文生成依据卡片，不让你再抄写、摘录或转述来源。不要额外输出 reason、
事实句、人物行为、摘要、引文、分项数值、权重或任何不在 schema 中的字段。
只输出指定 JSON，不输出内部思维过程。
"""
)

_DIMENSIONS = {"friendliness": "友善程度", "trust": "信任程度", "cooperation": "合作意愿"}
_EVALUATIONS = {
    "positive": "偏正向",
    "negative": "偏负向",
    "mixed": "正负并存",
    "unknown": "依据不明确",
}


@dataclass(frozen=True)
class Assessment:
    dimension: str
    evaluation: str
    npc_ids: tuple[str, ...]
    evidence_ids: tuple[str, ...]


@dataclass(frozen=True)
class BoundScore:
    value: float
    assessments: tuple[Assessment, ...]
    canonical_json: str
    wire_manifest_json: str

    def view(self, mode: str) -> dict[str, Any]:
        """Render opinions as opinions, with sources copied from the scoring snapshot."""
        if mode == "limited":
            return {"value": self.value}
        if mode != "full":
            raise ValueError("Unsupported explanation view.")
        state = json.loads(self.canonical_json)
        names = {member["npc_id"]: member["name"] for member in state["members"]}
        descriptions = []
        assessments = []
        wanted: set[str] = set()
        for item in self.assessments:
            description = _DIMENSIONS[item.dimension] + _EVALUATIONS[item.evaluation]
            if set(item.npc_ids) != set(state["scoring_npc_ids"]):
                description = (
                    "涉及" + "、".join(names[npc] for npc in item.npc_ids) + "：" + description
                )
            else:
                description = "全部成员：" + description
            descriptions.append(description)
            assessments.append(
                {
                    "dimension": item.dimension,
                    "evaluation": item.evaluation,
                    "npc_ids": list(item.npc_ids),
                    "npc_names": [names[npc] for npc in item.npc_ids],
                    "evidence_ids": list(item.evidence_ids),
                }
            )
            wanted.update(item.evidence_ids)
        sources = [
            {"path": f"/evidence/{index}", "record": record}
            for index, record in enumerate(state["evidence"])
            if record["id"] in wanted
        ]
        for member_index, member in enumerate(state["members"]):
            for memory_index, record in enumerate(member["memories"]):
                if record["id"] in wanted:
                    sources.append(
                        {
                            "path": f"/members/{member_index}/memories/{memory_index}",
                            "memory_owner_npc_id": member["npc_id"],
                            "memory_owner_name": member["name"],
                            "record": record,
                        }
                    )
        return {
            "version": EXPLANATION_VERSION,
            "batch_id": state["batch_id"],
            "event_id": state["event_id"],
            "epoch": state["epoch"],
            "fact_version": state["fact_version"],
            "value": self.value,
            "reason": "AI关系评价：" + "；".join(descriptions) + "。",
            "assessments": assessments,
            "sources": sources,
            "member_contexts": state["members"],
        }


def _schema(codec: JudgeWire) -> dict[str, Any]:
    schema = ScoreResponse.model_json_schema()
    assessment = schema["$defs"]["ScoreAssessment"]["properties"]
    covered = schema["properties"]["covered_npc_ids"]
    for field in (covered, assessment["npc_ids"]):
        field["items"]["enum"] = sorted(codec.scoring_aliases)
        field["maxItems"] = len(codec.scoring_aliases)
        field["uniqueItems"] = True
    covered["minItems"] = len(codec.scoring_aliases)
    evidence = assessment["evidence_ids"]
    evidence["uniqueItems"] = True
    if codec.evidence_aliases:
        evidence["items"]["enum"] = sorted(codec.evidence_aliases)
    else:
        evidence["items"]["not"] = {}
    return schema


class SourceBoundScorer:
    """Return a read-only candidate score. Never commit it or invoke a second judge."""

    def __init__(self, provider: CompletionProvider) -> None:
        self.provider = provider

    async def evaluate(self, canonical_input: Mapping[str, Any]) -> ModelResult[BoundScore]:
        try:
            codec = encode_goodwill(canonical_input)
            canonical = json.loads(codec.canonical_json)
            roster = canonical["scoring_npc_ids"]
            members = canonical["members"]
            if (
                not roster
                or len(set(roster)) != len(roster)
                or len(members) != len(roster)
                or {member["npc_id"] for member in members} != set(roster)
                or any(
                    not isinstance(member.get("name"), str) or not member["name"].strip()
                    for member in members
                )
            ):
                raise ValueError("A score requires every fixed member's unambiguous context.")
            schema = _schema(codec)
            state = {"canonical_input": json.loads(codec.wire_json)}
        except (KeyError, ValueError, TypeError, OverflowError):
            return ModelResult(
                None,
                "llm",
                "",
                failure=ModelFailure(FailureCode.INVALID_REQUEST, "评分材料无效。"),
            )
        try:
            raw = await self.provider.complete(
                SCORE_ROLE,
                state,
                SCORE_INSTRUCTIONS + "\nJSON_SCHEMA:\n" + json.dumps(schema, ensure_ascii=False),
                schema,
            )
        except TimeoutError:
            return ModelResult(
                None, "llm", "", failure=ModelFailure(FailureCode.TIMEOUT, "评分请求超时。", True)
            )
        except Exception:
            return ModelResult(
                None,
                "llm",
                "",
                failure=ModelFailure(FailureCode.PROVIDER_ERROR, "评分请求不可用。"),
            )
        output = None
        failure = raw.failure
        if failure is None:
            try:
                response = ScoreResponse.model_validate(raw.payload)
                if (
                    set(response.covered_npc_ids) != codec.scoring_aliases
                    or len(set(response.covered_npc_ids)) != len(response.covered_npc_ids)
                    or {item.dimension for item in response.assessments} != set(_DIMENSIONS)
                    or {npc for item in response.assessments for npc in item.npc_ids}
                    != codec.scoring_aliases
                ):
                    raise ValueError("Incomplete or invalid scoring coverage.")
                assessments = []
                for item in response.assessments:
                    if (
                        not set(item.npc_ids) <= codec.scoring_aliases
                        or len(set(item.npc_ids)) != len(item.npc_ids)
                        or not set(item.evidence_ids) <= codec.evidence_aliases
                        or len(set(item.evidence_ids)) != len(item.evidence_ids)
                    ):
                        raise ValueError("An assessment has invalid references.")
                    assessments.append(
                        Assessment(
                            item.dimension,
                            item.evaluation,
                            tuple(codec.alias_to_id[npc] for npc in item.npc_ids),
                            tuple(codec.alias_to_id[evidence] for evidence in item.evidence_ids),
                        )
                    )
                output = BoundScore(
                    response.value,
                    tuple(assessments),
                    codec.canonical_json,
                    json.dumps(codec.audit_manifest(), ensure_ascii=False),
                )
            except (KeyError, ValueError, ValidationError):
                failure = ModelFailure(FailureCode.INVALID_RESPONSE, "评分、评价或来源无效。")
        return ModelResult(
            output,
            raw.provider,
            raw.model,
            raw.usage,
            failure,
            raw.accounting,
            tuple(codec.alias_to_id.items()),
        )
