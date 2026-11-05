"""Lossless grounding transport, with draft prose and transport namespaces separate."""

import base64
import hashlib
import json
import re
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

from .judge_wire import CANONICAL_MAX_BYTES, JudgeWire, encode_goodwill, is_evaluation_state

CODEC_VERSION = "grounding-wire-v2"
WIRE_INSTRUCTIONS = f"""
输入使用 {CODEC_VERSION} 无损传输编码；canonical_input 保留全部材料与原列表顺序。
draft.reason 和所有叙述原文不改写。原稿短号只按 draft_reference_legend 的键解释，
其值是本次传输 ID；即使原稿短号与传输 ID 同名，也不能交换这两个命名空间。
narrative_reference_bridge 仅连接原文中的原 ID 与传输 ID，不新增事实。
unresolved_reference_aliases 是未在 canonical_input 中出现的旧引用绑定，非成员，
不能作为证据、评分人物或路径导航。引用索引与上述桥接均不是证据路径。
evidence_ids 仅使用实际记录的传输 ID，covered_npc_ids 仅使用 scoring_npc_ids。
evidence_paths 相对于 canonical_input 的 /evidence 或 /members；关系键使用传输 ID，
按 JSON Pointer 的 ~0/~1 转义，不加 /canonical_input 或导航字段前缀。
checks.quote 必须逐字覆盖原稿，不解码、改写或替换其中任何短号。
draft_coverage_index 是按原文顺序机械切分的覆盖清单，拼接严格等于 draft.reason。
它只帮助避免漏段，不是证据，也不代表语义上的独立断言。按全文理解引语、主语、
时间及限定；可继续拆分或合并相邻片段。每条片段的全部文字都必须被 checks.quote
覆盖，包括末尾的综合评价；核对完最后一条后，再给总体结论。不要引用此清单作证据。
"""
_FIELDS = {
    "canonical_input",
    "draft",
    "draft_reference_legend",
    "member_reference_index",
    "source_reference_index",
}
_ADDED = {"narrative_reference_bridge", "unresolved_reference_aliases", "draft_coverage_index"}


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def wire_prompt(instructions: str) -> str:
    """Static transport contract shared by actual requests and persisted policy labels."""
    return instructions + WIRE_INSTRUCTIONS


def uses_grounding_wire(role: str, state: object) -> bool:
    return (
        role.split(":", 1)[0] == "goodwill_grounding"
        and isinstance(state, Mapping)
        and _FIELDS <= state.keys()
        and is_evaluation_state(state["canonical_input"])
    )


def _parts(pointer: str) -> list[str]:
    if not isinstance(pointer, str) or not pointer.startswith("/"):
        raise ValueError("Expected a canonical-relative JSON pointer.")
    parts = pointer[1:].split("/")
    if any(re.search(r"~(?![01])", part) for part in parts):
        raise ValueError("Invalid JSON pointer escape.")
    return [part.replace("~1", "/").replace("~0", "~") for part in parts]


def _pointer(parts: list[str]) -> str:
    return "/" + "/".join(part.replace("~", "~0").replace("/", "~1") for part in parts)


def _resolve(state: Any, parts: list[str]) -> None:
    if not parts or parts[0] not in {"evidence", "members"}:
        raise ValueError("Navigation is not evidence.")
    for part in parts:
        if isinstance(state, list):
            if not part.isascii() or not part.isdecimal() or str(int(part)) != part:
                raise ValueError("Invalid list index.")
            index = int(part)
            if index >= len(state):
                raise ValueError("A path does not exist in this input.")
            state = state[index]
        elif isinstance(state, dict) and part in state:
            state = state[part]
        else:
            raise ValueError("A path does not exist in this input.")


def _strings(value: Any) -> list[str]:
    if isinstance(value, str):
        return [value]
    if isinstance(value, dict):
        return [item for key, child in value.items() for item in [key, *_strings(child)]]
    if isinstance(value, list):
        return [item for child in value for item in _strings(child)]
    return []


