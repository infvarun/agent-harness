"""Wire protocol between the harness server and any UI.

Every event is a JSON object with ``type`` and a per-session sequence number
``seq``. Clients reconnect with ``Last-Event-ID: <seq>`` to receive what they
missed. The TypeScript mirror lives in packages/client/src/protocol.ts.
"""
from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel

from .permissions import ChatMode, PermissionMode


class ModelInfo(BaseModel):
    id: str
    label: str


class SessionInfo(BaseModel):
    id: str
    title: str
    model: str | None = None
    effort: str | None = None
    mode: ChatMode = "agent"
    permission_mode: PermissionMode = "ask_before_edits"
    busy: bool = False
    updated_at: str | None = None


class HarnessInfo(BaseModel):
    models: list[ModelInfo]
    default_model: str | None
    efforts: list[str]
    default_effort: str | None
    modes: list[ChatMode] = ["agent", "ask", "plan"]
    permission_modes: list[PermissionMode] = ["ask_always", "ask_before_edits", "auto"]
    context_tokens: int


class CreateSession(BaseModel):
    model: str | None = None
    effort: str | None = None
    mode: ChatMode = "agent"
    permission_mode: PermissionMode = "ask_before_edits"


class UpdateSession(BaseModel):
    model: str | None = None
    effort: str | None = None
    mode: ChatMode | None = None
    permission_mode: PermissionMode | None = None
    title: str | None = None


class SendMessage(BaseModel):
    text: str


class PermissionAnswer(BaseModel):
    decision: Literal["approve", "approve_session", "deny"]
    feedback: str | None = None


EventType = Literal[
    "session.state",
    "message.user",
    "message.start",
    "message.delta",
    "message.end",
    "reasoning.delta",
    "tool.start",
    "tool.end",
    "permission.request",
    "permission.resolved",
    "usage",
    "turn.idle",
    "error",
]


def event(type_: EventType, **data: Any) -> dict[str, Any]:
    return {"type": type_, **data}
