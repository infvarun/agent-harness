"""Harness engine: wraps the Copilot SDK and turns its events into the wire protocol.

One ``Harness`` owns one Copilot runtime (``mode="empty"``: no built-in file or
shell tools, only the tools you register). Each chat session has an event hub
that buffers protocol events so a UI can reconnect without losing anything.
"""
from __future__ import annotations

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any

import httpx
from copilot import CopilotClient, RuntimeConnection
from copilot.rpc import (
    PermissionDecisionApproveOnce,
    PermissionDecisionReject,
)
from copilot.session_events import (
    AssistantMessageData,
    AssistantMessageDeltaData,
    AssistantMessageStartData,
    AssistantReasoningDeltaData,
    SessionErrorData,
    SessionIdleData,
    SessionTitleChangedData,
    SessionUsageInfoData,
    ToolExecutionCompleteData,
    ToolExecutionStartData,
    UserMessageData,
)

from .config import HarnessConfig
from .permissions import ChatMode, PermissionMode, classify, decide
from .protocol import CreateSession, HarnessInfo, ModelInfo, SessionInfo, UpdateSession, event
from .tools import AppTool

log = logging.getLogger("agent_harness")

PROVIDER = "local"
MAX_BUFFERED_EVENTS = 5000
MODE_NOTES: dict[str, str] = {
    "ask": "[Ask mode: answer the question. Only use tools that read information; do not change anything.]",
    "plan": "[Plan mode: investigate with read-only tools, then reply with a step-by-step plan. Do not make changes.]",
}


class HarnessError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


class EventHub:
    """Ordered, replayable event stream for one session."""

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.seq = 0
        self.subscribers: set[asyncio.Queue[dict[str, Any]]] = set()

    def publish(self, evt: dict[str, Any]) -> dict[str, Any]:
        self.seq += 1
        evt = {**evt, "seq": self.seq}
        self.events.append(evt)
        if len(self.events) > MAX_BUFFERED_EVENTS:
            del self.events[: len(self.events) - MAX_BUFFERED_EVENTS]
        for q in list(self.subscribers):
            q.put_nowait(evt)
        return evt

    def subscribe(self, after: int = 0) -> tuple[list[dict[str, Any]], asyncio.Queue[dict[str, Any]]]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue()
        self.subscribers.add(q)
        return [e for e in self.events if e["seq"] > after], q

    def unsubscribe(self, q: asyncio.Queue[dict[str, Any]]) -> None:
        self.subscribers.discard(q)


