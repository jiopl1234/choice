"""A single AI M proposal, admitted only when its declared directional sources pass."""

import hashlib
import json
from collections.abc import Mapping
from typing import Any

from jsonschema import ValidationError

from .ai._validation import validate_output
from .ai.types import (
    CompletionProvider,
    FailureCode,
    ModelCallCancelled,
    ModelFailure,
    ModelResult,
    State,
)
from .judging import EvaluationBatch, GoodwillJudgment, Judge, _workflow_result, evaluation_input
from .polarity_review import POLARITY_INSTRUCTIONS, POLARITY_ROLE, PolarityReviewer
from .source_balance import BALANCE_INSTRUCTIONS, BALANCE_ROLE, BalancedSourceBoundScorer

REVIEWED_VERSION = "source-reviewed-score-v1"
BALANCE_PROMPT_VERSION = (
    BALANCE_ROLE + "-" + hashlib.sha256(BALANCE_INSTRUCTIONS.encode()).hexdigest()[:16]
)
POLARITY_PROMPT_VERSION = (
    POLARITY_ROLE + "-" + hashlib.sha256(POLARITY_INSTRUCTIONS.encode()).hexdigest()[:16]
)


class _ReviewObserver:
    """Retain an explicit rejection even if a later source request fails technically."""

    def __init__(self, provider: CompletionProvider) -> None:
        self.provider = provider
        self.rejected = False
        self.invalid = False

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        raw = await self.provider.complete(role, state, instructions, schema)
        if raw.failure is not None and raw.failure.code == FailureCode.INVALID_RESPONSE:
            self.invalid = True
        if raw.ok:
            try:
                validate_output(schema, raw.payload)
            except (ValueError, TypeError, ValidationError):
                self.invalid = True
            else:
                assert raw.payload is not None
                self.rejected |= any(
                    check["status"] != "supported" for check in raw.payload["checks"].values()
                )
        return raw

    async def aclose(self) -> None:
        pass


