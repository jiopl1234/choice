"""One AI score with explicit positive, negative and contextual source opinions."""

import json
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import dataclass, replace
from typing import Any, Literal

from jsonschema import ValidationError, validate

from .ai.types import CompletionProvider, FailureCode, ModelFailure, ModelResult, State
from .score_explanation import SCORE_INSTRUCTIONS, BoundScore, SourceBoundScorer

BALANCE_ROLE = "goodwill_judge:source_balance"
BALANCE_VERSION = "source-bound-balance-prototype-1"
_BUCKETS = ("positive_source_refs", "negative_source_refs", "context_source_refs")
BALANCE_INSTRUCTIONS = (
    SCORE_INSTRUCTIONS.replace(
        "evidence_ids 只取\n其中 evidence 和 members.memories 记录的 id。",
        "来源引用只取 schema 中给出的编号；记录来源用 evidence 或 members.memories 的 id，\n"
        "完整人物档案来源用 member: 加该人物 npc_id（包括其 relations、目标、需要和记忆）。",
    ).replace(
        "每项 evidence_ids 选至多6条决定性原始资料，可为空（例如只有人物背景或关系未知）。",
        "每项三个来源列表合计至多6个不同来源，关系未知时可全为空。",
    )
    + """
本次把各项原有的 evidence_ids 拆为三个来源列表，不输出原 evidence_ids 字段。
positive_source_refs 是你认为实质支持该范围正向关系的原文；negative_source_refs
是实质支持负向关系的原文；context_source_refs 只提供背景、未知或限制，不能仅因
中性记录或没有新冲突而将它放进正向列表。这些归类是 AI 意见，不是额外事实认证。
positive 至少列一条正向来源，negative 至少列一条负向来源，mixed 两类都要有来源；
unknown 可只列背景，也可在有限线索尚不能支持整体关系判断时保留相应正负来源。
一条完整记录若确实同时包含正向和负向行动，可以列入两类；不得把同一受恐惧支配
的同意拆成一正一负来满足格式。三个列表合计至多六条不同原文，不生成来源摘要。
人物档案中的真实关系历史可充当相应来源，单独的目标或性格不能当成已发生的行动。
仍只由你结合全部材料决定一个 M，不能按列表长度计分；保留有意义的相反材料。
"""
)


@dataclass(frozen=True)
class SourceReference:
    kind: Literal["evidence", "member_context"]
    id: str


@dataclass(frozen=True)
class EvidenceBalance:
    positive: tuple[SourceReference, ...]
    negative: tuple[SourceReference, ...]
    context: tuple[SourceReference, ...]


@dataclass(frozen=True)
class BalancedScore:
    score: BoundScore
    balances: tuple[EvidenceBalance, ...]

    @property
    def value(self) -> float:
        return self.score.value

    def view(self, mode: str) -> dict[str, Any]:
        result = self.score.view(mode)
        if mode == "full":
            result["version"] = BALANCE_VERSION
            result["support_labels_are_ai_opinions"] = True
            paths: dict[SourceReference, list[str]] = {}
            for source in result["sources"]:
                reference = SourceReference("evidence", source["record"]["id"])
                paths.setdefault(reference, []).append(source["path"])
            for index, member in enumerate(result["member_contexts"]):
                reference = SourceReference("member_context", member["npc_id"])
                paths[reference] = [f"/members/{index}"]

            def render(references: tuple[SourceReference, ...]) -> list[dict[str, Any]]:
                return [{"kind": ref.kind, "id": ref.id, "paths": paths[ref]} for ref in references]

            for item, balance in zip(result["assessments"], self.balances, strict=True):
                item.update(
                    positive_sources=render(balance.positive),
                    negative_sources=render(balance.negative),
                    context_sources=render(balance.context),
                )
        return result