@dataclass
class LiveSession:
    info: SessionInfo
    sdk: Any = None
    hub: EventHub = field(default_factory=EventHub)
    pending: dict[str, asyncio.Future[tuple[str, str | None]]] = field(default_factory=dict)
    grants: set[str] = field(default_factory=set)
    streamed: set[str] = field(default_factory=set)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Harness:
    def __init__(self, config: HarnessConfig | None = None, tools: list[AppTool] | None = None, *, client: Any = None):
        self.config = config or HarnessConfig.from_env()
        self.tools = list(tools or [])
        self.tool_risks = {t.name: t.risk for t in self.tools}
        self._client = client
        self._sessions: dict[str, LiveSession] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self._meta_path = self.config.base_directory / "harness-sessions.json"
        self._meta: dict[str, dict[str, Any]] = {}
        self._models_cache: list[ModelInfo] | None = None

    # ------------------------------------------------------------------ lifecycle
    async def start(self) -> None:
        self._loop = asyncio.get_running_loop()
        self.config.base_directory.mkdir(parents=True, exist_ok=True)
        if self._meta_path.exists():
            try:
                self._meta = json.loads(self._meta_path.read_text())
            except (OSError, ValueError):
                log.warning("Could not read %s; starting with empty session settings", self._meta_path)
        if self._client is None:
            self._client = CopilotClient(
                mode="empty",
                runtime=RuntimeConnection.for_default(base_directory=str(self.config.base_directory.resolve())),
            )
        await self._client.start()

    async def stop(self) -> None:
        for live in self._sessions.values():
            for fut in live.pending.values():
                if not fut.done():
                    fut.set_result(("deny", "The server is shutting down."))
        if self._client is not None:
            await self._client.stop()

    # ------------------------------------------------------------------ models
    async def list_models(self, refresh: bool = False) -> list[ModelInfo]:
        if self._models_cache is not None and not refresh:
            return self._models_cache
        names: list[str] = []
        if self.config.ollama_api_url:
            try:
                async with httpx.AsyncClient(timeout=5) as http:
                    r = await http.get(self.config.ollama_api_url.rstrip("/") + "/api/tags")
                    r.raise_for_status()
                    names = [m["name"] for m in r.json().get("models", [])]
            except (httpx.HTTPError, ValueError, KeyError) as exc:
                log.warning("Could not list Ollama models: %s", exc)
        for extra in self.config.extra_models:
            if extra not in names:
                names.append(extra)
        self._models_cache = [ModelInfo(id=n, label=n.removesuffix(":latest")) for n in names]
        return self._models_cache

    async def info(self) -> HarnessInfo:
        models = await self.list_models()
        default = self.config.default_model or (models[0].id if models else None)
        return HarnessInfo(
            models=models,
            default_model=default,
            efforts=list(self.config.efforts),
            default_effort=self.config.default_effort,
            context_tokens=self.config.context_tokens,
        )

    def _inference(self, models: list[str], effort: str | None) -> dict[str, Any]:
        provider: dict[str, Any] = {
            "name": PROVIDER,
            "type": "openai",
            "base_url": self.config.model_base_url,
            "model_provider": "ollama",
        }
        if self.config.api_key:
            provider["api_key"] = self.config.api_key
        inference: dict[str, Any] = {
            "providers": [provider],
            "models": [
                {"id": m, "provider": PROVIDER, "name": m, "max_prompt_tokens": self.config.context_tokens}
                for m in models
            ],
        }
        if effort:
            inference["reasoning_effort"] = effort
        return inference

    # ------------------------------------------------------------------ sessions
    def _session_options(self, live: LiveSession, models: list[str]) -> dict[str, Any]:
        opts: dict[str, Any] = {
            "permissions": {"on_request": self._permission_handler(live)},
            "github": {"capi": {"enabled": False}},
            "inference": self._inference(models, live.info.effort),
            "tools": {
                "definitions": [t.to_copilot() for t in self.tools],
                "available_tools": ["custom:*"],
            },
            "events": {"streaming": True},
        }
        if self.config.system_prompt:
            opts["system_message"] = {"mode": self.config.system_prompt_mode, "content": self.config.system_prompt}
        return opts

    async def _model_ids(self, wanted: str | None) -> list[str]:
        ids = [m.id for m in await self.list_models()]
        if wanted and wanted not in ids:
            ids.append(wanted)
        return ids

    async def create_session(self, req: CreateSession) -> SessionInfo:
        info = await self.info()
        model = req.model or info.default_model
        if not model:
            raise HarnessError(400, "No model available. Is Ollama running, and have you pulled a model?")
        session_id = str(uuid.uuid4())
        live = LiveSession(
            SessionInfo(
                id=session_id,
                title="New chat",
                model=model,
                effort=req.effort or self.config.default_effort,
                mode=req.mode,
                permission_mode=req.permission_mode,
                updated_at=_now(),
            )
        )
        opts = self._session_options(live, await self._model_ids(model))
        live.sdk = await self._client.create_session(session_id=session_id, model=f"{PROVIDER}/{model}", **opts)
        self._attach(live)
        self._sessions[session_id] = live
        self._save_meta(live.info)
        live.hub.publish(event("session.state", session=live.info.model_dump()))
        return live.info

    async def list_sessions(self) -> list[SessionInfo]:
        out: dict[str, SessionInfo] = {sid: s.info for sid, s in self._sessions.items()}
        try:
            for meta in await self._client.list_sessions():
                if meta.session_id in out:
                    continue
                saved = self._meta.get(meta.session_id, {})
                out[meta.session_id] = SessionInfo(
                    id=meta.session_id,
                    title=saved.get("title") or meta.summary or "Untitled chat",
                    model=saved.get("model"),
                    effort=saved.get("effort"),
                    mode=saved.get("mode", "agent"),
                    permission_mode=saved.get("permission_mode", "ask_before_edits"),
                    updated_at=meta.modified_time.isoformat() if meta.modified_time else None,
                )
        except Exception as exc:  # listing is best-effort; live sessions still show
            log.warning("Could not list stored sessions: %s", exc)
        return sorted(out.values(), key=lambda s: s.updated_at or "", reverse=True)

    async def get_session(self, session_id: str) -> LiveSession:
        live = self._sessions.get(session_id)
        if live is not None:
            return live
        saved = self._meta.get(session_id)
        known = saved is not None or any(m.session_id == session_id for m in await self._client.list_sessions())
        if not known:
            raise HarnessError(404, "Session not found")
        saved = saved or {}
        info = await self.info()
        model = saved.get("model") or info.default_model
        live = LiveSession(
            SessionInfo(
                id=session_id,
                title=saved.get("title") or "Chat",
                model=model,
                effort=saved.get("effort"),
                mode=saved.get("mode", "agent"),
                permission_mode=saved.get("permission_mode", "ask_before_edits"),
                updated_at=_now(),
            )
        )
        opts = self._session_options(live, await self._model_ids(model))
        live.sdk = await self._client.resume_session(session_id, model=f"{PROVIDER}/{model}" if model else None, **opts)
        # Rebuild the transcript from stored history before listening for new events.
        for ev in await live.sdk.get_events():
            for out in self._translate(live, ev, replay=True):
                live.hub.publish(out)
        live.info.busy = False
        self._attach(live)
        self._sessions[session_id] = live
        live.hub.publish(event("session.state", session=live.info.model_dump()))
        return live

    async def update_session(self, session_id: str, req: UpdateSession) -> SessionInfo:
        live = await self.get_session(session_id)
        info = live.info
        model_changed = req.model is not None and req.model != info.model
        effort_changed = req.effort is not None and req.effort != info.effort
        if model_changed or effort_changed:
            model = req.model or info.model
            await live.sdk.set_model(f"{PROVIDER}/{model}", reasoning_effort=req.effort or info.effort)
            info.model = model
            if req.effort is not None:
                info.effort = req.effort
        if req.mode is not None:
            info.mode = req.mode
        if req.permission_mode is not None:
            info.permission_mode = req.permission_mode
            if req.permission_mode != "auto":
                live.grants.clear()
        if req.title:
            info.title = req.title
        info.updated_at = _now()
        self._save_meta(info)
        live.hub.publish(event("session.state", session=info.model_dump()))
        return info

    async def delete_session(self, session_id: str) -> None:
        live = self._sessions.pop(session_id, None)
        if live is not None:
            self._deny_pending(live, "The chat was deleted.")
            try:
                await live.sdk.disconnect()
            except Exception:
                pass
        await self._client.delete_session(session_id)
        self._meta.pop(session_id, None)
        self._write_meta()

    async def send(self, session_id: str, text: str) -> None:
        text = text.strip()
        if not text:
            raise HarnessError(400, "Message is empty")
        live = await self.get_session(session_id)
        if live.info.busy:
            raise HarnessError(409, "The agent is still working on the last message. Cancel it or wait.")
        live.info.busy = True
        if live.info.title in ("New chat", "Chat"):
            live.info.title = text[:60]
            self._save_meta(live.info)
        live.info.updated_at = _now()
        live.hub.publish(event("session.state", session=live.info.model_dump()))
        note = MODE_NOTES.get(live.info.mode)
        prompt = f"{note}\n\n{text}" if note else text
        try:
            await live.sdk.send(prompt, display_prompt=text)
        except Exception as exc:
            live.info.busy = False
            live.hub.publish(event("error", message=f"Could not send the message: {exc}"))
            live.hub.publish(event("session.state", session=live.info.model_dump()))
            raise HarnessError(502, str(exc)) from exc

    async def cancel(self, session_id: str) -> None:
        live = await self.get_session(session_id)
        self._deny_pending(live, "The person cancelled this request.")
        await live.sdk.abort()

    def answer_permission(self, session_id: str, request_id: str, decision: str, feedback: str | None) -> None:
        live = self._sessions.get(session_id)
        fut = live.pending.get(request_id) if live else None
        if fut is None or fut.done():
            raise HarnessError(404, "That permission request is no longer waiting")
        fut.set_result((decision, feedback))

    # ------------------------------------------------------------------ internals
    def _attach(self, live: LiveSession) -> None:
        loop = self._loop or asyncio.get_running_loop()

        def on_event(ev: Any) -> None:
            # The runtime may call back from another thread; hop onto our loop.
            loop.call_soon_threadsafe(self._on_event, live, ev)

        live.sdk.on(on_event)

    def _on_event(self, live: LiveSession, ev: Any) -> None:
        for out in self._translate(live, ev, replay=False):
            live.hub.publish(out)

    def _translate(self, live: LiveSession, ev: Any, *, replay: bool) -> list[dict[str, Any]]:
        if getattr(ev, "agent_id", None):  # sub-agent chatter stays out of the main transcript
            return []
        d = ev.data
        match d:
            case UserMessageData():
                return [event("message.user", id=d.message_id or str(ev.id), text=d.content)]
            case AssistantMessageStartData():
                if replay:
                    return []
                live.streamed.add(d.message_id)
                return [event("message.start", id=d.message_id)]
            case AssistantMessageDeltaData():
                if replay or not d.delta_content:
                    return []
                return [event("message.delta", id=d.message_id, text=d.delta_content)]
            case AssistantReasoningDeltaData():
                if replay or not d.delta_content:
                    return []
                return [event("reasoning.delta", id=d.reasoning_id, text=d.delta_content)]
            case AssistantMessageData():
                if not d.content and d.message_id not in live.streamed:
                    return []
                live.streamed.discard(d.message_id)
                return [event("message.end", id=d.message_id, text=d.content or "")]
            case ToolExecutionStartData():
                return [event("tool.start", call_id=d.tool_call_id, name=d.tool_name, args=d.arguments)]
            case ToolExecutionCompleteData():
                result = d.result.content if d.result else None
                if result and len(result) > 4000:
                    result = result[:4000] + "…"
                return [
                    event(
                        "tool.end",
                        call_id=d.tool_call_id,
                        ok=bool(d.success),
                        result=result,
                        error=d.error.message if d.error else None,
                    )
                ]
            case SessionUsageInfoData():
                return [event("usage", current_tokens=d.current_tokens, token_limit=d.token_limit)]
            case SessionTitleChangedData():
                live.info.title = d.title
                self._save_meta(live.info)
                return [event("session.state", session=live.info.model_dump())]
            case SessionErrorData():
                return [event("error", message=d.message)]
            case SessionIdleData():
                if replay:
                    return []
                live.info.busy = False
                live.info.updated_at = _now()
                self._deny_pending(live, "The turn ended.")
                return [
                    event("turn.idle", aborted=bool(d.aborted)),
                    event("session.state", session=live.info.model_dump()),
                ]
        return []

    def _permission_handler(self, live: LiveSession):
        async def handler(request: Any, invocation: Any) -> Any:
            c = classify(request, self.tool_risks)
            verdict, feedback = decide(c, live.info.mode, live.info.permission_mode, live.grants)
            if verdict == "allow":
                return PermissionDecisionApproveOnce()
            if verdict == "deny":
                return PermissionDecisionReject(feedback=feedback)
            request_id = str(uuid.uuid4())
            loop = asyncio.get_running_loop()
            fut: asyncio.Future[tuple[str, str | None]] = loop.create_future()
            live.pending[request_id] = fut
            live.hub.publish(
                event(
                    "permission.request",
                    request_id=request_id,
                    call_id=c.tool_call_id,
                    kind=c.kind,
                    risk=c.risk,
                    tool=c.tool,
                    summary=c.summary,
                    args=c.args,
                    diff=c.diff,
                )
            )
            try:
                decision, note = await asyncio.wait_for(fut, self.config.permission_timeout)
            except asyncio.TimeoutError:
                decision, note = "deny", "Nobody answered the permission request in time."
            finally:
                live.pending.pop(request_id, None)
            live.hub.publish(event("permission.resolved", request_id=request_id, decision=decision))
            if decision == "approve_session":
                live.grants.add(c.tool)
                return PermissionDecisionApproveOnce()
            if decision == "approve":
                return PermissionDecisionApproveOnce()
            return PermissionDecisionReject(feedback=note or "The person denied this action.")

        return handler

    def _deny_pending(self, live: LiveSession, reason: str) -> None:
        for fut in list(live.pending.values()):
            if not fut.done():
                fut.set_result(("deny", reason))

    def _save_meta(self, info: SessionInfo) -> None:
        self._meta[info.id] = {
            "title": info.title,
            "model": info.model,
            "effort": info.effort,
            "mode": info.mode,
            "permission_mode": info.permission_mode,
        }
        self._write_meta()

    def _write_meta(self) -> None:
        try:
            self._meta_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._meta_path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._meta, indent=2))
            tmp.replace(self._meta_path)
        except OSError as exc:
            log.warning("Could not save session settings: %s", exc)
