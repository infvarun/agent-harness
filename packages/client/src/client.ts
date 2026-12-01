import type {
  CreateSession,
  HarnessEvent,
  HarnessInfo,
  PermissionDecision,
  SessionInfo,
  UpdateSession,
} from "./protocol";

export interface HarnessClientOptions {
  /** Base URL of the mounted router, e.g. "/api/agent". */
  endpoint: string;
  /** Extra headers (e.g. Authorization) for every JSON request. */
  headers?: () => Record<string, string> | Promise<Record<string, string>>;
  /** Sent with fetch and EventSource; "include" for cookie auth across origins. */
  credentials?: RequestCredentials;
}

export class HarnessHttpError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

export class HarnessClient {
  private base: string;

  constructor(private opts: HarnessClientOptions) {
    this.base = opts.endpoint.replace(/\/$/, "");
  }

  private async req<T>(method: string, path: string, body?: unknown): Promise<T> {
    const headers: Record<string, string> = { ...(await this.opts.headers?.()) };
    if (body !== undefined) headers["Content-Type"] = "application/json";
    const res = await fetch(this.base + path, {
      method,
      headers,
      credentials: this.opts.credentials,
      body: body === undefined ? undefined : JSON.stringify(body),
    });
    if (!res.ok) {
      let message = res.statusText;
      try {
        const data = await res.json();
        message = typeof data.detail === "string" ? data.detail : JSON.stringify(data.detail ?? data);
      } catch {
        /* keep statusText */
      }
      throw new HarnessHttpError(res.status, message);
    }
    return res.status === 204 ? (undefined as T) : ((await res.json()) as T);
  }

  info(refresh = false) {
    return this.req<HarnessInfo>("GET", `/info${refresh ? "?refresh=true" : ""}`);
  }
  listSessions() {
    return this.req<SessionInfo[]>("GET", "/sessions");
  }
  createSession(body: CreateSession = {}) {
    return this.req<SessionInfo>("POST", "/sessions", body);
  }
  updateSession(id: string, body: UpdateSession) {
    return this.req<SessionInfo>("PATCH", `/sessions/${id}`, body);
  }
  deleteSession(id: string) {
    return this.req<void>("DELETE", `/sessions/${id}`);
  }
  send(id: string, text: string) {
    return this.req<{ accepted: boolean }>("POST", `/sessions/${id}/messages`, { text });
  }
  cancel(id: string) {
    return this.req<{ accepted: boolean }>("POST", `/sessions/${id}/cancel`);
  }
  answerPermission(id: string, requestId: string, decision: PermissionDecision, feedback?: string) {
    return this.req<{ ok: boolean }>("POST", `/sessions/${id}/permissions/${requestId}`, { decision, feedback });
  }

  /**
   * Subscribe to a session's events. Missed events are replayed after reconnects.
   * Uses EventSource, so auth must travel in cookies (headers can't be set).
   */
  subscribe(id: string, onEvent: (evt: HarnessEvent) => void, opts: { after?: number; onError?: (e: Event) => void } = {}): () => void {
    const url = `${this.base}/sessions/${id}/events${opts.after ? `?after=${opts.after}` : ""}`;
    const es = new EventSource(url, { withCredentials: this.opts.credentials === "include" });
    es.addEventListener("harness", (msg) => onEvent(JSON.parse((msg as MessageEvent).data) as HarnessEvent));
    if (opts.onError) es.onerror = opts.onError;
    return () => es.close();
  }
}
