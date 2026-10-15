"""Explicit fixed fact-review replies for non-semantic runtime fixtures."""

from collections.abc import Mapping
from typing import Any

from choice.ai.types import State


def grounded_payload(state: State) -> dict[str, Any]:
    """Reference the submitted canonical batch without inventing a second score."""
    assert isinstance(state, Mapping)
    canonical = state["canonical_input"]
    assert isinstance(canonical, Mapping)
    assert set(state["draft"]) == {"reason", "evidence_ids", "covered_npc_ids"}
    assert "value" not in state["draft"] and "m" not in canonical
    return {
        "verdict": "grounded",
        "reason": "固定测试事实审校，仅用于验证运行机制，不代表真实语义质量。",
        "evidence_ids": [canonical["evidence"][0]["id"]],
        "covered_npc_ids": list(canonical["scoring_npc_ids"]),
        "evidence_paths": ["/evidence/0"],
        "checks": [
            {
                "quote": state["draft"]["reason"],
                "evidence_paths": ["/evidence/0"],
                "basis": "固定机制替身：仅验证契约和采用链，不代表真实事实判断。",
                "status": "supported",
            }
        ],
    }
