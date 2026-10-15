"""Source-bound opinion review; never decides M or changes the game itself."""

import asyncio
import json
from collections.abc import Iterator, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Literal

from jsonschema import ValidationError

from .ai._validation import validate_output
from .ai.types import (
    CompletionProvider,
    FailureCode,
    ModelAccounting,
    ModelCallCancelled,
    ModelFailure,
    ModelResult,
    ModelUsage,
)
from .judge_wire import JudgeWire, encode_goodwill

POLARITY_ROLE = "goodwill_grounding:polarity_batch_probe"
REVIEW_VERSION = "source-polarity-review-8"
POLARITY_INSTRUCTIONS = (
    "你复核同一事件的一组独立来源支持问题，"
    """不评分、不改写 M，也不判定事件胜负。
questions 中每项有各自 id、claim 和 focused_sources；逐项独立核对，不让一项
的正确或错误替代其他项。checks 必须包含每个问题 id 对应的复核结果。
relationship_members 原样列出本题 claim.npc_ids 对应的姓名和编号，便于核对范围；
它仅是完整人物资料的导航，不增加人物行为或关系结论。
canonical_input 是完整冻结背景；其中 ID 为本次无损传输编号。focused_sources
按原文机械复制 claim.selected_source_refs 指向的记录或档案，不新增事实。
核对这些选定来源，结合完整背景，是否实质支持 claim.npc_ids 所指人物关系在
claim.dimension 维度的 claim.polarity 方向。positive 指友善、信任或自愿合作的
正向关系依据，negative 指对应负向依据。不能拿群体气氛替代实际人际关系。
claim.npc_ids 限定本项评价的关系范围，不等于整个事件的固定成员名单。不能仅因
记录持有人属于该范围，就把他与范围外另一人的经历认证为范围内关系的依据。
例如评价甲、乙、丙彼此的信任时，丁曾对甲失约，单凭这段原文不支持甲乙丙
彼此信任的负向判断，即使丁也属于同一事件。背景中甲乙丙另有冲突，不能补成
这条丁甲来源本身的支持。该经历仍可影响完整事件的综合判断，不应删掉背景。
若原文明确记载当事人因此对某组人的普遍态度，再核对该态度真正指向的人物；
不要自行补出从对某一人失望到对其他人普遍不信任的迁移。人数多或人物部分重合
都不免除这项范围核对。范围确实不符时用 unsupported/wrong_people_or_time；
原文人物指向真正不清时保留 uncertain，不靠背景中其他来源替代选定来源。
本题只核对选定来源对范围内具体关系的局部贡献，不要求每一条来源单独证明
整组的全部关系。例如范围是甲、乙、丙，原文明记乙对甲失约，可支持甲乙之间
信任的负向依据；丙没出现在这条记录中，不构成人物范围错误，也不能据此声称
丙曾失约或甲乙丙全部互不信任。只要实际关系双方在范围内，继续按该关系核对
维度和方向；一条来源不必涉及名单内所有人。本项支持不等于整组判断已充分，
更不代表所有成员已经被逐一评估；完整评分仍须另外考虑全部人物和背景。

supported：所选原文有实际相关的人际行动、关系历史或真实意愿，背景没有使该
方向解释失去依据。unsupported：这些来源不支持指定方向，不表示相反方向成立。
uncertain：行为归属、动机或解释有真实歧义；明显无关的记录不必用 uncertain 兜底。
只在背景别处找到依据，不能让一条本来不相关的选定来源变成 supported。
一条完整记录可以同时包含真实的正负经历；不要因为同时存在反向行动就抹去其
确有的正向部分，也不要将同一外在表态和真实恐惧动机当作两份独立的正负依据。
区分记录持有人、行动者和承受者；听见、看见、不知事情是否解决，不自动意味着
承担解决义务。恐惧属于真实意愿背景，但不证明另一具体人实施过威胁。
过去与现在、意向与完成、旁观与参与须分清；背景可以否定不成立的来源解释。

示例：按约替邻居照看猫，确已完成，可支持正向合作；只是看见邻居乘电梯，
未有相关互动，不单独支持彼此信任改善；明确拒绝被对方接受，不单独支持敌意。

basis_kind 只给依据类别，仍是 AI 复核意见：direct_relationship_action 实际人际行动；
actual_motive_or_history 真实动机或历史；background_only 中性或背景；
wrong_people_or_time 人物或时间范围不符；insufficient_or_ambiguous 依据不足或有歧义。
basis_refs 可引用背景中的决定性原始记录 id，或 member: 加人物 npc_id 指向完整档案。
只输出 checks 对象，每个问题 id 下分别给 status、basis_kind、basis_refs；不输出
总体结论、事实摘要、自由理由或内部思维过程。

补充：用完整背景消解选定原文的指代，不等于用其他经历替换选定来源。第一人称、
代词和省略的同伴，须结合记录归属、source_ids，以及明确描述同一次经历的原始
记录确定。若这些联系已经明确参与者，不能仅因选定摘录没重复姓名就判人物范围
错误；同一经历的记忆副本也不因重复转述而变成另一人的行动。原文明说只是旁观，或背景实际讲的是另一次经历时，不要强行补出参与关系。
尚有多个合理指代时，逐一检查这些可能解释是否会改变本题答案：若实际人际
行动确定发生，所有可能的关系双方都在 claim.npc_ids 范围内，而且每种解释
都支持指定维度和方向，身份未唯一确定不否定这条局部贡献；不能据此声称每位
候选都参与，也不表示整个范围的全部关系已充分证明。若某种合理解释的关系
双方落在范围外，或不支持指定方向，才因这种未解决的歧义保留 uncertain。
消解人物后仍须核对维度和方向；参与同一场景不自动证明信任、友善或自愿合作。
"""
    + """
补充身份核对规则：scoring_npc_ids 和 members 是本次被评价的名单，不是现实世界
所有人的封闭名册。原文的“邻居”“有人”“大家”可能包含名单外的人；同属社区、
名单人数很多、记录持有人在名单内，都不证明未具名的另一方也在名单内。
原始记录的 npc_ids 和 source_ids 要按其实际来源理解；记忆归属或来源持有人
不会自动给原文未指明的行动者补上身份，也不表示记录列全了所有参与者。
先依据原文和明确关联同一次经历的背景确定实际关系双方及可能的身份范围，
再判断这些关系是否属于 claim.npc_ids。这项要求对正向善意与负向经历相同。
若合理解释仍包含名单或评价范围外的人，身份归属用 uncertain 保留歧义；明确
指向范围外则用 unsupported/wrong_people_or_time。个人曾被善待、愿意合作或
有过协商经历，不等于这段经历已发生在当前指定关系内。评价范围只有持有人时，
也不能将其与另一人的互动当作这个范围内部的关系。
仍保留既有的局部贡献规则：若同一次经历的明确背景已把所有合理参与者限制在
评价范围内，且各种解释均支持指定方向，即使不能唯一确定姓名，也可以支持
该局部贡献。不要求一条来源涵盖全组所有人，不因存在其他陌生经历抹去这条
已明确的关系行动；反过来，也不能用别处的关系替选定来源补人物。
"""
)


