"""Offline-first output-format experiment; never selected by game configuration."""

import json
from collections.abc import Mapping
from copy import deepcopy
from dataclasses import replace
from typing import Any

from choice.ai.types import CompletionProvider, FailureCode, ModelFailure, ModelResult, State
from choice.source_balance import BALANCE_INSTRUCTIONS, BALANCE_ROLE
from jsonschema import ValidationError, validate

FORMAT_VERSION = "source-uses-format-prototype-1"
SOURCE_USES_INSTRUCTIONS = (
    BALANCE_INSTRUCTIONS.split("本次把各项原有的 evidence_ids", 1)[0].replace(
        "每项三个来源列表合计至多6个不同来源", "每项 source_uses 至多6个不同来源"
    )
    + """本次每项仅用 source_uses 列出至多六个不同来源，不输出 evidence_ids 或三个来源列表。
每项来源用 source_ref 引用原始编号，uses 列出你赋予它的用途，可以是 positive、
negative、context 中的一种或多种。同一来源只列一次，多种用途写在同一个 uses 中。
positive 是你认为实质支持该范围正向关系的原文，negative 是实质支持负向关系的
原文；context 只提供背景、未知或限制，不能仅因中性记录或没有新冲突而标 positive。
这些归类是 AI 意见，不是额外事实认证。评价为 positive 至少有一个 positive 来源，
negative 至少有一个 negative 来源，mixed 两种都要有；unknown 可只有 context，
也可在有限线索尚不能支持整体关系判断时保留相应 positive 或 negative 用途。
完整记录确实同时包含正负行动时，可同时标 positive 与 negative；不得把同一受恐惧
支配的同意拆成正负用途来满足格式。source_uses 可为空，至多六个不同原文，不生成摘要。
人物档案中的真实关系历史可充当相应来源，单独的目标或性格不能当成已发生的行动。
仍只由你结合全部材料决定一个 M，不能按列表长度计分；保留有意义的相反材料。
"""
)


def format_request(instructions: str, schema: Mapping[str, Any]) -> tuple[str, dict[str, Any]]:
    """Change only the output representation and its instructions, never the input."""
    if not instructions.startswith(BALANCE_INSTRUCTIONS + "\nJSON_SCHEMA:\n"):
        raise ValueError("The experiment requires the current balance instructions.")
    rewritten = deepcopy(dict(schema))
    assessment = rewritten["$defs"]["ScoreAssessment"]
    references = []
    for bucket in ("positive_source_refs", "negative_source_refs", "context_source_refs"):
        references.append(assessment["properties"].pop(bucket))
        assessment["required"].remove(bucket)
    if references[0] != references[1] or references[0] != references[2]:
        raise ValueError("The source buckets must share one reference contract.")
    rewritten["$defs"]["SourceUse"] = {
        "type": "object",
        "additionalProperties": False,
        "properties": {
            "source_ref": references[0]["items"],
            "uses": {
                "type": "array",
                "minItems": 1,
                "maxItems": 3,
                "uniqueItems": True,
                "items": {"type": "string", "enum": ["positive", "negative", "context"]},
            },
        },
        "required": ["source_ref", "uses"],
    }
    assessment["properties"]["source_uses"] = {
        "type": "array",
        "maxItems": references[0]["maxItems"],
        "uniqueItems": True,
        "items": {"$ref": "#/$defs/SourceUse"},
    }
    assessment["required"].append("source_uses")
    return SOURCE_USES_INSTRUCTIONS + "\nJSON_SCHEMA:\n" + json.dumps(
        rewritten, ensure_ascii=False
    ), rewritten


def restore_buckets(payload: Mapping[str, Any], schema: Mapping[str, Any]) -> dict[str, Any]:
    """Preserve every use and the original M; reject rather than trim duplicates."""
    validate(payload, schema)
    restored = deepcopy(dict(payload))
    for item in restored["assessments"]:
        sources = item.pop("source_uses")
        if len({source["source_ref"] for source in sources}) != len(sources):
            raise ValueError("Each source must appear in exactly one entry.")
        for use in ("positive", "negative", "context"):
            item[f"{use}_source_refs"] = [
                source["source_ref"] for source in sources if use in source["uses"]
            ]
    return restored


class SourceUsesCompletion:
    def __init__(self, provider: CompletionProvider) -> None:
        self.provider = provider

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        if role != BALANCE_ROLE:
            raise ValueError("The experiment only changes balance scoring output.")
        rewritten_instructions, rewritten_schema = format_request(instructions, schema)
        raw = await self.provider.complete(role, state, rewritten_instructions, rewritten_schema)
        if not raw.ok:
            return raw
        assert raw.payload is not None
        try:
            payload = restore_buckets(raw.payload, rewritten_schema)
        except (ValidationError, ValueError):
            return replace(
                raw,
                payload=None,
                failure=ModelFailure(
                    FailureCode.INVALID_RESPONSE,
                    "来源用途格式无效或同一来源重复列出。",
                    attempts=raw.usage.requests,
                ),
            )
        return replace(raw, payload=payload)

    async def aclose(self) -> None:
        # Provider lifetime belongs to the experiment runner.
        pass
