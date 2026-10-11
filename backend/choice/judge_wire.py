"""Reversible transport IDs for a complete, frozen goodwill batch.

Canonical inputs remain the domain/storage contract. This codec changes only typed
ID fields and the generated source prefix of member memories, never narrative text.
"""

import base64
import hashlib
import json
from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType
from typing import Any

CODEC_VERSION = "goodwill-wire-v1"
CANONICAL_MAX_BYTES = 2_000_000
WIRE_INSTRUCTIONS = f"""
输入使用 {CODEC_VERSION} 可逆 ID 编码，所有带批次前缀的 ID 仅属于本次冻结输入。
来源前缀与 source_ids 使用相同 ID；保留了全部人物、证据、归属、来源和时间。
evidence_ids 只引用 evidence 或成员 memories 的 id，不能引用仅作为来源的 ID；
covered_npc_ids 使用 scoring_npc_ids 中的 ID。理由使用人物姓名，不要复述技术 ID。
"""
_BATCH_FIELDS = {
    "batch_id",
    "event_id",
    "epoch",
    "fact_version",
    "scoring_npc_ids",
    "evidence",
    "members",
}


def wire_prompt(instructions: str) -> str:
    """The actual encoded goodwill instructions, shared by transport and versioning."""
    return instructions + WIRE_INSTRUCTIONS


def is_evaluation_state(state: object) -> bool:
    """Other roles and legacy arbitrary provider states keep their original contract."""
    return isinstance(state, Mapping) and _BATCH_FIELDS <= state.keys()


def uses_goodwill_wire(role: str, state: object) -> bool:
    """Recognize a wire candidate; encode_goodwill validates its traversed shape."""
    return role.split(":", 1)[0] == "goodwill_judge" and is_evaluation_state(state)