def _source_index(state: Mapping[str, Any]) -> dict[tuple[str, str], list[dict[str, Any]]]:
    records: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for i, record in enumerate(state["evidence"]):
        records.setdefault(("evidence", record["id"]), []).append(
            {"path": f"/evidence/{i}", "record": record}
        )
    for i, member in enumerate(state["members"]):
        records[("member_context", member["npc_id"])] = [
            {"path": f"/members/{i}", "record": member}
        ]
        for j, record in enumerate(member["memories"]):
            records.setdefault(("evidence", record["id"]), []).append(
                {"path": f"/members/{i}/memories/{j}", "record": record}
            )
    return records


def _schema(references: Sequence[str], identifiers: Sequence[str]) -> dict[str, Any]:
    unit = {
        "type": "object",
        "additionalProperties": False,
        "required": ["status", "basis_kind", "basis_refs"],
        "properties": {
            "status": {"type": "string", "enum": ["supported", "unsupported", "uncertain"]},
            "basis_kind": {
                "type": "string",
                "enum": [
                    "direct_relationship_action",
                    "actual_motive_or_history",
                    "background_only",
                    "wrong_people_or_time",
                    "insufficient_or_ambiguous",
                ],
            },
            "basis_refs": {
                "type": "array",
                "maxItems": 4,
                "uniqueItems": True,
                "items": {"type": "string", "enum": sorted(references)},
            },
        },
    }
    return {
        "type": "object",
        "additionalProperties": False,
        "required": ["checks"],
        "$defs": {"UnitReview": unit},
        "properties": {
            "checks": {
                "type": "object",
                "additionalProperties": False,
                "required": list(identifiers),
                "properties": {
                    identity: {"$ref": "#/$defs/UnitReview"} for identity in identifiers
                },
            }
        },
    }


