"""NPC proposals use individual knowledge and return to the session's commit boundary."""

from functools import partial
from typing import TYPE_CHECKING, Any

from pydantic import ValidationError

from choice.ai import FailureCode, ModelFailure, ModelResult
from choice.cognition import DecisionRequest, decision_request
from choice.models import EventState, NPCState, ProposalStamp
from choice.npc_language import (
    REFLECTION_INSTRUCTIONS,
    SPEECH_INSTRUCTIONS,
    LanguageRequest,
    ReflectionProposal,
    SpeechProposal,
    language_request,
)
from choice.runtime_tasks import RuntimeTasks
from choice.scheduling import cadence, decision_interval_ms, language_interval_ms
from choice.world import (
    commit_reflection,
    commit_speech,
    interrupt_unreachable_conversations,
)
from choice.world_systems import execute_runtime_choice

if TYPE_CHECKING:
    from choice.session import GameSession


_FAILURE_MESSAGES = {
    FailureCode.UNCONFIGURED: "模型尚未配置",
    FailureCode.AUTHENTICATION: "模型凭证或权限未通过验证",
    FailureCode.INVALID_REQUEST: "请求未通过验证",
    FailureCode.INVALID_RESPONSE: "未获得有效回应",
    FailureCode.CONTEXT_LIMIT: "本次材料超过处理上限",
    FailureCode.QUEUE_FULL: "等待请求过多",
    FailureCode.RATE_LIMIT: "调用额度受限",
    FailureCode.OVERLOADED: "模型服务繁忙",
    FailureCode.TIMEOUT: "等待回应超时",
    FailureCode.CANCELLED: "请求已取消",
    FailureCode.CONNECTION: "暂时无法连接模型服务",
    FailureCode.REFUSED: "模型未接受本次请求",
    FailureCode.PROVIDER_ERROR: "模型服务暂不可用",
}


def _player_failure_message(activity: str, failure: ModelFailure | None) -> str:
    reason = _FAILURE_MESSAGES[failure.code] if failure else "未获得有效回应"
    return f"{activity}未完成：{reason}；保持已有意图并等待。"


