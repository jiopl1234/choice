"""Run the single-process local authority configured by the desktop launcher."""

import asyncio
import ipaddress
import os

import uvicorn
from fastapi import FastAPI

from choice.app import create_app


async def serve(app: FastAPI, host: str, port: int) -> None:
    server = uvicorn.Server(uvicorn.Config(app, host=host, port=port, workers=1, log_level="info"))

    async def observe_saved_shutdown() -> None:
        while not server.should_exit:
            if app.state.shutdown_requested:
                server.should_exit = True
                return
            await asyncio.sleep(0.05)

    observer = asyncio.create_task(observe_saved_shutdown(), name="choice-saved-shutdown")
    try:
        await server.serve()
    finally:
        observer.cancel()
        try:
            await observer
        except asyncio.CancelledError:
            pass


def main() -> None:
    host = os.environ.get("CHOICE_HOST", "127.0.0.1")
    try:
        if not ipaddress.ip_address(host).is_loopback:
            raise ValueError("服务只允许监听本机回环地址。")
        port = int(os.environ.get("CHOICE_PORT", "8765"))
        if not 1 <= port <= 65535:
            raise ValueError("CHOICE_PORT 必须位于 1 到 65535 之间。")
        token = os.environ.get("CHOICE_SESSION_TOKEN")
        if not token or not token.strip():
            raise ValueError(
                "请通过 tools/run_game.py 启动，或配置 CHOICE_SESSION_TOKEN 本地临时凭证。"
            )
        app = create_app(
            db_path=os.environ.get("CHOICE_DB_PATH", "data/choice.sqlite3"),
            session_token=token,
            template_path=os.environ.get("CHOICE_TEMPLATE_PATH"),
        )
    except ValueError as error:
        raise SystemExit(str(error)) from error
    asyncio.run(serve(app, host, port))


if __name__ == "__main__":
    main()
