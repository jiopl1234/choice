"""Loopback HTTP boundary shared by the Godot client and integration tests."""

import asyncio
import math
import os
import secrets
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from time import monotonic
from typing import Annotated, Literal, cast

from fastapi import (
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
)
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from choice.ai import AIConfig, AIProviders, create_providers
from choice.archive_types import VersionPolicyCommand
from choice.models import (
    CancelInterventionCommand,
    CreateEventCommand,
    EventSnapshot,
    FocusCommand,
    InterventionCommand,
    InterventionResponse,
    PauseCommand,
    PreparationStatus,
)
from choice.scheduling import SchedulerConfig
from choice.session import GameSession, SessionError
from choice.storage import WorldStore
from choice.templates import load_templates


def create_app(
    *,
    db_path: str | Path = "data/choice.sqlite3",
    session_token: str | None = None,
    template_path: str | Path | None = None,
    clock: Callable[[], float] = monotonic,
    tick_interval_seconds: float = 0.25,
    heartbeat_timeout_seconds: float = 15.0,
    ai_config: AIConfig | None = None,
    providers: AIProviders | None = None,
    scheduler_config: SchedulerConfig | None = None,
) -> FastAPI:
    templates = load_templates(Path(template_path) if template_path is not None else None)
    token = session_token if session_token is not None else os.environ.get("CHOICE_SESSION_TOKEN")
    if token is None:
        token = secrets.token_urlsafe(32)
    if (
        not token
        or not token.isascii()
        or not token.isprintable()
        or any(c.isspace() for c in token)
    ):
        raise ValueError("本地会话凭证必须为不含空白的可打印 ASCII 字符。")
    if not math.isfinite(tick_interval_seconds) or not 0 < tick_interval_seconds <= 60:
        raise ValueError("模拟调度间隔必须为 0 到 60 秒之间的有限正数。")
    if not math.isfinite(heartbeat_timeout_seconds) or heartbeat_timeout_seconds <= 0:
        raise ValueError("客户端存活超时必须为有限正数。")
    if ai_config is not None and providers is not None:
        raise ValueError("请只注入 AI 配置或模型依赖其中之一。")
    if providers is not None:
        config = None
        mode = providers.mode
    else:
        config = ai_config or AIConfig.from_env()
        mode = config.ai_mode

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        store = WorldStore(Path(db_path))
        try:
            model_providers = providers if providers is not None else create_providers(config)
        except BaseException:
            store.close()
            raise
        try:
            game_session = GameSession(
                store,
                templates,
                clock,
                heartbeat_timeout_seconds,
                model_providers,
                scheduler_config,
            )
        except BaseException:
            store.close()
            await model_providers.aclose()
            raise
        app.state.session = game_session

        async def run_clock() -> None:
            while True:
                await asyncio.sleep(tick_interval_seconds)
                await game_session.tick()

        clock_task = asyncio.create_task(run_clock(), name="choice-world-clock")
        try:
            yield
        finally:
            clock_task.cancel()
            try:
                try:
                    await clock_task
                except asyncio.CancelledError:
                    pass
            finally:
                try:
                    await game_session.shutdown()
                finally:
                    try:
                        await model_providers.aclose()
                    finally:
                        try:
                            await game_session.close_tasks()
                        finally:
                            store.close()

    app = FastAPI(title="Choice local session", version="0.1.0", lifespan=lifespan)
    app.state.shutdown_requested = False
    bearer = HTTPBearer(auto_error=False)

    async def authorized(
        credential: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
    ) -> None:
        if (
            credential is None
            or not credential.credentials.isascii()
            or not secrets.compare_digest(credential.credentials, token)
        ):
            raise HTTPException(
                401, "需要有效的本地会话凭证。", headers={"WWW-Authenticate": "Bearer"}
            )

    def session(request: Request) -> GameSession:
        return cast(GameSession, request.app.state.session)

    @app.exception_handler(SessionError)
    async def session_error(_: Request, error: SessionError) -> JSONResponse:
        return JSONResponse(status_code=error.status_code, content={"detail": error.message})

    @app.get("/health")
    async def health() -> dict[str, str | int]:
        return {"status": "ok", "protocol_version": 1, "ai_mode": mode}

    @app.get("/v1/catalog", dependencies=[Depends(authorized)])
    async def catalog() -> dict[str, list[dict[str, object]]]:
        return {
            "events": [
                {
                    "template_id": template.template_id,
                    "title": template.title,
                    "description": template.description,
                    "npc_count": len(template.npcs),
                    "generation_enabled": template.generation is not None,
                    "template_version": template.template_version,
                    "content_schema_version": template.content_schema_version,
                    "time_of_day": template.time_of_day.model_dump(),
                    "topics": template.topics,
                    "capabilities": template.capabilities,
                    "modules": [module.model_dump() for module in template.modules],
                }
                for template in templates.values()
            ]
        }

    @app.get("/v1/events", dependencies=[Depends(authorized)])
    async def events(request: Request) -> dict[str, list[dict[str, object]]]:
        return {"events": session(request).list_events()}

    @app.get("/v1/usage", dependencies=[Depends(authorized)])
    async def usage(request: Request) -> dict[str, list[dict[str, object]]]:
        return {"calls": session(request).store.usage()}

    @app.get("/v1/diagnostics", dependencies=[Depends(authorized)])
    async def diagnostics(request: Request) -> dict[str, object]:
        return session(request).diagnostics()

    @app.post("/v1/events", dependencies=[Depends(authorized)], status_code=201)
    async def create_event(
        request: Request, response: Response, command: CreateEventCommand
    ) -> EventSnapshot | PreparationStatus:
        result = await session(request).create_event(command)
        response.status_code = 202 if isinstance(result, PreparationStatus) else 201
        return result

    @app.get("/v1/preparations/{request_id}", dependencies=[Depends(authorized)])
    async def preparation(request: Request, request_id: str) -> PreparationStatus:
        return session(request).preparation_status(request_id)

    @app.get("/v1/events/{event_id}/snapshot", dependencies=[Depends(authorized)])
    async def snapshot(
        request: Request, event_id: str, view: Literal["limited", "full"] = "limited"
    ) -> EventSnapshot:
        return session(request).snapshot(event_id, view)

    @app.post("/v1/focus", dependencies=[Depends(authorized)])
    async def focus(request: Request, command: FocusCommand) -> EventSnapshot:
        return await session(request).focus(command)

    @app.post("/v1/events/{event_id}/version-policy", dependencies=[Depends(authorized)])
    async def version_policy(
        request: Request, event_id: str, command: VersionPolicyCommand
    ) -> EventSnapshot:
        return await session(request).accept_version_policy(event_id, command)

    @app.post("/v1/session/pause", dependencies=[Depends(authorized)])
    async def pause(request: Request, command: PauseCommand) -> dict[str, bool]:
        return await session(request).pause(command)

    @app.post("/v1/session/shutdown", dependencies=[Depends(authorized)])
    async def shutdown(request: Request) -> dict[str, bool]:
        saved = await session(request).shutdown()
        request.app.state.shutdown_requested = True
        return saved

    @app.post("/v1/session/heartbeat", dependencies=[Depends(authorized)])
    async def heartbeat(request: Request) -> dict[str, bool]:
        return await session(request).heartbeat()

    @app.post("/v1/events/{event_id}/interventions", dependencies=[Depends(authorized)])
    async def intervention(
        request: Request, response: Response, event_id: str, command: InterventionCommand
    ) -> InterventionResponse:
        result = await session(request).intervene(event_id, command)
        response.status_code = 200 if result.status == "unavailable" else 202
        return result

    @app.post(
        "/v1/events/{event_id}/interventions/{intervention_id}/cancel",
        dependencies=[Depends(authorized)],
    )
    async def cancel_intervention(
        request: Request, event_id: str, intervention_id: str, command: CancelInterventionCommand
    ) -> InterventionResponse:
        return await session(request).cancel_intervention(event_id, intervention_id, command)

    @app.websocket("/v1/stream")
    async def stream(websocket: WebSocket, view: Literal["limited", "full"] = "limited") -> None:
        scheme, _, credential = websocket.headers.get("authorization", "").partition(" ")
        if (
            scheme.lower() != "bearer"
            or not credential.isascii()
            or not secrets.compare_digest(credential, token)
        ):
            await websocket.close(code=1008, reason="需要有效的本地会话凭证。")
            return
        game_session = cast(GameSession, websocket.app.state.session)
        await websocket.accept()
        subscription = game_session.subscribe(view)
        incoming = asyncio.create_task(websocket.receive())
        outgoing = asyncio.create_task(subscription.queue.get())
        try:
            while True:
                done, _ = await asyncio.wait(
                    [incoming, outgoing], return_when=asyncio.FIRST_COMPLETED
                )
                if incoming in done:
                    if incoming.result()["type"] != "websocket.disconnect":
                        await websocket.close(code=1003, reason="该通道仅提供状态通知。")
                    return
                await websocket.send_json(outgoing.result().model_dump(mode="json"))
                outgoing = asyncio.create_task(subscription.queue.get())
        except WebSocketDisconnect:
            pass
        finally:
            incoming.cancel()
            outgoing.cancel()
            await asyncio.gather(incoming, outgoing, return_exceptions=True)
            game_session.unsubscribe(subscription)

    return app
