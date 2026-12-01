import { describe, expect, it } from "vitest";
import { applyEvent, emptyTranscript, pendingPermissions } from "./transcript";
import type { HarnessEvent } from "./protocol";

const run = (events: Omit<HarnessEvent, "seq">[]) =>
  events.reduce((s, e, i) => applyEvent(s, { ...e, seq: i + 1 } as HarnessEvent), emptyTranscript);

describe("applyEvent", () => {
  it("builds a streamed assistant message", () => {
    const s = run([
      { type: "message.user", id: "u1", text: "hi" },
      { type: "message.start", id: "a1" },
      { type: "message.delta", id: "a1", text: "Hel" },
      { type: "message.delta", id: "a1", text: "lo" },
    ]);
    expect(s.items).toEqual([
      { kind: "user", id: "u1", text: "hi" },
      { kind: "assistant", id: "a1", text: "Hello", streaming: true },
    ]);
    const done = applyEvent(s, { type: "message.end", id: "a1", text: "Hello!", seq: 5 });
    expect(done.items[1]).toEqual({ kind: "assistant", id: "a1", text: "Hello!", streaming: false });
  });

  it("accepts message.end without a start (replayed history)", () => {
    const s = run([{ type: "message.end", id: "a1", text: "stored" }]);
    expect(s.items).toEqual([{ kind: "assistant", id: "a1", text: "stored", streaming: false }]);
  });

  it("tracks tools and permissions", () => {
    const s = run([
      { type: "tool.start", call_id: "c1", name: "save_note", args: { note: "x" } },
      {
        type: "permission.request",
        request_id: "p1",
        call_id: "c1",
        kind: "tool",
        risk: "edit",
        tool: "save_note",
        summary: "Save a note",
        args: { note: "x" },
        diff: null,
      },
    ]);
    expect(pendingPermissions(s)).toHaveLength(1);
    const after = applyEvent(applyEvent(s, { type: "permission.resolved", request_id: "p1", decision: "approve", seq: 3 }), {
      type: "tool.end",
      call_id: "c1",
      ok: true,
      result: "saved",
      error: null,
      seq: 4,
    });
    expect(pendingPermissions(after)).toHaveLength(0);
    expect(after.items[0]).toMatchObject({ kind: "tool", status: "done", result: "saved", name: "save_note" });
  });

  it("ignores events it has already applied", () => {
    const s = run([{ type: "message.user", id: "u1", text: "hi" }]);
    expect(applyEvent(s, { type: "message.user", id: "u2", text: "dup", seq: 1 })).toBe(s);
  });

  it("closes streaming messages when the turn ends", () => {
    const s = run([{ type: "message.start", id: "a1" }, { type: "turn.idle", aborted: true }]);
    expect(s.items[0]).toMatchObject({ streaming: false });
  });
});
