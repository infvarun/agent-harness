"""App tools with a declared risk level.

The risk level decides whether "Ask before edits" prompts for a call. A tool
that changes anything must not be declared ``read``: it would then run without
asking. Tools default to ``edit`` for that reason.
"""
from __future__ import annotations

import inspect
import json
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Literal

from copilot.tools import Tool, ToolInvocation, ToolResult
from pydantic import BaseModel

Risk = Literal["read", "edit", "execute"]
Handler = Callable[..., Any | Awaitable[Any]]


@dataclass
class AppTool:
    name: str
    description: str
    handler: Handler
    parameters: dict[str, Any]
    risk: Risk = "edit"
    params_model: type[BaseModel] | None = None

    def to_copilot(self) -> Tool:
        async def run(invocation: ToolInvocation) -> ToolResult:
            args = invocation.arguments or {}
            try:
                if self.params_model is not None:
                    value = self.handler(self.params_model.model_validate(args))
                else:
                    # Local models sometimes add arguments the tool doesn't take; drop them.
                    known = self.parameters.get("properties", {})
                    value = self.handler(**{k: v for k, v in args.items() if k in known})
                if inspect.isawaitable(value):
                    value = await value
            except Exception as exc:  # reported to the model so it can recover
                return ToolResult(text_result_for_llm=f"Error: {exc}", result_type="failure", error=str(exc))
            if isinstance(value, ToolResult):
                return value
            if isinstance(value, BaseModel):
                value = value.model_dump(mode="json")
            text = value if isinstance(value, str) else json.dumps(value, default=str)
            return ToolResult(text_result_for_llm=text)

        # Permission is decided by the harness policy, so never skip it here.
        return Tool(name=self.name, description=self.description, handler=run, parameters=self.parameters)


def tool(
    *,
    description: str,
    risk: Risk = "edit",
    name: str | None = None,
) -> Callable[[Handler], AppTool]:
    """Decorate a function to expose it to the agent.

    The function takes either one Pydantic model argument, or plain keyword
    arguments described by type hints (str, int, float, bool).
    """

    def wrap(fn: Handler) -> AppTool:
        sig = inspect.signature(fn)
        params = list(sig.parameters.values())
        hints = inspect.get_annotations(fn, eval_str=True)
        if len(params) == 1 and isinstance(hints.get(params[0].name), type) and issubclass(hints[params[0].name], BaseModel):
            model = hints[params[0].name]
            schema = model.model_json_schema()
            return AppTool(fn.__name__ if name is None else name, description, fn, schema, risk, model)
        props: dict[str, Any] = {}
        required: list[str] = []
        type_map = {str: "string", int: "integer", float: "number", bool: "boolean"}
        for p in params:
            props[p.name] = {"type": type_map.get(hints.get(p.name, str), "string")}
            if p.default is inspect.Parameter.empty:
                required.append(p.name)
        schema = {"type": "object", "properties": props, "required": required}
        return AppTool(fn.__name__ if name is None else name, description, fn, schema, risk)

    return wrap
