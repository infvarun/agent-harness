"""Permission policy: which tool calls run, which are denied, which ask a person.

The policy is enforced here, on the server. The UI only displays requests and
sends answers; a client can't skip a check by changing its own state.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal

from copilot.session_events import (
    PermissionRequestCustomTool,
    PermissionRequestMcp,
    PermissionRequestRead,
    PermissionRequestShell,
    PermissionRequestUrl,
    PermissionRequestWrite,
)

from .tools import Risk

# "ask_always": every tool call asks. "ask_before_edits": reads run, edits and
# commands ask. "auto": everything runs (use only with trusted tools).
PermissionMode = Literal["ask_always", "ask_before_edits", "auto"]
# "agent": acts with tools. "ask": answers only; anything but reads is denied.
# "plan": reads allowed; edits denied with a note to describe them instead.
ChatMode = Literal["agent", "ask", "plan"]
Verdict = Literal["allow", "ask", "deny"]


@dataclass
class Classified:
    kind: str  # "tool" | "mcp" | "write" | "shell" | "read" | "url" | other
    risk: Risk
    tool: str
    summary: str
    args: Any = None
    diff: str | None = None
    tool_call_id: str | None = None


def classify(request: Any, tool_risks: dict[str, Risk]) -> Classified:
    call_id = getattr(request, "tool_call_id", None)
    match request:
        case PermissionRequestCustomTool():
            # Unknown custom tools are treated as edits.
            risk = tool_risks.get(request.tool_name, "edit")
            return Classified("tool", risk, request.tool_name, request.tool_description or request.tool_name, request.args, None, call_id)
        case PermissionRequestMcp():
            risk: Risk = "read" if request.read_only else "edit"
            label = f"{request.server_display_name or request.server_name}: {request.tool_title or request.tool_name}"
            return Classified("mcp", risk, request.tool_name, label, request.args, None, call_id)
        case PermissionRequestWrite():
            return Classified("write", "edit", "write", request.intention or f"Edit {request.file_name}", None, request.diff, call_id)
        case PermissionRequestShell():
            return Classified("shell", "execute", "shell", request.intention or request.full_command_text, request.full_command_text, None, call_id)
        case PermissionRequestRead():
            return Classified("read", "read", "read", request.intention or f"Read {request.path}", None, None, call_id)
        case PermissionRequestUrl():
            return Classified("url", "read", "fetch", request.intention or f"Fetch {request.url}", request.url, None, call_id)
    return Classified(type(request).__name__, "execute", type(request).__name__, type(request).__name__, None, None, call_id)


def decide(c: Classified, chat_mode: ChatMode, permission_mode: PermissionMode, session_grants: set[str]) -> tuple[Verdict, str | None]:
    """Return the verdict and, for denials, feedback the model will read."""
    if chat_mode == "ask" and c.risk != "read":
        return "deny", "Ask mode is read-only. Answer from what you can read, without calling tools that change anything."
    if chat_mode == "plan" and c.risk != "read":
        return "deny", "Plan mode is read-only. Describe the change you would make instead of making it."
    if c.tool in session_grants:
        return "allow", None
    if permission_mode == "auto":
        return "allow", None
    if permission_mode == "ask_before_edits" and c.risk == "read":
        return "allow", None
    return "ask", None