def _json(value: object) -> str:
    return json.dumps(value, ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def _hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8")).hexdigest()


def _records(state: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        *state["evidence"],
        *(item for member in state["members"] for item in member["memories"]),
    ]


def _validate_shape(state: dict[str, Any]) -> None:
    """Validate containers used by the codec, leaving domain semantics to the judge."""
    if not is_evaluation_state(state) or any(
        not isinstance(state[field], list) for field in ("scoring_npc_ids", "evidence", "members")
    ):
        raise ValueError("Expected the frozen batch's ID and record lists.")
    for member in state["members"]:
        if (
            not isinstance(member, dict)
            or not isinstance(member.get("relations"), dict)
            or not isinstance(member.get("memories"), list)
        ):
            raise ValueError("Members require a relation object and memory list.")
    for record in _records(state):
        if (
            not isinstance(record, dict)
            or not isinstance(record.get("text"), str)
            or not isinstance(record.get("npc_ids"), list)
            or not isinstance(record.get("source_ids"), list)
        ):
            raise ValueError("Evidence requires text and owner/source ID lists.")


def _identifiers(state: dict[str, Any]) -> list[str]:
    values = [state["batch_id"], state["event_id"], *state["scoring_npc_ids"]]
    for record in _records(state):
        values.extend([record["id"], *record["npc_ids"], *record["source_ids"]])
    for member in state["members"]:
        values.extend([member["npc_id"], *member["relations"]])
    if any(not isinstance(value, str) or not value for value in values):
        raise ValueError("Batch IDs must be nonempty strings.")
    return list(dict.fromkeys(values))


def _map_state(state: dict[str, Any], mapping: Mapping[str, str]) -> None:
    for field in ("batch_id", "event_id"):
        state[field] = mapping[state[field]]
    state["scoring_npc_ids"] = [mapping[value] for value in state["scoring_npc_ids"]]
    for record in _records(state):
        record["id"] = mapping[record["id"]]
        for field in ("npc_ids", "source_ids"):
            record[field] = [mapping[value] for value in record[field]]
    for member in state["members"]:
        member["npc_id"] = mapping[member["npc_id"]]
        member["relations"] = {mapping[key]: value for key, value in member["relations"].items()}


@dataclass(frozen=True)
class JudgeWire:
    """One immutable request mapping; retries reuse it, concurrent batches never share it."""

    canonical_json: str
    wire_json: str
    alias_to_id: Mapping[str, str]
    evidence_aliases: frozenset[str]
    scoring_aliases: frozenset[str]
    rewritten_prefixes: tuple[tuple[int, int], ...]

    def __post_init__(self) -> None:
        object.__setattr__(self, "alias_to_id", MappingProxyType(dict(self.alias_to_id)))

    def restore_state(self, wire_state: Mapping[str, Any] | None = None) -> dict[str, Any]:
        """Reconstruct all records, original text, owner/source IDs and list order."""
        state: dict[str, Any] = json.loads(
            self.wire_json if wire_state is None else _json(wire_state)
        )
        for member_index, memory_index in self.rewritten_prefixes:
            memory = state["members"][member_index]["memories"][memory_index]
            prefix = f"来源 {memory['source_ids'][0]}；"
            if not memory["text"].startswith(prefix):
                raise ValueError("The generated source prefix changed.")
            memory["text"] = memory["text"][len(prefix) :]
        try:
            _map_state(state, self.alias_to_id)
        except KeyError:
            raise ValueError("An ID does not belong to this frozen request.") from None
        for member_index, memory_index in self.rewritten_prefixes:
            memory = state["members"][member_index]["memories"][memory_index]
            memory["text"] = f"来源 {memory['source_ids'][0]}；{memory['text']}"
        return state

    def restore_response(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        restored = dict(payload)
        for field, eligible in (
            ("evidence_ids", self.evidence_aliases),
            ("covered_npc_ids", self.scoring_aliases),
        ):
            values = payload[field]
            if not isinstance(values, list) or any(
                not isinstance(value, str) or value not in eligible for value in values
            ):
                raise ValueError("A response ID is not eligible in this frozen request.")
            # Preserve duplicates/order for the existing judge's strict validation.
            restored[field] = [self.alias_to_id[value] for value in values]
        return restored

    def audit_manifest(self) -> dict[str, Any]:
        """Local review data, including private IDs; never model input or a public view."""
        canonical = json.loads(self.canonical_json)
        return {
            "codec_version": CODEC_VERSION,
            "batch_id": canonical["batch_id"],
            "event_id": canonical["event_id"],
            "epoch": canonical["epoch"],
            "fact_version": canonical["fact_version"],
            "canonical_sha256": _hash(self.canonical_json),
            "wire_sha256": _hash(self.wire_json),
            "alias_to_id": dict(self.alias_to_id),
            "rewritten_prefixes": [list(pair) for pair in self.rewritten_prefixes],
        }


def encode_goodwill(state: Mapping[str, Any]) -> JudgeWire:
    """Encode a validated canonical snapshot without removing any material.

    The provider first applies its bounded JSON/credential checks. This function is
    also deterministic so an auditor can reconstruct the manifest from that snapshot.
    """
    canonical_json = _json(state)
    if len(canonical_json.encode("utf-8")) > CANONICAL_MAX_BYTES:
        raise ValueError("Canonical judge input exceeds the codec size ceiling.")
    canonical: dict[str, Any] = json.loads(canonical_json)
    _validate_shape(canonical)
    identifiers = _identifiers(canonical)
    records = _records(canonical)
    npc_ids = {
        *canonical["scoring_npc_ids"],
        *(member["npc_id"] for member in canonical["members"]),
        *(identity for record in records for identity in record["npc_ids"]),
        *(identity for member in canonical["members"] for identity in member["relations"]),
    }
    evidence_ids = {record["id"] for record in records}
    # A 128-bit fingerprint makes otherwise identical sequential aliases distinct
    # across batches. It is a collision-resistant binding, not authentication.
    namespace = base64.urlsafe_b64encode(hashlib.sha256(canonical_json.encode()).digest()[:16])
    prefix = namespace.decode("ascii").rstrip("=")
    counts = {"n": 0, "e": 0, "s": 0}
    id_to_alias: dict[str, str] = {}
    for identity in identifiers:
        kind = "n" if identity in npc_ids else "e" if identity in evidence_ids else "s"
        counts[kind] += 1
        id_to_alias[identity] = f"{prefix}.{kind}{counts[kind]}"
    if set(id_to_alias.values()) & set(identifiers):
        raise ValueError("Canonical and wire ID namespaces overlap.")
    wire: dict[str, Any] = json.loads(canonical_json)
    rewritten: list[tuple[int, int]] = []
    for member_index, member in enumerate(wire["members"]):
        for memory_index, memory in enumerate(member["memories"]):
            sources = memory["source_ids"]
            if sources:
                source_prefix = f"来源 {sources[0]}；"
                if memory["text"].startswith(source_prefix):
                    rewritten.append((member_index, memory_index))
                    memory["text"] = memory["text"][len(source_prefix) :]
    _map_state(wire, id_to_alias)
    for member_index, memory_index in rewritten:
        memory = wire["members"][member_index]["memories"][memory_index]
        memory["text"] = f"来源 {memory['source_ids'][0]}；{memory['text']}"
    return JudgeWire(
        canonical_json,
        _json(wire),
        {alias: identity for identity, alias in id_to_alias.items()},
        frozenset(id_to_alias[identity] for identity in evidence_ids),
        frozenset(id_to_alias[identity] for identity in canonical["scoring_npc_ids"]),
        tuple(rewritten),
    )