class SourceReviewedJudge(Judge):
    """Do not repair or resample M; rejection leaves the existing game M pending."""

    async def evaluate(
        self, batch: EvaluationBatch, *, draft_result: ModelResult[dict[str, Any]] | None = None
    ) -> ModelResult[GoodwillJudgment]:
        draft = await BalancedSourceBoundScorer(self.provider).evaluate(
            evaluation_input(batch), draft_result=draft_result
        )
        if not draft.ok:
            return ModelResult(
                None,
                draft.provider,
                draft.model,
                draft.usage,
                draft.failure,
                draft.accounting,
                draft.output_reference_legend,
            )
        assert draft.payload is not None
        candidate = draft.payload
        canonical = json.loads(candidate.score.canonical_json)
        questions = []
        question_keys: set[tuple[str, str, frozenset[str], str, str]] = set()
        for index, (assessment, balance) in enumerate(
            zip(candidate.score.assessments, candidate.balances, strict=True)
        ):
            if (balance.positive or balance.negative) and len(assessment.npc_ids) < 2:
                # A single person's background may be unknown/contextual, but
                # cannot establish a relationship inside a one-person scope.
                # Reject the unchanged draft before sending any source reviews.
                return ModelResult(
                    None,
                    draft.provider,
                    draft.model,
                    draft.usage,
                    ModelFailure(
                        FailureCode.UNGROUNDED_RESPONSE,
                        "关系依据只列出一名成员，未涵盖关系双方，等待新事实。",
                    ),
                    draft.accounting,
                    draft.output_reference_legend,
                )
            for polarity, sources in (
                ("positive", balance.positive),
                ("negative", balance.negative),
            ):
                for source_index, source in enumerate(sources):
                    claim_key = (
                        assessment.dimension,
                        polarity,
                        frozenset(assessment.npc_ids),
                        source.kind,
                        source.id,
                    )
                    # This batch shares one frozen background. Repeated identical
                    # claims need one opinion, not another independent sample.
                    # A different listing order does not change the member scope;
                    # keep the first claim's order in its request and explanation.
                    if claim_key in question_keys:
                        continue
                    question_keys.add(claim_key)
                    questions.append(
                        {
                            "id": f"a{index:02}-{polarity}.s{source_index}",
                            "dimension": assessment.dimension,
                            "polarity": polarity,
                            "npc_ids": list(assessment.npc_ids),
                            "selected_sources": [{"kind": source.kind, "id": source.id}],
                        }
                    )
        if not questions:
            return ModelResult(
                None,
                draft.provider,
                draft.model,
                draft.usage,
                ModelFailure(
                    FailureCode.UNGROUNDED_RESPONSE,
                    "评分只列出未知或背景，缺少可复核的关系依据，等待新事实。",
                ),
                draft.accounting,
                draft.output_reference_legend,
            )
        observer = _ReviewObserver(self.provider)
        review = None
        if questions:
            try:
                review = await PolarityReviewer(observer).evaluate_individually(
                    canonical, questions, max_concurrency=4
                )
            except ModelCallCancelled as error:
                raise ModelCallCancelled(
                    _workflow_result(draft, error.result, None, error.result.failure),
                    role=POLARITY_ROLE,
                ) from error
            if observer.rejected:
                return _workflow_result(
                    draft,
                    review,
                    None,
                    ModelFailure(
                        FailureCode.UNGROUNDED_RESPONSE,
                        "评分的正负关系依据未通过逐项复核，等待新事实。",
                    ),
                )
            if observer.invalid:
                return _workflow_result(
                    draft,
                    review,
                    None,
                    ModelFailure(
                        FailureCode.INVALID_RESPONSE, "来源复核返回了无效回答，评分未采用。"
                    ),
                )
            if not review.ok:
                return _workflow_result(draft, review, None, review.failure)
        explanation = candidate.view("full")
        explanation["version"] = REVIEWED_VERSION
        explanation["source_review"] = {
            "status": "supported" if questions else "not_applicable",
            "scope": "declared_directional_sources_only",
            "opinions_are_not_fact_certificates": True,
            "checks": {},
        }
        if review is not None:
            assert review.payload is not None
            source_paths = {source["path"] for source in explanation["sources"]}
            for identity, check in review.payload.view()["checks"].items():
                references = []
                for source in check["basis_sources"]:
                    references.append(
                        {
                            "kind": source["kind"],
                            "id": source["id"],
                            "paths": [o["path"] for o in source["occurrences"]],
                        }
                    )
                    if source["kind"] == "evidence":
                        for occurrence in source["occurrences"]:
                            if occurrence["path"] not in source_paths:
                                rendered = dict(occurrence)
                                if occurrence["path"].startswith("/members/"):
                                    owner = canonical["members"][
                                        int(occurrence["path"].split("/")[2])
                                    ]
                                    rendered.update(
                                        memory_owner_npc_id=owner["npc_id"],
                                        memory_owner_name=owner["name"],
                                    )
                                explanation["sources"].append(rendered)
                                source_paths.add(occurrence["path"])
                explanation["source_review"]["checks"][identity] = {
                    **{k: check[k] for k in ("claim", "status", "basis_kind")},
                    "basis_sources": references,
                }
        judgment = GoodwillJudgment(
            batch.batch_id,
            batch.event_id,
            batch.epoch,
            batch.fact_version,
            candidate.value,
            explanation["reason"],
            tuple(dict.fromkeys(source["record"]["id"] for source in explanation["sources"])),
            batch.scoring_npc_ids,
            json.dumps(explanation, ensure_ascii=False),
        )
        if review is not None:
            return _workflow_result(draft, review, judgment)
        return ModelResult(
            judgment,
            draft.provider,
            draft.model,
            draft.usage,
            None,
            draft.accounting,
            draft.output_reference_legend,
        )
