"""NPC proposals use individual knowledge and return to the session's commit boundary."""

from functools import partial
from typing import TYPE_CHECKING, Any
from uuid import uuid4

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
from choice.world import (
    commit_reflection,
    commit_speech,
    execute_choice,
    interrupt_unreachable_conversations,
)

if TYPE_CHECKING:
    from choice.session import GameSession


class NPCRuntime:
    def __init__(self, authority: "GameSession") -> None:
        self.authority = authority
        self.tasks = RuntimeTasks()
        self.next_decision: dict[tuple[str, str], int] = {}
        self.initial_round: dict[str, set[str]] = {}
        self.reflected_version: dict[tuple[str, str], int] = {}
        self.next_language: dict[tuple[str, str, str], int] = {}

    def invalidate(self, event_id: str) -> None:
        self.tasks.invalidate(event_id)
        self.initial_round.pop(event_id, None)
        self.next_decision = {
            key: due for key, due in self.next_decision.items() if key[0] != event_id
        }
        self.reflected_version = {
            key: version for key, version in self.reflected_version.items() if key[0] != event_id
        }
        self.next_language = {
            key: due for key, due in self.next_language.items() if key[0] != event_id
        }

    def dispatch(self) -> None:
        session = self.authority
        if session.paused or session.state.closed or session.providers.mode == "unconfigured":
            return
        for event in list(session.events.values()):
            if event.simulation_mode == "stopped":
                continue
            if session.settlement.holds(event.event_id):
                continue
            candidate = interrupt_unreachable_conversations(event)
            if candidate != event:
                for npc, updated in zip(event.npcs, candidate.npcs, strict=True):
                    if npc.intent is not None and updated.intent is None:
                        self.next_decision[event.event_id, npc.id] = event.simulation_time_ms
                session.commit([candidate], "conversation_interrupted")
                event = candidate
            for npc in event.npcs:
                task_key = f"{event.event_id}:npc:{npc.id}"
                if task_key in self.tasks.pending:
                    continue
                key = (event.event_id, npc.id)
                if (
                    npc.knowledge_version > self.reflected_version.get(key, 0)
                    and self.next_language.get((*key, "npc_reflection"), 0)
                    <= event.simulation_time_ms
                ):
                    reflection = language_request(event, npc)
                    self.submit_language(task_key, "npc_reflection", reflection)
                    continue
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
                        and self.next_language.get((*key, "npc_dialogue"), 0)
                        <= event.simulation_time_ms
                    ):
                        self.submit_language(
                            task_key, "npc_dialogue", language_request(event, npc, conversation)
                        )
                    continue
                if (
                    npc.intent is not None
                    and npc.intent.status == "active"
                    and npc.intent.kind in {"move", "speak", "respond"}
                ):
                    continue
                if self.next_decision.get(key, 0) > event.simulation_time_ms:
                    continue
                request = decision_request(event, npc)
                if self.tasks.submit(
                    task_key,
                    partial(self.choose, request),
                    partial(self.complete_decision, request),
                ):
                    interval = 2000 if event.simulation_mode == "foreground" else 10000
                    self.next_decision[key] = event.simulation_time_ms + interval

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

    async def complete_decision(self, request: DecisionRequest, result: ModelResult[str]) -> None:
        session = self.authority
        async with session.lock:
            session.store.record_usage(uuid4().hex, request.stamp.event_id, "npc_decision", result)
            event = session.events.get(request.stamp.event_id)
            if (
                event is None
                or session.state.closed
                or session.paused
                or event.epoch != request.stamp.epoch
            ):
                return
            if event.simulation_mode == "stopped":
                return
            self.initial_round.setdefault(event.event_id, set()).add(request.stamp.npc_id)
            npc = next((item for item in event.npcs if item.id == request.stamp.npc_id), None)
            if (
                npc is None
                or npc.knowledge_version != request.stamp.knowledge_version
                or event.simulation_time_ms > request.stamp.expires_at_ms
            ):
                if npc is not None:
                    self.next_decision[event.event_id, npc.id] = event.simulation_time_ms
                return
            if result.failure is not None or result.payload is None:
                session.set_ai_message(
                    result.failure.message if result.failure else "人物未返回合法决策；等待。"
                )
                return
            if (
                result.payload not in request.options
                or result.payload not in decision_request(event, npc).options
            ):
                session.set_ai_message("人物决策已失效或不合法；保持已有意图并等待。")
                return
            try:
                candidate = execute_choice(event, npc.id, result.payload)
            except ValueError:
                session.set_ai_message("行动目标已改变；保持已有意图并等待下一次决策。")
                return
            session.commit([candidate], "npc_action_committed")

    def submit_language(self, task_key: str, role: str, request: LanguageRequest) -> None:
        if self.tasks.submit(
            task_key,
            partial(self.complete_language, role, request),
            partial(self.apply_language, role, request),
        ):
            self.next_language[request.stamp.event_id, request.stamp.npc_id, role] = (
                request.state["simulation_time_ms"] + 5000
            )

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

    async def apply_language(
        self, role: str, request: LanguageRequest, result: ModelResult[dict[str, Any]]
    ) -> None:
        session = self.authority
        async with session.lock:
            session.store.record_usage(uuid4().hex, request.stamp.event_id, role, result)
            current = self.current(request.stamp)
            if current is None:
                event = session.events.get(request.stamp.event_id)
                if event and event.epoch == request.stamp.epoch:
                    self.next_language[event.event_id, request.stamp.npc_id, role] = (
                        event.simulation_time_ms
                    )
                return
            event, npc = current
            if not result.ok:
                session.set_ai_message(
                    result.failure.message if result.failure else "人物没有返回有效语言提议；等待。"
                )
                return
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
                    self.next_decision[candidate.event_id, conversation.next_speaker_id] = (
                        candidate.simulation_time_ms
                    )
                else:
                    candidate = commit_reflection(
                        event, request, ReflectionProposal.model_validate(result.payload)
                    )
                    updated = next(item for item in candidate.npcs if item.id == npc.id)
                    self.reflected_version[candidate.event_id, npc.id] = updated.knowledge_version
                    self.next_decision[candidate.event_id, npc.id] = candidate.simulation_time_ms
            except (ValueError, ValidationError):
                session.set_ai_message("人物语言格式、轮次或来源无效；保留已有事实并等待。")
                return
            session.commit([candidate], f"{role}_committed")

    async def aclose(self) -> None:
        await self.tasks.aclose()
