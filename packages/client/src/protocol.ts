// Mirror of server/agent_harness/protocol.py. Keep the two in sync.

export type ChatMode = "agent" | "ask" | "plan";
export type PermissionMode = "ask_always" | "ask_before_edits" | "auto";
export type Risk = "read" | "edit" | "execute";
export type PermissionDecision = "approve" | "approve_session" | "deny";

export interface ModelInfo {
  id: string;
  label: string;
}

export interface SessionInfo {
  id: string;
  title: string;
  model: string | null;
  effort: string | null;
  mode: ChatMode;
  permission_mode: PermissionMode;
  busy: boolean;
  updated_at: string | null;
}

export interface HarnessInfo {
  models: ModelInfo[];
  default_model: string | null;
  efforts: string[];
  default_effort: string | null;
  modes: ChatMode[];
  permission_modes: PermissionMode[];
  context_tokens: number;
}

export interface CreateSession {
  model?: string;
  effort?: string;
  mode?: ChatMode;
  permission_mode?: PermissionMode;
}

export type UpdateSession = Partial<Pick<SessionInfo, "model" | "effort" | "mode" | "permission_mode" | "title">>;

type E<T extends string, D> = { type: T; seq: number } & D;

export type HarnessEvent =
  | E<"session.state", { session: SessionInfo }>
  | E<"message.user", { id: string; text: string }>
  | E<"message.start", { id: string }>
  | E<"message.delta", { id: string; text: string }>
  | E<"message.end", { id: string; text: string }>
  | E<"reasoning.delta", { id: string; text: string }>
  | E<"tool.start", { call_id: string; name: string; args: unknown }>
  | E<"tool.end", { call_id: string; ok: boolean; result: string | null; error: string | null }>
  | E<
      "permission.request",
      {
        request_id: string;
        call_id: string | null;
        kind: string;
        risk: Risk;
        tool: string;
        summary: string;
        args: unknown;
        diff: string | null;
      }
    >
  | E<"permission.resolved", { request_id: string; decision: PermissionDecision }>
  | E<"usage", { current_tokens: number; token_limit: number }>
  | E<"turn.idle", { aborted: boolean }>
  | E<"error", { message: string }>;
