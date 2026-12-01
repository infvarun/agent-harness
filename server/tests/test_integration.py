"""End-to-end: real Copilot runtime, harness HTTP API, fake Ollama-compatible model.

The fake model calls a tool when the user's text names it, then answers with
the tool's result. That is enough to exercise streaming, tool calls,
permission prompts, plan mode and resuming a stored session.
"""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from fastapi import FastAPI

from agent_harness import Harness, HarnessConfig, create_router, harness_lifespan, tool
from conftest import ServerThread, free_port

pytestmark = pytest.mark.integration

NOTES: list[str] = []


@tool(description="List the saved notes", risk="read")
def list_notes() -> list[str]:
    return NOTES or ["(no notes)"]


@tool(description="Save a note")
def save_note(note: str) -> str:
    NOTES.append(note)
    return f"saved {note}"


def make_app(base_url: str, home) -> tuple[FastAPI, Harness]:
    cfg = HarnessConfig(
        model_base_url=base_url + "/v1",
        ollama_api_url=base_url,
        base_directory=home,
        context_tokens=16_000,
        permission_timeout=30,
    )
    harness = Harness(cfg, tools=[list_notes, save_note])
    app = FastAPI(lifespan=harness_lifespan(harness))
    app.include_router(create_router(harness), prefix="/api/agent")
    return app, harness


async def collect(client: httpx.AsyncClient, sid: str, until, on_event=None, timeout=60.0) -> list[dict]:
    """Read the SSE stream until ``until(events)`` is true."""
    events: list[dict] = []

    async def run():
        async with client.stream("GET", f"/api/agent/sessions/{sid}/events") as r:
            async for line in r.aiter_lines():
                if not line.startswith("data: "):
                    continue
                evt = json.loads(line[6:])
                events.append(evt)
                if on_event:
                    await on_event(evt)
                if until(events):
                    return

    await asyncio.wait_for(run(), timeout)
    return events


def idle_after_user(events):
    seen_user = any(e["type"] == "message.user" for e in events)
    return seen_user and events[-1]["type"] == "session.state" and any(e["type"] == "turn.idle" for e in events)


@pytest.fixture
def server(fake_model_server, tmp_path):
    NOTES.clear()
    app, harness = make_app(fake_model_server, tmp_path / "home")
    with ServerThread(app, free_port()) as srv:
        yield f"http://127.0.0.1:{srv.port}", tmp_path / "home"


async def test_info_lists_ollama_models(server):
    url, _ = server
    async with httpx.AsyncClient(base_url=url) as c:
        info = (await c.get("/api/agent/info")).json()
    assert info["models"] == [{"id": "fake-model:latest", "label": "fake-model"}]
    assert info["default_model"] == "fake-model:latest"


async def test_read_tool_runs_without_asking_and_streams(server):
    url, _ = server
    async with httpx.AsyncClient(base_url=url, timeout=60) as c:
        sid = (await c.post("/api/agent/sessions", json={})).json()["id"]
        assert (await c.post(f"/api/agent/sessions/{sid}/messages", json={"text": "please list_notes"})).status_code == 202
        events = await collect(c, sid, idle_after_user)
    types = [e["type"] for e in events]
    assert "permission.request" not in types
    user = next(e for e in events if e["type"] == "message.user")
    assert user["text"] == "please list_notes"
    start = next(e for e in events if e["type"] == "tool.start")
    end = next(e for e in events if e["type"] == "tool.end")
    assert start["name"] == "list_notes" and end["ok"] is True
    assert "message.delta" in types
    final = [e for e in events if e["type"] == "message.end"][-1]
    assert "(no notes)" in final["text"]
    seqs = [e["seq"] for e in events]
    assert seqs == sorted(seqs)


async def test_edit_tool_asks_then_runs_when_approved(server):
    url, _ = server
    async with httpx.AsyncClient(base_url=url, timeout=60) as c:
        sid = (await c.post("/api/agent/sessions", json={})).json()["id"]
        await c.post(f"/api/agent/sessions/{sid}/messages", json={"text": "save_note please"})

        async def approve(evt):
            if evt["type"] == "permission.request":
                assert evt["tool"] == "save_note" and evt["risk"] == "edit"
                r = await c.post(f"/api/agent/sessions/{sid}/permissions/{evt['request_id']}", json={"decision": "approve"})
                assert r.status_code == 200

        events = await collect(c, sid, idle_after_user, approve)
    assert NOTES == ["from-fake"]
    resolved = next(e for e in events if e["type"] == "permission.resolved")
    assert resolved["decision"] == "approve"


async def test_denied_edit_does_not_run(server):
    url, _ = server
    async with httpx.AsyncClient(base_url=url, timeout=60) as c:
        sid = (await c.post("/api/agent/sessions", json={})).json()["id"]
        await c.post(f"/api/agent/sessions/{sid}/messages", json={"text": "save_note please"})

        async def deny(evt):
            if evt["type"] == "permission.request":
                await c.post(f"/api/agent/sessions/{sid}/permissions/{evt['request_id']}", json={"decision": "deny", "feedback": "not now"})

        events = await collect(c, sid, idle_after_user, deny)
    assert NOTES == []
    end = next(e for e in events if e["type"] == "tool.end")
    assert end["ok"] is False


async def test_plan_mode_denies_edits_without_asking(server):
    url, _ = server
    async with httpx.AsyncClient(base_url=url, timeout=60) as c:
        sid = (await c.post("/api/agent/sessions", json={"mode": "plan"})).json()["id"]
        await c.post(f"/api/agent/sessions/{sid}/messages", json={"text": "save_note please"})
        events = await collect(c, sid, idle_after_user)
    assert NOTES == []
    assert not any(e["type"] == "permission.request" for e in events)


async def test_stored_session_resumes_with_transcript(fake_model_server, tmp_path):
    home = tmp_path / "home"
    app, _ = make_app(fake_model_server, home)
    with ServerThread(app, free_port()) as srv:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{srv.port}", timeout=60) as c:
            sid = (await c.post("/api/agent/sessions", json={})).json()["id"]
            await c.post(f"/api/agent/sessions/{sid}/messages", json={"text": "hello there"})
            await collect(c, sid, idle_after_user)

    app2, _ = make_app(fake_model_server, home)
    with ServerThread(app2, free_port()) as srv:
        async with httpx.AsyncClient(base_url=f"http://127.0.0.1:{srv.port}", timeout=60) as c:
            sessions = (await c.get("/api/agent/sessions")).json()
            assert [s["id"] for s in sessions] == [sid]
            assert sessions[0]["title"] == "hello there"
            events = await collect(c, sid, lambda ev: any(e["type"] == "session.state" for e in ev))
    texts = [(e["type"], e.get("text")) for e in events if e["type"] in ("message.user", "message.end")]
    assert texts[0] == ("message.user", "hello there")
    assert texts[1][0] == "message.end" and "Hello from the fake model" in texts[1][1]