class NPCRuntime:
    def __init__(self, authority: "GameSession") -> None:
        self.authority = authority
        self.tasks = RuntimeTasks(authority.scheduler)
        self.next_decision: dict[tuple[str, str], int] = {}
        self.last_decision_at: dict[tuple[str, str], int] = {}
        self.decision_cadence: dict[tuple[str, str], int] = {}
        self.initial_round: dict[str, set[str]] = {}
        self.reflected_version: dict[tuple[str, str], int] = {}
        self.next_language: dict[tuple[str, str, str], int] = {}
        self.admission_cursor = 0
        self.last_admitted: dict[tuple[str, str], int] = {}
        self.admission_sequence = 0

    def invalidate(self, event_id: str) -> None:
        self.tasks.invalidate(event_id)
        self.initial_round.pop(event_id, None)
        self.next_decision = {
            key: due for key, due in self.next_decision.items() if key[0] != event_id
        }
        self.last_decision_at = {
            key: started for key, started in self.last_decision_at.items() if key[0] != event_id
        }
        self.decision_cadence = {
            key: interval for key, interval in self.decision_cadence.items() if key[0] != event_id
        }
        self.reflected_version = {
            key: version for key, version in self.reflected_version.items() if key[0] != event_id
        }
        self.next_language = {
            key: due for key, due in self.next_language.items() if key[0] != event_id
        }
        self.last_admitted = {
            key: sequence for key, sequence in self.last_admitted.items() if key[0] != event_id
        }

    def dispatch(self) -> None:
        session = self.authority
        if session.paused or session.state.closed or session.providers.mode == "unconfigured":
            return
        events = []
        for event in list(session.events.values()):
            if event.simulation_mode == "stopped" or not session.model_policy_ready(event):
                continue
            if session.settlement.holds(event.event_id):
                continue
            candidate = interrupt_unreachable_conversations(event)
            if candidate != event:
                for npc, updated in zip(event.npcs, candidate.npcs, strict=True):
                    if npc.intent is not None and updated.intent is None:
                        self.wake_decision(event, npc.id)
                session.commit([candidate], "conversation_interrupted")
                event = candidate
            events.append(event)
        if not events:
            return
        events.sort(key=lambda event: cadence(event) != "foreground")
        cursor = self.admission_cursor % len(events)
        self.admission_cursor = (cursor + 1) % len(events)
        events = events[cursor:] + events[:cursor]
        members = {
            event.event_id: sorted(
                event.npcs,
                key=lambda npc: self.last_admitted.get((event.event_id, npc.id), -1),
            )
            for event in events
        }
        # Interleave admission by event and rotate the first chance. A full
        # queue cannot permanently hide an event from the fair selector.
        for index in range(max(len(event.npcs) for event in events)):
            for event in events:
                if index < len(event.npcs):
                    self.schedule_npc(event, members[event.event_id][index])

    def admitted(self, event_id: str, npc_id: str, role: str) -> None:
        # Count successful admissions, not clock ticks or rejected submissions.
        # A slow response cannot let an already served NPC hide the rest.
        self.admission_sequence += 1
        self.last_admitted[event_id, npc_id] = self.admission_sequence
        self.authority.settlement.note_npc_admission(self.authority.events[event_id], npc_id, role)

    def schedule_npc(self, event: EventState, npc: NPCState) -> None:
        task_key = f"{event.event_id}:npc:{npc.id}"
        if task_key in self.tasks.pending:
            return
        key = (event.event_id, npc.id)
        interval = decision_interval_ms(event)
        if key in self.decision_cadence and self.decision_cadence[key] != interval:
            self.next_decision[key] = self.last_decision_at[key] + interval
            self.decision_cadence[key] = interval
        if (
            npc.knowledge_version > self.reflected_version.get(key, 0)
            and self.next_language.get((*key, "npc_reflection"), 0) <= event.simulation_time_ms
            # A slow or invalid reflection must not repeatedly take the place of
            # this member's first decision. Preserve one initial reflection
            # opportunity, then let the decision use the NPC's current sources.
            and (
                npc.id in self.initial_round.get(event.event_id, set())
                or (*key, "npc_reflection") not in self.next_language
            )
            and self.authority.settlement.npc_admission_allowed(event, npc.id, "npc_reflection")
        ):
            reflection = language_request(event, npc)
            self.submit_language(task_key, "npc_reflection", reflection)
            return
        if (
            npc.intent is not None
            and npc.intent.status == "active"
            and npc.intent.kind in {"speak", "respond"}
        ):
            conversation = next(
                (
                    item
                    for item in event.conversations
                    if item.id == npc.intent.target_id and item.open
                ),
                None,
            )
            if (
                conversation
                and self.next_language.get((*key, "npc_dialogue"), 0) <= event.simulation_time_ms
                and self.authority.settlement.npc_admission_allowed(event, npc.id, "npc_dialogue")
            ):
                self.submit_language(
                    task_key, "npc_dialogue", language_request(event, npc, conversation)
                )
            return
        if (
            npc.intent is not None
            and npc.intent.status == "active"
            and npc.intent.kind in {"move", "speak", "respond"}
        ):
            return
        if self.next_decision.get(key, 0) > event.simulation_time_ms:
            return
        if not self.authority.settlement.npc_admission_allowed(event, npc.id, "npc_decision"):
            return
        request = decision_request(event, npc)
        if self.tasks.submit(
            task_key,
            partial(self.choose, request),
            partial(self.complete_decision, request),
            role="npc_decision",
            valid=partial(self.proposal_current, request.stamp),
            on_expired=partial(self.expire_proposal, request.stamp, "npc_decision"),
        ):
            self.next_decision[key] = event.simulation_time_ms + interval
            self.last_decision_at[key] = event.simulation_time_ms
            self.decision_cadence[key] = interval
            self.admitted(event.event_id, npc.id, "npc_decision")

    async def choose(self, request: DecisionRequest) -> ModelResult[str]:
        try:
            return await self.authority.providers.decision.choose(
                request.state, request.question, request.options
            )
        except TimeoutError:
            return ModelResult(
                None,
                "decision",
                "",
                failure=ModelFailure(
                    FailureCode.TIMEOUT, "人物决策超时；保持已有意图并等待。", True
                ),
            )
        except Exception:
            return ModelResult(
                None,
                "decision",
                "",
                failure=ModelFailure(
                    FailureCode.PROVIDER_ERROR, "人物决策暂不可用；保持已有意图并等待。"
                ),
            )

    async def complete_decision(self, request: DecisionRequest, result: ModelResult[str]) -> bool:
        session = self.authority
        async with session.lock:
            if not session.record_model_result(
                request.stamp.event_id,
                "npc_decision",
                result,
                request.stamp.epoch,
                npc_id=request.stamp.npc_id,
            ):
                return False
            event = session.events.get(request.stamp.event_id)
            if (
                event is None
                or session.state.closed
                or session.paused
                or event.epoch != request.stamp.epoch
            ):
                return False
            if event.simulation_mode == "stopped":
                return False
            self.initial_round.setdefault(event.event_id, set()).add(request.stamp.npc_id)
            npc = next((item for item in event.npcs if item.id == request.stamp.npc_id), None)
            if (
                npc is None
                or npc.knowledge_version != request.stamp.knowledge_version
                or event.simulation_time_ms > request.stamp.expires_at_ms
            ):
                if npc is not None:
                    self.next_decision[event.event_id, npc.id] = event.simulation_time_ms
                return False
            if result.failure is not None or result.payload is None:
                session.set_ai_message(_player_failure_message("人物决策", result.failure))
                return False
            if (
                result.payload not in request.options
                or result.payload not in decision_request(event, npc).options
            ):
                session.set_ai_message("人物决策已失效或不合法；保持已有意图并等待。")
                return False
            try:
                candidate = execute_runtime_choice(event, npc.id, result.payload)
            except ValueError:
                session.set_ai_message("行动目标已改变；保持已有意图并等待下一次决策。")
                return False
            session.commit([candidate], "npc_action_committed", npc_id=npc.id)
            return True

    def submit_language(self, task_key: str, role: str, request: LanguageRequest) -> None:
        if self.tasks.submit(
            task_key,
            partial(self.complete_language, role, request),
            partial(self.apply_language, role, request),
            role=role,
            valid=partial(self.proposal_current, request.stamp),
            on_expired=partial(self.expire_proposal, request.stamp, role),
        ):
            self.next_language[request.stamp.event_id, request.stamp.npc_id, role] = request.state[
                "simulation_time_ms"
            ] + language_interval_ms(self.authority.events[request.stamp.event_id])
            self.admitted(request.stamp.event_id, request.stamp.npc_id, role)

    async def complete_language(
        self, role: str, request: LanguageRequest
    ) -> ModelResult[dict[str, Any]]:
        schema = (
            SpeechProposal.model_json_schema()
            if role == "npc_dialogue"
            else ReflectionProposal.model_json_schema()
        )
        instructions = SPEECH_INSTRUCTIONS if role == "npc_dialogue" else REFLECTION_INSTRUCTIONS
        try:
            return await self.authority.providers.llm.complete(
                role, request.state, instructions, schema
            )
        except TimeoutError:
            return ModelResult(
                None,
                "llm",
                "",
                failure=ModelFailure(
                    FailureCode.TIMEOUT, "人物语言请求超时；保持已有意图并等待。", True
                ),
            )
        except Exception:
            return ModelResult(
                None,
                "llm",
                "",
                failure=ModelFailure(
                    FailureCode.PROVIDER_ERROR, "人物语言暂不可用；保持已有意图并等待。"
                ),
            )

    def current(self, stamp: ProposalStamp) -> tuple[EventState, NPCState] | None:
        session = self.authority
        event = session.events.get(stamp.event_id)
        if (
            event is None
            or session.state.closed
            or session.paused
            or event.simulation_mode == "stopped"
            or event.epoch != stamp.epoch
            or session.settlement.holds(stamp.event_id)
            or event.simulation_time_ms > stamp.expires_at_ms
        ):
            return None
        npc = next((item for item in event.npcs if item.id == stamp.npc_id), None)
        if npc is None or npc.knowledge_version != stamp.knowledge_version:
            return None
        return event, npc

    def proposal_current(self, stamp: ProposalStamp) -> bool:
        return self.current(stamp) is not None

    def expire_proposal(self, stamp: ProposalStamp, role: str) -> None:
        session = self.authority
        event = session.events.get(stamp.event_id)
        if event is None or event.epoch != stamp.epoch or session.paused or session.state.closed:
            return
        if role == "npc_decision":
            self.next_decision[event.event_id, stamp.npc_id] = event.simulation_time_ms
        else:
            self.next_language[event.event_id, stamp.npc_id, role] = event.simulation_time_ms

    def wake_decision(self, event: EventState, npc_id: str) -> None:
        key = event.event_id, npc_id
        due = event.simulation_time_ms
        if cadence(event) != "foreground" and key in self.last_decision_at:
            due = max(due, self.last_decision_at[key] + decision_interval_ms(event))
        self.next_decision[key] = due

    async def apply_language(
        self, role: str, request: LanguageRequest, result: ModelResult[dict[str, Any]]
    ) -> bool:
        session = self.authority
        async with session.lock:
            if not session.record_model_result(
                request.stamp.event_id,
                role,
                result,
                request.stamp.epoch,
                npc_id=request.stamp.npc_id,
            ):
                return False
            current = self.current(request.stamp)
            if current is None:
                event = session.events.get(request.stamp.event_id)
                if event and event.epoch == request.stamp.epoch:
                    self.next_language[event.event_id, request.stamp.npc_id, role] = (
                        event.simulation_time_ms
                    )
                return False
            event, npc = current
            if not result.ok:
                session.set_ai_message(
                    _player_failure_message(
                        "人物对话" if role == "npc_dialogue" else "人物思考", result.failure
                    )
                )
                return False
            try:
                if role == "npc_dialogue":
                    candidate = commit_speech(
                        event, request, SpeechProposal.model_validate(result.payload)
                    )
                    conversation = next(
                        item
                        for item in candidate.conversations
                        if item.id == request.conversation_id
                    )
                    self.wake_decision(candidate, conversation.next_speaker_id)
                else:
                    candidate = commit_reflection(
                        event, request, ReflectionProposal.model_validate(result.payload)
                    )
                    updated = next(item for item in candidate.npcs if item.id == npc.id)
                    self.reflected_version[candidate.event_id, npc.id] = updated.knowledge_version
                    self.wake_decision(candidate, npc.id)
            except (ValueError, ValidationError):
                session.set_ai_message("人物语言格式、轮次或来源无效；保留已有事实并等待。")
                return False
            session.commit([candidate], f"{role}_committed", npc_id=npc.id)
            return True

    async def aclose(self) -> None:
        await self.tasks.aclose()
