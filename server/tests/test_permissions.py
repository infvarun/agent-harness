import pytest
from copilot.session_events import PermissionRequestCustomTool, PermissionRequestShell

from agent_harness.permissions import Classified, classify, decide


def c(risk, tool="t"):
    return Classified("tool", risk, tool, "summary")


@pytest.mark.parametrize(
    "mode,perm,risk,expected",
    [
        ("agent", "ask_before_edits", "read", "allow"),
        ("agent", "ask_before_edits", "edit", "ask"),
        ("agent", "ask_before_edits", "execute", "ask"),
        ("agent", "ask_always", "read", "ask"),
        ("agent", "auto", "execute", "allow"),
        ("plan", "auto", "edit", "deny"),
        ("plan", "auto", "read", "allow"),
        ("ask", "auto", "edit", "deny"),
        ("ask", "ask_always", "read", "ask"),
    ],
)
def test_decide_matrix(mode, perm, risk, expected):
    verdict, feedback = decide(c(risk), mode, perm, set())
    assert verdict == expected
    assert (feedback is not None) == (expected == "deny")


def test_session_grant_skips_prompt_but_not_plan_mode():
    assert decide(c("edit", "create_note"), "agent", "ask_always", {"create_note"})[0] == "allow"
    assert decide(c("edit", "create_note"), "plan", "ask_always", {"create_note"})[0] == "deny"


def test_unknown_custom_tool_counts_as_edit():
    req = PermissionRequestCustomTool(tool_description="d", tool_name="mystery", args={})
    assert classify(req, {}).risk == "edit"
    assert classify(req, {"mystery": "read"}).risk == "read"


def test_shell_is_execute():
    req = PermissionRequestShell(
        can_offer_session_approval=False, commands=[], full_command_text="rm -rf /", has_write_file_redirection=False, intention="Delete", possible_paths=[], possible_urls=[]
    )
    assert classify(req, {}).risk == "execute"
