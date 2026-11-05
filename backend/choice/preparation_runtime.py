"""Schedule pure content preparation; the session alone adopts its whole result."""

import asyncio
import re
from collections.abc import Mapping
from dataclasses import replace
from functools import partial
from time import perf_counter
from typing import Any, Protocol

from choice.ai import AIProviders
from choice.ai.types import (
    CompletionProvider,
    FailureCode,
    ModelCallCancelled,
    ModelFailure,
    ModelResult,
    State,
)
from choice.generation import EventGenerator, PreparationProgress, PreparationResult
from choice.models import PreparationRecord, SessionState
from choice.polarity_review import POLARITY_ROLE, FrozenPolarityInput
from choice.runtime_tasks import RuntimeTasks
from choice.scheduling import RuntimeScheduler
from choice.score_explanation import FrozenScoreInput
from choice.templates import EventTemplate


class PreparationAuthority(Protocol):
    preparations: dict[str, PreparationRecord]
    templates: dict[str, EventTemplate]
    scheduler: RuntimeScheduler
    providers: AIProviders
    state: SessionState

    def update_preparation_progress(self, job_id: str, progress: PreparationProgress) -> None: ...

    async def accept_preparation(
        self, record: PreparationRecord, result: PreparationResult
    ) -> bool: ...

    async def record_model_call(
        self,
        event_id: str,
        role: str,
        result: ModelResult[Any],
        latency_ms: float | None = None,
        *,
        judge_audit: dict[str, Any] | None = None,
    ) -> None: ...


_TERMINAL = {"ready", "failed", "cancelled"}
_FAILURE_MESSAGES = {
    FailureCode.UNCONFIGURED: ("生成模型尚未配置，候选还未进入挑战；配置后可重新准备。"),
    FailureCode.AUTHENTICATION: (
        "生成模型的凭证或权限无效，候选尚未进入挑战；检查配置后可重新准备。"
    ),
    FailureCode.INVALID_REQUEST: (
        "模板或模型请求不可用，候选尚未创建事件；检查模板与模型配置后可重新准备。"
    ),
    FailureCode.INVALID_RESPONSE: (
        "生成内容或初始评价未通过校验，候选尚未创建事件；检查说明后可重新准备。"
    ),
    FailureCode.UNGROUNDED_RESPONSE: (
        "初始评价理由没有通过事实核对，候选尚未创建事件；原准备结果与消耗已保留。"
    ),
    FailureCode.CANCELLED: "内容准备已经取消，候选尚未创建事件。",
    FailureCode.CONTEXT_LIMIT: (
        "生成材料超过模型上下文限制，候选尚未创建事件；调整模板或模型配置后可重新准备。"
    ),
    FailureCode.QUEUE_FULL: ("生成请求队列已满，候选尚未创建事件；稍后可重新准备。"),
    FailureCode.RATE_LIMIT: ("生成模型暂时限流，候选尚未创建事件；稍后可重新准备。"),
    FailureCode.OVERLOADED: ("生成模型暂时繁忙，候选尚未创建事件；稍后可重新准备。"),
    FailureCode.TIMEOUT: ("生成或初始评价请求超时，候选尚未创建事件；稍后可重新准备。"),
    FailureCode.CONNECTION: ("暂时无法连接生成模型，候选尚未创建事件；检查连接后可重新准备。"),
    FailureCode.REFUSED: ("模型未完成这次内容准备，候选尚未创建事件；调整模板说明后可重新准备。"),
    FailureCode.PROVIDER_ERROR: ("生成模型暂不可用，候选尚未创建事件；稍后可重新准备。"),
}


def _player_failure(failure: ModelFailure) -> ModelFailure:
    message = _FAILURE_MESSAGES[failure.code]
    if failure.code in {FailureCode.INVALID_REQUEST, FailureCode.INVALID_RESPONSE} and re.search(
        r"[\u3400-\u9fff]", failure.message
    ):
        message += " " + failure.message[:1600]
    return replace(failure, message=message)


