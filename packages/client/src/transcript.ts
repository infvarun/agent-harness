import type { HarnessEvent, PermissionDecision, Risk, SessionInfo } from "./protocol";

export type TranscriptItem =
  | { kind: "user"; id: string; text: string }
  | { kind: "assistant"; id: string; text: string; streaming: boolean }
  | { kind: "reasoning"; id: string; text: string }
  | {
      kind: "tool";
      id: string;
      name: string;
      args: unknown;
      status: "running" | "done" | "failed";
      result: string | null;
      error: string | null;
    }
  | {
      kind: "permission";
      id: string;
      callId: string | null;
      tool: string;
      risk: Risk;
      summary: string;
      args: unknown;
      diff: string | null;
      decision: PermissionDecision | null;
    }
  | { kind: "error"; id: string; text: string };

export interface TranscriptState {
  session: SessionInfo | null;
  items: TranscriptItem[];
  usage: { current: number; limit: number } | null;
  lastSeq: number;
}

export const emptyTranscript: TranscriptState = { session: null, items: [], usage: null, lastSeq: 0 };

function upsert(items: TranscriptItem[], kind: TranscriptItem["kind"], id: string, f: (old: TranscriptItem | undefined) => TranscriptItem): TranscriptItem[] {
  const i = items.findIndex((it) => it.kind === kind && it.id === id);
  if (i === -1) return [...items, f(undefined)];
  const next = items.slice();
  next[i] = f(items[i]);
  return next;
}

/** Pure reducer: apply one server event to the transcript. Replayed events are ignored. */
export function applyEvent(state: TranscriptState, evt: HarnessEvent): TranscriptState {
  if (evt.seq <= state.lastSeq) return state;
  const s: TranscriptState = { ...state, lastSeq: evt.seq };
  switch (evt.type) {
    case "session.state":
      return { ...s, session: evt.session };
    case "message.user":
      return { ...s, items: upsert(s.items, "user", evt.id, () => ({ kind: "user", id: evt.id, text: evt.text })) };
    case "message.start":
      return { ...s, items: upsert(s.items, "assistant", evt.id, (o) => (o ?? { kind: "assistant", id: evt.id, text: "", streaming: true })) };
    case "message.delta":
      return {
        ...s,
        items: upsert(s.items, "assistant", evt.id, (o) => ({
          kind: "assistant",
          id: evt.id,
          text: (o && o.kind === "assistant" ? o.text : "") + evt.text,
          streaming: true,
        })),
      };
    case "message.end":
      return { ...s, items: upsert(s.items, "assistant", evt.id, () => ({ kind: "assistant", id: evt.id, text: evt.text, streaming: false })) };
    case "reasoning.delta":
      return {
        ...s,
        items: upsert(s.items, "reasoning", evt.id, (o) => ({
          kind: "reasoning",
          id: evt.id,
          text: (o && o.kind === "reasoning" ? o.text : "") + evt.text,
        })),
      };
    case "tool.start":
      return {
        ...s,
        items: upsert(s.items, "tool", evt.call_id, () => ({
          kind: "tool",
          id: evt.call_id,
          name: evt.name,
          args: evt.args,
          status: "running",
          result: null,
          error: null,
        })),
      };
    case "tool.end":
      return {
        ...s,
        items: upsert(s.items, "tool", evt.call_id, (o) => ({
          kind: "tool",
          id: evt.call_id,
          name: o && o.kind === "tool" ? o.name : "tool",
          args: o && o.kind === "tool" ? o.args : null,
          status: evt.ok ? "done" : "failed",
          result: evt.result,
          error: evt.error,
        })),
      };
    case "permission.request":
      return {
        ...s,
        items: upsert(s.items, "permission", evt.request_id, () => ({
          kind: "permission",
          id: evt.request_id,
          callId: evt.call_id,
          tool: evt.tool,
          risk: evt.risk,
          summary: evt.summary,
          args: evt.args,
          diff: evt.diff,
          decision: null,
        })),
      };
    case "permission.resolved":
      return {
        ...s,
        items: s.items.map((it) => (it.kind === "permission" && it.id === evt.request_id ? { ...it, decision: evt.decision } : it)),
      };
    case "usage":
      return { ...s, usage: { current: evt.current_tokens, limit: evt.token_limit } };
    case "turn.idle":
      return { ...s, items: s.items.map((it) => (it.kind === "assistant" && it.streaming ? { ...it, streaming: false } : it)) };
    case "error":
      return { ...s, items: [...s.items, { kind: "error", id: `err-${evt.seq}`, text: evt.message }] };
  }
}

/** Permission requests still waiting for an answer. */
export function pendingPermissions(state: TranscriptState) {
  return state.items.filter((it): it is Extract<TranscriptItem, { kind: "permission" }> => it.kind === "permission" && it.decision === null);
}