@dataclass(frozen=True)
class PolarityReview:
    """AI support opinions with frozen provenance; not a fact certificate or M."""

    canonical_json: str
    claims_json: str
    checks_json: str
    request_mode: Literal["batch", "individual"] = "batch"
    request_concurrency: int = 1

    def view(self) -> dict[str, Any]:
        canonical = json.loads(self.canonical_json)
        claims = json.loads(self.claims_json)
        checks = json.loads(self.checks_json)
        records = _source_index(canonical)
        rendered = {}
        for claim in claims:
            answer = checks[claim["id"]]
            basis = []
            for ref in answer["basis_refs"]:
                basis.append({**ref, "occurrences": records[(ref["kind"], ref["id"])]})
            rendered[claim["id"]] = {
                "claim": claim,
                "status": answer["status"],
                "basis_kind": answer["basis_kind"],
                "basis_sources": basis,
            }
        return {
            "version": REVIEW_VERSION,
            "request_mode": self.request_mode,
            "request_concurrency": self.request_concurrency,
            **{key: canonical[key] for key in ("batch_id", "event_id", "epoch", "fact_version")},
            "checks": rendered,
            "all_supported": all(check["status"] == "supported" for check in checks.values()),
            "opinions_are_not_fact_certificates": True,
        }


@dataclass(frozen=True)
class _PreparedReview:
    codec: JudgeWire
    claims_json: str
    state: dict[str, Any]
    schema: dict[str, Any]


@dataclass(frozen=True)
class FrozenPolarityInput(Mapping[str, Any]):
    """Send the original wire state; keep canonical questions for the local audit."""

    canonical_json: str
    claims_json: str
    wire_json: str
    reference_legend: tuple[tuple[str, str], ...]

    def __getitem__(self, key: str) -> Any:
        return json.loads(self.wire_json)[key]

    def __iter__(self) -> Iterator[str]:
        return iter(("canonical_input", "questions"))

    def __len__(self) -> int:
        return 2

    def audit_input(self) -> dict[str, Any]:
        return {
            "canonical_input": json.loads(self.canonical_json),
            "questions": json.loads(self.claims_json),
        }


def _prepare_review(
    canonical_input: Mapping[str, Any],
    claims: Sequence[Mapping[str, Any]],
    *,
    question_limit: int,
    single_source: bool = False,
) -> _PreparedReview:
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
        raise ValueError("Review needs every fixed member's original context.")
    frozen_claims = json.loads(json.dumps(list(claims), ensure_ascii=False, allow_nan=False))
    if not 1 <= len(frozen_claims) <= question_limit:
        raise ValueError("Review question count is outside the supported limit.")
    wire = json.loads(codec.wire_json)
    id_to_alias = {original: alias for alias, original in codec.alias_to_id.items()}
    names = {member["npc_id"]: member["name"] for member in members}
    records = {
        "member:" + identity if kind == "member_context" else identity: occurrences
        for (kind, identity), occurrences in _source_index(wire).items()
    }
    identifiers: list[str] = []
    questions = []
    for claim in frozen_claims:
        if set(claim) != {"id", "dimension", "polarity", "npc_ids", "selected_sources"}:
            raise ValueError("Unexpected source-review question fields.")
        identity = claim["id"]
        npcs = claim["npc_ids"]
        if (
            not isinstance(identity, str)
            or not identity.strip()
            or len(identity) > 64
            or identity in identifiers
            or claim["dimension"] not in {"friendliness", "trust", "cooperation"}
            or claim["polarity"] not in {"positive", "negative"}
            or not isinstance(npcs, list)
            or not npcs
            or len(set(npcs)) != len(npcs)
            or not set(npcs) <= set(roster)
        ):
            raise ValueError("Invalid question identity or relationship scope.")
        identifiers.append(identity)
        selected = []
        for source in claim["selected_sources"]:
            if set(source) != {"kind", "id"} or source["kind"] not in {
                "evidence",
                "member_context",
            }:
                raise ValueError("Invalid source reference.")
            ref = id_to_alias[source["id"]]
            if source["kind"] == "member_context":
                ref = "member:" + ref
            if ref not in records:
                raise ValueError("Source is outside this snapshot.")
            selected.append(ref)
        if not 1 <= len(selected) <= 6 or len(set(selected)) != len(selected):
            raise ValueError("Invalid source selection.")
        if single_source and len(selected) != 1:
            raise ValueError("Individual review needs one explicit source per question.")
        questions.append(
            {
                "id": identity,
                "relationship_members": [
                    {"npc_id": id_to_alias[npc], "name": names[npc]} for npc in npcs
                ],
                "focused_sources": [{"ref": ref, "occurrences": records[ref]} for ref in selected],
                "claim": {
                    "dimension": claim["dimension"],
                    "polarity": claim["polarity"],
                    "npc_ids": [id_to_alias[npc] for npc in npcs],
                    "selected_source_refs": selected,
                },
            }
        )
    state = {"canonical_input": wire, "questions": questions}
    schema = _schema(list(records), identifiers)
    return _PreparedReview(
        codec, json.dumps(frozen_claims, ensure_ascii=False, allow_nan=False), state, schema
    )


