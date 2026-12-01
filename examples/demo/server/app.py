"""Demo backend: a FastAPI app with the agent harness mounted at /api/agent.

Run from the repo root:
    pip install -e server[dev]
    uvicorn examples.demo.server.app:app --reload --port 8000
"""
from __future__ import annotations

from datetime import datetime

from fastapi import FastAPI
from pydantic import BaseModel, Field

from agent_harness import Harness, HarnessConfig, create_router, harness_lifespan, tool

NOTES: dict[int, str] = {1: "Buy milk", 2: "Call the bank about the card"}


@tool(description="List all saved notes with their ids.", risk="read")
def list_notes() -> dict[int, str]:
    return NOTES


@tool(description="Get the current date and time on the server.", risk="read")
def current_time() -> str:
    return datetime.now().isoformat(timespec="seconds")


class NewNote(BaseModel):
    text: str = Field(description="The note's text")


@tool(description="Save a new note. Returns the new note's id.")  # risk defaults to "edit"
def add_note(params: NewNote) -> dict[str, int]:
    note_id = max(NOTES, default=0) + 1
    NOTES[note_id] = params.text
    return {"id": note_id}


@tool(description="Delete a note by id.", risk="edit")
def delete_note(note_id: int) -> str:
    return f"deleted {NOTES.pop(note_id)}" if note_id in NOTES else f"no note {note_id}"


harness = Harness(
    HarnessConfig.from_env(
        system_prompt=(
            "You are the assistant inside a small notes app. Use the tools to read and change notes. "
            "Keep answers short."
        ),
    ),
    tools=[list_notes, current_time, add_note, delete_note],
)

app = FastAPI(title="agent-harness demo", lifespan=harness_lifespan(harness))
# Add your auth here, e.g. create_router(harness, dependencies=[Depends(require_user)]).
app.include_router(create_router(harness), prefix="/api/agent")