class _ObservedCompletion:
    """Keep actual calls in the technical ledger, including discarded late calls."""

    def __init__(
        self,
        runtime: "PreparationRuntime",
        record: PreparationRecord,
        provider: CompletionProvider,
    ) -> None:
        self.runtime = runtime
        self.record = record
        self.provider = provider

    async def complete(
        self, role: str, state: State, instructions: str, schema: Mapping[str, Any]
    ) -> ModelResult[dict[str, Any]]:
        if not self.runtime.is_current(self.record):
            return ModelResult(
                None,
                "local",
                "",
                failure=ModelFailure(FailureCode.INVALID_REQUEST, "准备已经取消。"),
            )
        started = perf_counter()
        cancelled = None
        try:
            raw = await self.provider.complete(role, state, instructions, schema)
        except ModelCallCancelled as error:
            cancelled = error
            raw = error.result
        if isinstance(state, (FrozenScoreInput, FrozenPolarityInput)):
            raw = replace(raw, output_reference_legend=state.reference_legend)
        audit = (
            {
                "input": state.audit_input()
                if isinstance(state, (FrozenScoreInput, FrozenPolarityInput))
                else state,
                "output": raw.payload,
                "output_reference_legend": list(raw.output_reference_legend),
                "score_role": role,
                "input_encoding": "canonical_source_questions"
                if isinstance(state, FrozenPolarityInput)
                else "canonical",
            }
            if role
            in {
                "goodwill_judge",
                "goodwill_grounding",
                "goodwill_judge:source_bound",
                "goodwill_judge:source_balance",
                POLARITY_ROLE,
            }
            else None
        )
        await self.runtime.observe_call(
            self.record, role, raw, (perf_counter() - started) * 1000, audit
        )
        if cancelled is not None:
            # Each sent call was recorded here; do not charge an aggregate again upstream.
            raise asyncio.CancelledError from cancelled
        if not self.runtime.is_current(self.record):
            # A cancellation-resistant provider can still return a billable
            # response. Retain it above, then prevent a second model call.
            return replace(
                raw,
                payload=None,
                failure=ModelFailure(FailureCode.INVALID_REQUEST, "准备已经取消。"),
            )
        return raw

    async def aclose(self) -> None:
        # The session owns this shared provider, not a preparation job.
        pass


class PreparationRuntime:
    def __init__(self, authority: PreparationAuthority) -> None:
        self.authority = authority
        self.tasks = RuntimeTasks(authority.scheduler)
        self.progress: dict[str, PreparationProgress] = {}
        self.accounting_tasks: set[asyncio.Task[None]] = set()

    def is_current(self, record: PreparationRecord) -> bool:
        session = self.authority
        current = session.preparations.get(record.job_id)
        return (
            not self.tasks.closed
            and not session.state.paused
            and not session.state.closed
            and session.state.preparation_epoch == record.epoch
            and current is not None
            and current.job_id == record.job_id
            and current.reserved_event_id == record.reserved_event_id
            and current.epoch == record.epoch
            and current.status not in _TERMINAL
        )

    async def observe_call(
        self,
        record: PreparationRecord,
        role: str,
        raw: ModelResult[dict[str, Any]],
        latency_ms: float,
        judge_audit: dict[str, Any] | None = None,
    ) -> None:
        task = asyncio.create_task(
            self.authority.record_model_call(
                record.reserved_event_id, role, raw, latency_ms, judge_audit=judge_audit
            ),
            name=f"choice-preparation-usage-{record.job_id}",
        )
        self.accounting_tasks.add(task)
        task.add_done_callback(self.accounting_tasks.discard)
        # Cancelling a proposal must not erase an already returned model call.
        await asyncio.shield(task)

    def buffer_progress(self, job_id: str, progress: PreparationProgress) -> None:
        # Terminal states and their complete metadata are committed together by
        # accept_preparation. Publishing a partial failure could defeat adoption.
        if progress.stage != "failed":
            self.progress[job_id] = progress

    def dispatch(self) -> None:
        session = self.authority
        updates = self.progress.copy()
        self.progress.clear()
        for job_id, progress in updates.items():
            session.update_preparation_progress(job_id, progress)
        if session.state.paused or session.state.closed or self.tasks.closed:
            return
        for record in list(session.preparations.values()):
            if record.request_id != record.job_id or record.status != "queued":
                continue
            if not self.is_current(record):
                continue
            key = f"{record.reserved_event_id}:preparation:{record.job_id}"
            if key in self.tasks.pending:
                continue
            observed = _ObservedCompletion(self, record, session.providers.llm)
            generator = EventGenerator(
                observed,
                observed,
                goodwill_profile=session.providers.goodwill_profile,
                grounding_max_sources=session.providers.grounding_max_sources,
            )
            self.tasks.submit(
                key,
                partial(
                    generator.prepare,
                    session.templates[record.template_id],
                    event_id=record.reserved_event_id,
                    on_progress=partial(self.buffer_progress, record.job_id),
                ),
                partial(self.complete, record),
                role="event_preparation",
                valid=partial(self.is_current, record),
            )

    async def complete(self, record: PreparationRecord, result: PreparationResult) -> bool:
        self.progress.pop(record.job_id, None)
        if result.failure is not None:
            result = replace(result, failure=_player_failure(result.failure))
        return await self.authority.accept_preparation(record, result)

    def invalidate(self) -> None:
        for event_id in {job.event_id for job in self.tasks.pending.values()}:
            self.tasks.invalidate(event_id)
        self.progress.clear()

    async def aclose(self) -> None:
        await self.tasks.aclose()
        self.progress.clear()
        if self.accounting_tasks:
            await asyncio.gather(*self.accounting_tasks, return_exceptions=True)