def _aggregate_reviews(
    calls: Sequence[ModelResult[Any]],
    payload: PolarityReview | None,
    failure: ModelFailure | None,
    legend: tuple[tuple[str, str], ...],
) -> ModelResult[PolarityReview]:
    def total(field: str) -> int | None:
        values = [getattr(call.usage, field) if call.usage.requests else 0 for call in calls]
        return None if any(value is None for value in values) else sum(values)

    reported = [
        call.accounting.reported_tokens
        for call in calls
        if call.accounting.reported_tokens is not None
    ]
    return ModelResult(
        payload,
        calls[-1].provider,
        calls[-1].model,
        ModelUsage(
            total("input_tokens"),
            total("output_tokens"),
            total("total_tokens"),
            sum(call.usage.requests for call in calls),
        ),
        failure,
        ModelAccounting(
            sum(call.accounting.estimated_tokens for call in calls),
            sum(reported) if reported else None,
            sum(call.accounting.unknown_usage_requests for call in calls),
        ),
        legend,
    )


class PolarityReviewer:
    """Frozen source review in one batch or in isolated, accounted requests."""

    def __init__(self, provider: CompletionProvider) -> None:
        self.provider = provider

    async def evaluate(
        self, canonical_input: Mapping[str, Any], claims: Sequence[Mapping[str, Any]]
    ) -> ModelResult[PolarityReview]:
        try:
            prepared = _prepare_review(canonical_input, claims, question_limit=24)
            codec = prepared.codec
            frozen_claims = json.loads(prepared.claims_json)
            state, schema = prepared.state, prepared.schema
        except (KeyError, TypeError, ValueError, OverflowError):
            return ModelResult(
                None,
                "llm",
                "",
                failure=ModelFailure(FailureCode.INVALID_REQUEST, "来源复核材料或问题无效。"),
            )
        try:
            raw = await self.provider.complete(
                POLARITY_ROLE,
                FrozenPolarityInput(
                    codec.canonical_json,
                    prepared.claims_json,
                    json.dumps(state, ensure_ascii=False, allow_nan=False),
                    tuple(codec.alias_to_id.items()),
                ),
                POLARITY_INSTRUCTIONS + "\nJSON_SCHEMA:\n" + json.dumps(schema, ensure_ascii=False),
                schema,
            )
        except TimeoutError:
            return ModelResult(
                None, "llm", "", failure=ModelFailure(FailureCode.TIMEOUT, "来源复核超时。", True)
            )
        except Exception:
            return ModelResult(
                None,
                "llm",
                "",
                failure=ModelFailure(FailureCode.PROVIDER_ERROR, "来源复核请求不可用。"),
            )
        output = None
        failure = raw.failure
        if raw.ok:
            try:
                validate_output(schema, raw.payload)
                assert raw.payload is not None
                checks = json.loads(
                    json.dumps(raw.payload["checks"], ensure_ascii=False, allow_nan=False)
                )
                for answer in checks.values():
                    answer["basis_refs"] = [
                        {
                            "kind": "member_context" if ref.startswith("member:") else "evidence",
                            "id": codec.alias_to_id[ref.removeprefix("member:")],
                        }
                        for ref in answer["basis_refs"]
                    ]
                output = PolarityReview(
                    codec.canonical_json,
                    json.dumps(frozen_claims, ensure_ascii=False, allow_nan=False),
                    json.dumps(checks, ensure_ascii=False, allow_nan=False),
                )
            except (KeyError, TypeError, ValueError, ValidationError):
                failure = ModelFailure(
                    FailureCode.INVALID_RESPONSE,
                    "来源复核回答或引用无效。",
                    attempts=raw.usage.requests,
                )
        elif failure is None:
            failure = ModelFailure(
                FailureCode.INVALID_RESPONSE,
                "来源复核没有返回有效回答。",
                attempts=raw.usage.requests,
            )
        return ModelResult(
            output,
            raw.provider,
            raw.model,
            raw.usage,
            failure,
            raw.accounting,
            tuple(codec.alias_to_id.items()),
        )

    async def evaluate_individually(
        self,
        canonical_input: Mapping[str, Any],
        claims: Sequence[Mapping[str, Any]],
        *,
        max_concurrency: int = 1,
    ) -> ModelResult[PolarityReview]:
        """Review one source per request; return no partial payload on failure.

        Validate and freeze the entire request before any network call. Up to 144
        questions cover both polarities of 12 assessments with six unique sources.
        Workers use the provider's existing reasoning and global admission limits.
        A failure stops new questions; admitted questions finish and remain accounted.
        """
        try:
            if type(max_concurrency) is not int or not 1 <= max_concurrency <= 144:
                raise ValueError("Review concurrency must be between one and 144.")
            prepared = _prepare_review(
                canonical_input, claims, question_limit=144, single_source=True
            )
        except (KeyError, TypeError, ValueError, OverflowError):
            return ModelResult(
                None,
                "llm",
                "",
                failure=ModelFailure(FailureCode.INVALID_REQUEST, "逐项来源复核材料或问题无效。"),
            )
        canonical = json.loads(prepared.codec.canonical_json)
        frozen_claims = json.loads(prepared.claims_json)
        legend = tuple(prepared.codec.alias_to_id.items())
        calls: dict[int, ModelResult[Any]] = {}
        checks: dict[str, Any] = {}
        remaining = iter(enumerate(frozen_claims))
        failure: ModelFailure | None = None
        unaccounted_cancellation = False

        async def worker() -> None:
            nonlocal failure, unaccounted_cancellation
            while failure is None:
                try:
                    index, claim = next(remaining)
                except StopIteration:
                    return
                try:
                    result = await self.evaluate(canonical, [claim])
                except ModelCallCancelled as cancelled:
                    calls[index] = replace(
                        cancelled.result, payload=None, output_reference_legend=()
                    )
                    failure = cancelled.result.failure or ModelFailure(
                        FailureCode.CANCELLED, "逐项来源复核已取消。"
                    )
                    raise
                except asyncio.CancelledError:
                    # A custom provider supplied no accounting; do not invent its usage.
                    unaccounted_cancellation = True
                    failure = ModelFailure(FailureCode.CANCELLED, "逐项来源复核已取消。")
                    raise
                calls[index] = replace(result, payload=None, output_reference_legend=())
                if not result.ok:
                    if failure is None:
                        failure = result.failure
                    return
                assert result.payload is not None
                checks.update(json.loads(result.payload.checks_json))

        tasks = [
            asyncio.create_task(worker()) for _ in range(min(max_concurrency, len(frozen_claims)))
        ]
        try:
            await asyncio.gather(*tasks)
        except BaseException as error:
            for task in tasks:
                if not task.done() and not task.cancelling():
                    task.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            if isinstance(error, asyncio.CancelledError) and not unaccounted_cancellation:
                failure = ModelFailure(
                    FailureCode.CANCELLED,
                    "逐项来源复核已取消。",
                    attempts=sum(call.usage.requests for call in calls.values()),
                )
                accounted = list(calls.values()) or [ModelResult(None, "llm", "")]
                raise ModelCallCancelled(
                    _aggregate_reviews(accounted, None, failure, legend), role=POLARITY_ROLE
                ) from error
            raise
        ordered_calls = [calls[index] for index in sorted(calls)]
        if failure is not None:
            return _aggregate_reviews(ordered_calls, None, failure, legend)
        review = PolarityReview(
            prepared.codec.canonical_json,
            prepared.claims_json,
            json.dumps(
                {claim["id"]: checks[claim["id"]] for claim in frozen_claims},
                ensure_ascii=False,
                allow_nan=False,
            ),
            "individual",
            max_concurrency,
        )
        return _aggregate_reviews(ordered_calls, review, None, legend)
