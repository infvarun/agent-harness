"""FastAPI router exposing a Harness over HTTP + Server-Sent Events.

Mount it in your app:

    harness = Harness(HarnessConfig.from_env(), tools=[...])
    app = FastAPI(lifespan=harness_lifespan(harness))
    app.include_router(create_router(harness), prefix="/api/agent")

Put your own authentication in front of it (``dependencies=[Depends(...)]``):
the router itself trusts every caller.
"""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from typing import Any, AsyncIterator, Sequence

from fastapi import APIRouter, Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import StreamingResponse

from .engine import Harness, HarnessError
from .protocol import CreateSession, HarnessInfo, PermissionAnswer, SendMessage, SessionInfo, UpdateSession

KEEPALIVE_SECONDS = 15


def harness_lifespan(harness: Harness):
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        await harness.start()
        try:
            yield
        finally:
            await harness.stop()

    return lifespan


def create_router(harness: Harness, dependencies: Sequence[Any] | None = None) -> APIRouter:
    router = APIRouter(dependencies=list(dependencies or []))

    async def guard(coro):
        try:
            return await coro
        except HarnessError as exc:
            raise HTTPException(exc.status, str(exc)) from exc

    @router.get("/info", response_model=HarnessInfo)
    async def info(refresh: bool = False) -> HarnessInfo:
        if refresh:
            await harness.list_models(refresh=True)
        return await harness.info()

    @router.get("/sessions", response_model=list[SessionInfo])
    async def list_sessions() -> list[SessionInfo]:
        return await harness.list_sessions()

    @router.post("/sessions", response_model=SessionInfo, status_code=201)
    async def create_session(body: CreateSession) -> SessionInfo:
        return await guard(harness.create_session(body))

    @router.get("/sessions/{session_id}", response_model=SessionInfo)
    async def get_session(session_id: str) -> SessionInfo:
        return (await guard(harness.get_session(session_id))).info

    @router.patch("/sessions/{session_id}", response_model=SessionInfo)
    async def update_session(session_id: str, body: UpdateSession) -> SessionInfo:
        return await guard(harness.update_session(session_id, body))

    @router.delete("/sessions/{session_id}", status_code=204)
    async def delete_session(session_id: str) -> None:
        await guard(harness.delete_session(session_id))

    @router.post("/sessions/{session_id}/messages", status_code=202)
    async def send_message(session_id: str, body: SendMessage) -> dict[str, bool]:
        await guard(harness.send(session_id, body.text))
        return {"accepted": True}

    @router.post("/sessions/{session_id}/cancel", status_code=202)
    async def cancel(session_id: str) -> dict[str, bool]:
        await guard(harness.cancel(session_id))
        return {"accepted": True}

    @router.post("/sessions/{session_id}/permissions/{request_id}")
    async def answer_permission(session_id: str, request_id: str, body: PermissionAnswer) -> dict[str, bool]:
        try:
            harness.answer_permission(session_id, request_id, body.decision, body.feedback)
        except HarnessError as exc:
            raise HTTPException(exc.status, str(exc)) from exc
        return {"ok": True}

    @router.get("/sessions/{session_id}/events")
    async def events(
        session_id: str,
        request: Request,
        after: int = 0,
        last_event_id: str | None = Header(default=None),
    ) -> StreamingResponse:
        live = await guard(harness.get_session(session_id))
        if last_event_id and last_event_id.isdigit():
            after = max(after, int(last_event_id))
        backlog, queue = live.hub.subscribe(after)

        async def stream() -> AsyncIterator[str]:
            try:
                yield "retry: 2000\n\n"
                for evt in backlog:
                    yield _sse(evt)
                while True:
                    if await request.is_disconnected():
                        break
                    try:
                        evt = await asyncio.wait_for(queue.get(), KEEPALIVE_SECONDS)
                    except asyncio.TimeoutError:
                        yield ": keepalive\n\n"
                        continue
                    yield _sse(evt)
            finally:
                live.hub.unsubscribe(queue)

        return StreamingResponse(
            stream(),
            media_type="text/event-stream",
            headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
        )

    return router


def _sse(evt: dict[str, Any]) -> str:
    return f"id: {evt['seq']}\nevent: harness\ndata: {json.dumps(evt, default=str)}\n\n"