class _BalanceAdapter:
    """Normalize references only after the experimental response passes its contract."""

    def __init__(
        self, provider: CompletionProvider, draft_result: ModelResult[dict[str, Any]] | None = None
    ) -> None:
        self.provider = provider
        self.draft_result = draft_result
        self.balances: tuple[EvidenceBalance, ...] = ()

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        assert isinstance(state, Mapping)
        balanced_schema = deepcopy(dict(schema))
        assessment = balanced_schema["$defs"]["ScoreAssessment"]
        reference = assessment["properties"].pop("evidence_ids")
        allowed = reference["items"].get("enum", [])
        reference["items"] = {
            "type": "string",
            "enum": allowed
            + ["member:" + member["npc_id"] for member in state["canonical_input"]["members"]],
        }
        balanced_schema["$defs"]["BalanceSourceReference"] = reference["items"]
        reference["items"] = {"$ref": "#/$defs/BalanceSourceReference"}
        reference.pop("title", None)
        assessment["required"].remove("evidence_ids")
        for name in _BUCKETS:
            assessment["properties"][name] = deepcopy(reference)
            assessment["required"].append(name)
        raw = self.draft_result or await self.provider.complete(
            BALANCE_ROLE,
            state,
            BALANCE_INSTRUCTIONS
            + "\nJSON_SCHEMA:\n"
            + json.dumps(balanced_schema, ensure_ascii=False),
            balanced_schema,
        )
        if not raw.ok:
            return raw
        try:
            validate(raw.payload, balanced_schema)
            assert raw.payload is not None
            normalized = deepcopy(raw.payload)
            balances = []
            for item in normalized["assessments"]:
                positive, negative, context = (item.pop(name) for name in _BUCKETS)
                references = list(dict.fromkeys([*positive, *negative, *context]))
                if (
                    len(references) > 6
                    or (item["evaluation"] in {"positive", "mixed"} and not positive)
                    or (item["evaluation"] in {"negative", "mixed"} and not negative)
                ):
                    raise ValueError("An opinion lacks its declared supporting sources.")

                def bind(values: list[str]) -> tuple[SourceReference, ...]:
                    return tuple(
                        SourceReference("member_context", value.removeprefix("member:"))
                        if value.startswith("member:")
                        else SourceReference("evidence", value)
                        for value in values
                    )

                balances.append(EvidenceBalance(bind(positive), bind(negative), bind(context)))
                item["evidence_ids"] = [ref for ref in references if not ref.startswith("member:")]
            self.balances = tuple(balances)
        except (ValidationError, ValueError):
            return replace(
                raw,
                payload=None,
                failure=ModelFailure(
                    FailureCode.INVALID_RESPONSE,
                    "评价缺少声明的正负依据或来源结构无效。",
                    attempts=raw.usage.requests,
                ),
            )
        return replace(raw, payload=normalized)

    async def aclose(self) -> None:
        # The external owner retains the provider's lifetime.
        pass


class BalancedSourceBoundScorer:
    """One experimental M request; no world changes, retries or score aggregation."""

    def __init__(self, provider: CompletionProvider) -> None:
        self.provider = provider

    async def evaluate(
        self,
        canonical_input: Mapping[str, Any],
        *,
        draft_result: ModelResult[dict[str, Any]] | None = None,
    ) -> ModelResult[BalancedScore]:
        adapter = _BalanceAdapter(self.provider, draft_result)
        result = await SourceBoundScorer(adapter).evaluate(canonical_input)
        output = None
        if result.ok and result.payload is not None:
            legend = dict(result.output_reference_legend)
            output = BalancedScore(
                result.payload,
                tuple(
                    EvidenceBalance(
                        tuple(replace(ref, id=legend[ref.id]) for ref in balance.positive),
                        tuple(replace(ref, id=legend[ref.id]) for ref in balance.negative),
                        tuple(replace(ref, id=legend[ref.id]) for ref in balance.context),
                    )
                    for balance in adapter.balances
                ),
            )
        return ModelResult(
            output,
            result.provider,
            result.model,
            result.usage,
            result.failure,
            result.accounting,
            result.output_reference_legend,
        )