def _coverage_index(reason: str) -> list[str]:
    """Bounded, lossless navigation only; punctuation does not identify facts."""
    parts: list[str] = []
    start = 0
    for boundary in re.finditer(r"[。！？；;!?\n]+[”’」』]*", reason):
        part = reason[start : boundary.end()]
        if part.strip():
            parts.append(part)
            start = boundary.end()
    tail = reason[start:]
    if tail.strip() or not parts:
        if tail:
            parts.append(tail)
    else:
        parts[-1] += tail
    # Coalesce unusually dense punctuation rather than discard trailing text.
    group_size = max(1, (len(parts) + 31) // 32)
    return [
        "".join(parts[index : index + group_size]) for index in range(0, len(parts), group_size)
    ]


# Visible-output allowances, in tokens, derived from the response contract rather
# than measured: the summary (reason of at most 200 characters, at most six IDs and
# paths, verdict); one check (at most six paths, a basis of at most 80 characters,
# status; its quote is counted with the draft); and one covered_npc_ids entry. The
# quotes copy the whole draft, counted as one token per character.
_REVIEW_OUTPUT_TOKENS = 512
_CHECK_OUTPUT_TOKENS = 256
_MEMBER_OUTPUT_TOKENS = 8
_MAX_CHECKS = 128  # GroundingVerdict.checks max_length


def review_output_estimate(state: Mapping[str, Any]) -> int:
    """Estimate one complete review's visible output from its draft and fixed roster."""
    reason = state["draft"]["reason"]
    # Claims are reviewed clause by clause, so count sentence and clause pieces.
    pieces = [part for part in re.split(r"[。！？；;!?\n，,]+", reason) if part.strip()]
    checks = min(_MAX_CHECKS, max(1, len(pieces)))
    members = len(state["canonical_input"]["scoring_npc_ids"])
    return (
        _REVIEW_OUTPUT_TOKENS
        + checks * _CHECK_OUTPUT_TOKENS
        + len(reason)
        + members * _MEMBER_OUTPUT_TOKENS
    )


@dataclass(frozen=True)
class GroundingWire:
    canonical_json: str
    wire_json: str
    canonical_codec: JudgeWire
    unresolved_alias_to_id: Mapping[str, str]

    def __post_init__(self) -> None:
        object.__setattr__(
            self, "unresolved_alias_to_id", MappingProxyType(dict(self.unresolved_alias_to_id))
        )

    def restore_state(self, wire_state: Mapping[str, Any] | None = None) -> dict[str, Any]:
        state: dict[str, Any] = json.loads(
            self.wire_json if wire_state is None else _json(wire_state)
        )
        reverse = {**self.canonical_codec.alias_to_id, **self.unresolved_alias_to_id}
        try:
            state["canonical_input"] = self.canonical_codec.restore_state(state["canonical_input"])
            for field in ("evidence_ids", "covered_npc_ids"):
                state["draft"][field] = [
                    self.canonical_codec.alias_to_id[item] for item in state["draft"][field]
                ]
            state["draft_reference_legend"] = {
                key: reverse[value] for key, value in state["draft_reference_legend"].items()
            }
            state["source_reference_index"] = {
                self.canonical_codec.alias_to_id[key]: value
                for key, value in state["source_reference_index"].items()
            }
        except KeyError:
            raise ValueError("An ID does not belong to this frozen request.") from None
        for field in _ADDED:
            state.pop(field)
        return state

    def response_schema(self, schema: Mapping[str, Any]) -> dict[str, Any]:
        wire_schema: dict[str, Any] = json.loads(_json(schema))
        # Narrow typed IDs only. Canonical schema and semantic validation are unchanged.
        for field, eligible in (
            ("evidence_ids", self.canonical_codec.evidence_aliases),
            ("covered_npc_ids", self.canonical_codec.scoring_aliases),
        ):
            items = wire_schema["properties"][field]["items"]
            if eligible:
                items["enum"] = sorted(eligible)
            else:
                items["not"] = {}  # An empty record list can only return no record IDs.
        return wire_schema

    def prompt(self, instructions: str, schema: Mapping[str, Any]) -> str:
        transport_instructions = WIRE_INSTRUCTIONS
        if any(
            "source_relation" in schema.get("$defs", {}).get(name, {}).get("properties", {})
            for name in ("WitnessCheck", "BoundCheck")
        ):
            # This opt-in response reports relations; the server computes its aggregate.
            transport_instructions = transport_instructions.replace(
                "核对完最后一条后，再给总体结论。",
                "核对完最后一条后只输出逐段 source_relation，不另写总体结论。",
            )
        return instructions + transport_instructions + "\nJSON_SCHEMA:\n" + _json(schema)

    def restore_response(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        state = json.loads(self.wire_json)["canonical_input"]

        def restore_path(pointer: str) -> str:
            parts = _parts(pointer)
            _resolve(state, parts)
            if len(parts) >= 4 and parts[0] == "members" and parts[2] == "relations":
                parts[3] = self.canonical_codec.alias_to_id[parts[3]]
            return _pointer(parts)

        restored = self.canonical_codec.restore_response(payload)
        restored["evidence_paths"] = [restore_path(path) for path in payload["evidence_paths"]]
        restored["checks"] = [
            {**check, "evidence_paths": [restore_path(path) for path in check["evidence_paths"]]}
            for check in payload["checks"]
        ]
        for check in restored["checks"]:
            if "source_excerpts" in check:
                check["source_excerpts"] = [
                    {**excerpt, "evidence_path": restore_path(excerpt["evidence_path"])}
                    for excerpt in check["source_excerpts"]
                ]
        return restored

    def audit_manifest(self) -> dict[str, Any]:
        original = json.loads(self.canonical_json)
        wire = json.loads(self.wire_json)
        return {
            "codec_version": CODEC_VERSION,
            "canonical_sha256": _hash(self.canonical_json),
            "wire_sha256": _hash(self.wire_json),
            "canonical_codec": self.canonical_codec.audit_manifest(),
            "draft_reference_legend": original["draft_reference_legend"],
            "unresolved_alias_to_id": dict(self.unresolved_alias_to_id),
            "unresolved_eligibility": "nonmember_not_evidence_not_path_navigation",
            "narrative_reference_bridge": wire["narrative_reference_bridge"],
        }


def encode_grounding(state: Mapping[str, Any]) -> GroundingWire:
    canonical_json = _json(state)
    if len(canonical_json.encode("utf-8")) > CANONICAL_MAX_BYTES:
        raise ValueError("Canonical grounding input exceeds the codec size ceiling.")
    outer: dict[str, Any] = json.loads(canonical_json)
    if not _FIELDS <= outer.keys() or _ADDED & outer.keys():
        raise ValueError("Expected a complete grounding input without transport fields.")
    codec = encode_goodwill(outer["canonical_input"])
    mapping = {identity: alias for alias, identity in codec.alias_to_id.items()}
    legend = outer["draft_reference_legend"]
    if not isinstance(legend, dict) or any(
        not isinstance(value, str) or not value for value in legend.values()
    ):
        raise ValueError("Expected a string reference legend.")
    unresolved = list(dict.fromkeys(value for value in legend.values() if value not in mapping))
    namespace = base64.urlsafe_b64encode(hashlib.sha256(canonical_json.encode()).digest()[:16])
    prefix = namespace.decode("ascii").rstrip("=")
    auxiliary = {identity: f"{prefix}.u{index}" for index, identity in enumerate(unresolved, 1)}
    if set(auxiliary.values()) & (set(mapping) | set(mapping.values()) | set(legend.values())):
        raise ValueError("Unresolved and transport ID namespaces overlap.")
    try:
        for field in ("evidence_ids", "covered_npc_ids"):
            outer["draft"][field] = [mapping[item] for item in outer["draft"][field]]
        outer["source_reference_index"] = {
            mapping[key]: value for key, value in outer["source_reference_index"].items()
        }
    except KeyError:
        raise ValueError("A typed grounding ID is absent from the frozen input.") from None
    outer["canonical_input"] = json.loads(codec.wire_json)
    outer["draft_reference_legend"] = {
        key: mapping[value] if value in mapping else auxiliary[value]
        for key, value in legend.items()
    }
    # Only literal IDs still present after typed encoding need a prose bridge.
    retained = _strings(outer)
    outer["narrative_reference_bridge"] = {
        identity: alias
        for identity, alias in mapping.items()
        if any(identity in text for text in retained)
    }
    outer["unresolved_reference_aliases"] = list(auxiliary.values())
    outer["draft_coverage_index"] = _coverage_index(outer["draft"]["reason"])
    return GroundingWire(
        canonical_json,
        _json(outer),
        codec,
        {alias: identity for identity, alias in auxiliary.items()},
    )
