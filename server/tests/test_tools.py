import asyncio

from copilot.tools import ToolInvocation
from pydantic import BaseModel, Field

from agent_harness import tool


class NoteIn(BaseModel):
    title: str = Field(description="Title")


@tool(description="Create a note")
def create_note(params: NoteIn) -> dict:
    return {"created": params.title}


@tool(description="Search notes", risk="read")
async def search_notes(query: str, limit: int = 5) -> list[str]:
    return [f"{query}-{i}" for i in range(limit)]


@tool(description="Always fails", risk="read")
def broken() -> str:
    raise ValueError("boom")


def run(t, args):
    return asyncio.run(t.to_copilot().handler(ToolInvocation(tool_name=t.name, arguments=args)))


def test_defaults_to_edit_and_pydantic_schema():
    assert create_note.risk == "edit"
    assert create_note.parameters["properties"]["title"]["description"] == "Title"
    assert run(create_note, {"title": "x"}).text_result_for_llm == '{"created": "x"}'


def test_keyword_schema_and_async():
    assert search_notes.parameters["required"] == ["query"]
    assert search_notes.parameters["properties"]["limit"]["type"] == "integer"
    assert run(search_notes, {"query": "a", "limit": 2}).text_result_for_llm == '["a-0", "a-1"]'


def test_errors_go_back_to_the_model():
    result = run(broken, {})
    assert result.result_type == "failure"
    assert "boom" in result.text_result_for_llm
