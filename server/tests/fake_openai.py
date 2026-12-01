"""A tiny OpenAI-compatible chat server that stands in for Ollama in tests.

Behaviour is scripted: if the last message is from the user and a tool is
available whose name appears in the user's text, it asks for that tool. After
a tool result it answers with plain text quoting the result.
"""
from __future__ import annotations

import json
import time
import uuid

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, StreamingResponse

app = FastAPI()
REQUESTS: list[dict] = []


@app.get("/v1/models")
async def models():
    return {"object": "list", "data": [{"id": "fake-model", "object": "model", "owned_by": "test"}]}


@app.get("/api/tags")
async def tags():
    return {"models": [{"name": "fake-model:latest", "model": "fake-model:latest", "size": 1}]}


def _plan(body: dict) -> dict:
    messages = body.get("messages", [])
    tools = {t["function"]["name"]: t["function"].get("parameters") or {} for t in body.get("tools", []) if t.get("type") == "function"}
    last = messages[-1] if messages else {}
    if last.get("role") == "tool":
        content = last.get("content")
        if isinstance(content, list):
            content = " ".join(p.get("text", "") for p in content if isinstance(p, dict))
        return {"text": f"Tool said: {content}"}
    text = last.get("content") or ""
    if isinstance(text, list):
        text = " ".join(p.get("text", "") for p in text if isinstance(p, dict))
    for name, schema in tools.items():
        if name in text:
            return {"tool": name, "args": _fake_args(schema)}
    return {"text": "Hello from the fake model."}


def _fake_args(schema: dict) -> dict:
    """Fill required arguments: strings get "from-fake", numbers get 1."""
    props = schema.get("properties", {})
    out = {}
    for key in schema.get("required", []):
        kind = props.get(key, {}).get("type")
        out[key] = 1 if kind in ("integer", "number") else True if kind == "boolean" else "from-fake"
    return out


def _chunk(cid: str, delta: dict, finish: str | None = None) -> str:
    payload = {
        "id": cid,
        "object": "chat.completion.chunk",
        "created": int(time.time()),
        "model": "fake-model",
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    return f"data: {json.dumps(payload)}\n\n"


@app.post("/v1/chat/completions")
async def chat(request: Request):
    body = await request.json()
    REQUESTS.append(body)
    plan = _plan(body)
    cid = f"chatcmpl-{uuid.uuid4().hex[:8]}"
    if not body.get("stream"):
        if "tool" in plan:
            msg = {"role": "assistant", "content": None, "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": plan["tool"], "arguments": json.dumps(plan["args"])}}]}
            finish = "tool_calls"
        else:
            msg = {"role": "assistant", "content": plan["text"]}
            finish = "stop"
        return JSONResponse({"id": cid, "object": "chat.completion", "created": int(time.time()), "model": "fake-model", "choices": [{"index": 0, "message": msg, "finish_reason": finish}], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}})

    def gen():
        yield _chunk(cid, {"role": "assistant"})
        if "tool" in plan:
            yield _chunk(cid, {"tool_calls": [{"index": 0, "id": f"call_{uuid.uuid4().hex[:6]}", "type": "function", "function": {"name": plan["tool"], "arguments": json.dumps(plan["args"])}}]})
            yield _chunk(cid, {}, "tool_calls")
        else:
            for word in plan["text"].split(" "):
                yield _chunk(cid, {"content": word + " "})
            yield _chunk(cid, {}, "stop")
        usage = {"id": cid, "object": "chat.completion.chunk", "created": int(time.time()), "model": "fake-model", "choices": [], "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15}}
        yield f"data: {json.dumps(usage)}\n\n"
        yield "data: [DONE]\n\n"

    return StreamingResponse(gen(), media_type="text/event-stream")
