import { act, cleanup, fireEvent, render, screen } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";
import { HarnessClient, type HarnessEvent } from "@agent-harness/client";
import { AgentPanel } from "./AgentPanel";

const info = {
  models: [{ id: "muse-glimmer:latest", label: "muse-glimmer" }],
  default_model: "muse-glimmer:latest",
  efforts: ["low", "medium"],
  default_effort: "medium",
  modes: ["agent", "ask", "plan"],
  permission_modes: ["ask_always", "ask_before_edits", "auto"],
  context_tokens: 32768,
};
const session = { id: "s1", title: "New chat", model: "muse-glimmer:latest", effort: "medium", mode: "agent", permission_mode: "ask_before_edits", busy: false, updated_at: null };

function fakeClient() {
  let push: (e: HarnessEvent) => void = () => {};
  const c = new HarnessClient({ endpoint: "/x" });
  c.info = vi.fn().mockResolvedValue(info);
  c.listSessions = vi.fn().mockResolvedValue([]);
  c.createSession = vi.fn().mockResolvedValue(session);
  c.send = vi.fn().mockResolvedValue({ accepted: true });
  c.answerPermission = vi.fn().mockResolvedValue({ ok: true });
  c.subscribe = vi.fn((_id, onEvent) => {
    push = onEvent;
    return () => {};
  }) as HarnessClient["subscribe"];
  return { c, push: (e: HarnessEvent) => act(() => push(e)) };
}

afterEach(cleanup);

describe("AgentPanel", () => {
  it("creates a session with the picked settings, sends, and answers a permission prompt", async () => {
    const { c, push } = fakeClient();
    render(<AgentPanel client={c} />);
    await screen.findByRole("option", { name: "muse-glimmer" });

    fireEvent.change(screen.getByLabelText("Mode"), { target: { value: "plan" } });
    fireEvent.change(screen.getByLabelText("Message"), { target: { value: "save a note" } });
    await act(async () => {
      fireEvent.keyDown(screen.getByLabelText("Message"), { key: "Enter" });
    });
    expect(c.createSession).toHaveBeenCalledWith({ model: "muse-glimmer:latest", effort: "medium", mode: "plan", permission_mode: "ask_before_edits" });
    expect(c.send).toHaveBeenCalledWith("s1", "save a note");

    push({ type: "session.state", seq: 1, session: { ...session, busy: true } });
    push({ type: "message.user", seq: 2, id: "u1", text: "save a note" });
    push({ type: "permission.request", seq: 3, request_id: "p1", call_id: "c1", kind: "tool", risk: "edit", tool: "save_note", summary: "Save a note", args: { note: "x" }, diff: null });
    expect(screen.getByText("save a note", { selector: ".ah-user" })).toBeTruthy();
    expect(screen.getByLabelText("Stop")).toBeTruthy();

    await act(async () => {
      fireEvent.click(screen.getByRole("button", { name: "Allow" }));
    });
    expect(c.answerPermission).toHaveBeenCalledWith("s1", "p1", "approve");

    push({ type: "message.end", seq: 4, id: "a1", text: "**Done**" });
    expect(screen.getByText("Done").tagName).toBe("STRONG");
  });
});
