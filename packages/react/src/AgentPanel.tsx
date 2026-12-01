import {
  HarnessClient,
  type ChatMode,
  type HarnessClientOptions,
  type PermissionDecision,
  type PermissionMode,
  type SessionInfo,
  type TranscriptItem,
} from "@agent-harness/client";
import DOMPurify from "dompurify";
import { marked } from "marked";
import { useEffect, useMemo, useRef, useState, type KeyboardEvent } from "react";
import { useHarness, useSession } from "./hooks";
import { ListIcon, PlusIcon, RefreshIcon, SearchIcon, SendIcon, ShieldIcon, StopIcon, ToolIcon, TrashIcon } from "./icons";

export interface AgentPanelProps {
  /** Base URL of the server router, e.g. "/api/agent". Ignored when `client` is given. */
  endpoint?: string;
  client?: HarnessClient;
  headers?: HarnessClientOptions["headers"];
  credentials?: RequestCredentials;
  title?: string;
  placeholder?: string;
  /** Short hint shown above the input on an empty chat. */
  tip?: string;
  theme?: "dark" | "light" | "auto";
  className?: string;
  /** Open this session on load. */
  sessionId?: string;
  onSessionChange?: (id: string | null) => void;
}

const MODE_LABELS: Record<ChatMode, string> = { agent: "Agent", ask: "Ask", plan: "Plan" };
const PERMISSION_LABELS: Record<PermissionMode, string> = {
  ask_before_edits: "Ask before edits",
  ask_always: "Ask always",
  auto: "Auto-approve",
};
const PERMISSION_ORDER: PermissionMode[] = ["ask_before_edits", "ask_always", "auto"];

interface Draft {
  model: string | null;
  effort: string | null;
  mode: ChatMode;
  permission_mode: PermissionMode;
}

function kTokens(n: number) {
  return n >= 1000 ? `${Math.round(n / 1000)}K` : String(n);
}

function relativeTime(iso: string | null) {
  if (!iso) return "";
  const diff = (Date.now() - new Date(iso).getTime()) / 1000;
  if (diff < 60) return "just now";
  if (diff < 3600) return `${Math.floor(diff / 60)} min ago`;
  if (diff < 86400) return `${Math.floor(diff / 3600)} h ago`;
  const days = Math.floor(diff / 86400);
  return days === 1 ? "yesterday" : `${days} days ago`;
}

function Markdown({ text }: { text: string }) {
  const html = useMemo(() => DOMPurify.sanitize(marked.parse(text, { async: false, gfm: true, breaks: true }) as string), [text]);
  return <div className="ah-md" dangerouslySetInnerHTML={{ __html: html }} />;
}

function formatArgs(args: unknown) {
  if (args === null || args === undefined) return "";
  return typeof args === "string" ? args : JSON.stringify(args, null, 2);
}

function Item({ item, onAnswer }: { item: TranscriptItem; onAnswer: (id: string, d: PermissionDecision) => void }) {
  switch (item.kind) {
    case "user":
      return <div className="ah-msg ah-user">{item.text}</div>;
    case "assistant":
      return (
        <div className="ah-msg ah-assistant">
          {item.text ? <Markdown text={item.text} /> : <span className="ah-thinking">Thinking…</span>}
          {item.streaming && item.text && <span className="ah-caret" aria-hidden="true" />}
        </div>
      );
    case "reasoning":
      return (
        <details className="ah-reasoning">
          <summary>Reasoning</summary>
          <pre>{item.text}</pre>
        </details>
      );
    case "tool":
      return (
        <details className={`ah-tool ah-tool-${item.status}`}>
          <summary>
            <ToolIcon />
            <span className="ah-tool-name">{item.name}</span>
            <span className="ah-tool-status">{item.status === "running" ? "Running…" : item.status === "done" ? "Done" : "Failed"}</span>
          </summary>
          {formatArgs(item.args) && <pre>{formatArgs(item.args)}</pre>}
          {(item.error || item.result) && <pre className="ah-tool-result">{item.error ?? item.result}</pre>}
        </details>
      );
    case "permission":
      return (
        <div className={`ah-permission ${item.decision ? "ah-answered" : ""}`} role="group" aria-label={`Permission for ${item.tool}`}>
          <div className="ah-permission-head">
            <ShieldIcon />
            <strong>{item.risk === "execute" ? "Run" : item.risk === "edit" ? "Allow change" : "Allow"}: {item.tool}</strong>
          </div>
          <div className="ah-permission-summary">{item.summary}</div>
          {item.diff ? <pre className="ah-diff">{item.diff}</pre> : formatArgs(item.args) && <pre>{formatArgs(item.args)}</pre>}
          {item.decision ? (
            <div className="ah-permission-decision">{item.decision === "deny" ? "Denied" : item.decision === "approve_session" ? "Allowed for this chat" : "Allowed once"}</div>
          ) : (
            <div className="ah-permission-actions">
              <button className="ah-btn ah-primary" onClick={() => onAnswer(item.id, "approve")}>
                Allow
              </button>
              <button className="ah-btn" onClick={() => onAnswer(item.id, "approve_session")}>
                Allow for this chat
              </button>
              <button className="ah-btn ah-danger" onClick={() => onAnswer(item.id, "deny")}>
                Deny
              </button>
            </div>
          )}
        </div>
      );
    case "error":
      return (
        <div className="ah-error" role="alert">
          {item.text}
        </div>
      );
  }
}

export function AgentPanel(props: AgentPanelProps) {
  const { endpoint = "/api/agent", headers, credentials } = props;
  const client = useMemo(() => props.client ?? new HarnessClient({ endpoint, headers, credentials }), [props.client, endpoint, headers, credentials]);
  const { info, sessions, setSessions, error: loadError, refresh } = useHarness(client);
  const [activeId, setActiveId] = useState<string | null>(props.sessionId ?? null);
  const [view, setView] = useState<"chat" | "sessions">(props.sessionId ? "chat" : "sessions");
  const { state } = useSession(client, activeId);
  const [input, setInput] = useState("");
  const [filter, setFilter] = useState("");
  const [actionError, setActionError] = useState<string | null>(null);
  const [draft, setDraft] = useState<Draft>({ model: null, effort: null, mode: "agent", permission_mode: "ask_before_edits" });
  const [sending, setSending] = useState(false);
  const scroller = useRef<HTMLDivElement>(null);

  // Defaults arrive with the server info.
  useEffect(() => {
    if (info) setDraft((d) => ({ ...d, model: d.model ?? info.default_model, effort: d.effort ?? info.default_effort }));
  }, [info]);

  // Keep the session list in sync with live session state (titles, busy flags).
  useEffect(() => {
    const s = state.session;
    if (!s) return;
    setSessions((list) => (list.some((x) => x.id === s.id) ? list.map((x) => (x.id === s.id ? s : x)) : [s, ...list]));
  }, [state.session, setSessions]);

  useEffect(() => {
    props.onSessionChange?.(activeId);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [activeId]);

  useEffect(() => {
    const el = scroller.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [state.items]);

  const session: SessionInfo | null = state.session;
  const settings: Draft = session ? { model: session.model, effort: session.effort, mode: session.mode, permission_mode: session.permission_mode } : draft;
  const busy = session?.busy ?? false;

  async function act(fn: () => Promise<unknown>) {
    try {
      setActionError(null);
      await fn();
    } catch (e) {
      setActionError(e instanceof Error ? e.message : String(e));
    }
  }

  function update(patch: Partial<Draft>) {
    if (session) void act(() => client.updateSession(session.id, patch));
    else setDraft((d) => ({ ...d, ...patch }));
  }

  async function send() {
    const text = input.trim();
    if (!text || sending || busy) return;
    setSending(true);
    setView("chat");
    await act(async () => {
      let id = activeId;
      if (!id) {
        const created = await client.createSession({
          model: draft.model ?? undefined,
          effort: draft.effort ?? undefined,
          mode: draft.mode,
          permission_mode: draft.permission_mode,
        });
        id = created.id;
        setActiveId(id);
        setSessions((list) => [created, ...list]);
      }
      await client.send(id, text);
      setInput("");
    });
    setSending(false);
  }

  function newChat() {
    setActiveId(null);
    setView("chat");
    setInput("");
    setActionError(null);
  }

  function openSession(id: string) {
    setActiveId(id);
    setView("chat");
    setActionError(null);
  }

  async function removeSession(id: string) {
    await act(async () => {
      await client.deleteSession(id);
      setSessions((list) => list.filter((s) => s.id !== id));
      if (id === activeId) setActiveId(null);
    });
  }

  function onKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    if (e.key === "Enter" && !e.shiftKey && !e.nativeEvent.isComposing) {
      e.preventDefault();
      void send();
    }
  }

  const nextPermission = PERMISSION_ORDER[(PERMISSION_ORDER.indexOf(settings.permission_mode) + 1) % PERMISSION_ORDER.length]!;
  const shownSessions = sessions.filter((s) => s.title.toLowerCase().includes(filter.toLowerCase()));
  const models = info?.models ?? [];
  const usage = state.usage;
  const error = actionError ?? loadError;

  return (
    <div className={`ah-root ${props.className ?? ""}`} data-theme={props.theme ?? "auto"}>
      <header className="ah-header">
        <div className="ah-title">{props.title ?? "Chat"}</div>
        <div className="ah-header-actions">
          <button className="ah-icon-btn" title="New chat" aria-label="New chat" onClick={newChat}>
            <PlusIcon />
          </button>
          <button
            className={`ah-icon-btn ${view === "sessions" ? "ah-on" : ""}`}
            title="Sessions"
            aria-label="Sessions"
            aria-pressed={view === "sessions"}
            onClick={() => setView(view === "sessions" ? "chat" : "sessions")}
          >
            <ListIcon />
          </button>
        </div>
      </header>

      {view === "sessions" ? (
        <section className="ah-sessions" aria-label="Sessions">
          <div className="ah-sessions-bar">
            <span className="ah-label">Sessions</span>
            <button className="ah-icon-btn" title="Refresh" aria-label="Refresh sessions" onClick={() => void refresh(true)}>
              <RefreshIcon />
            </button>
          </div>
          <label className="ah-search">
            <SearchIcon />
            <input placeholder="Search chats" value={filter} onChange={(e) => setFilter(e.target.value)} aria-label="Search chats" />
          </label>
          <ul className="ah-session-list">
            {shownSessions.length === 0 && <li className="ah-empty">{sessions.length ? "No matching chats" : "No chats yet. Start one below."}</li>}
            {shownSessions.map((s) => (
              <li key={s.id} className={s.id === activeId ? "ah-active" : ""}>
                <button className="ah-session" onClick={() => openSession(s.id)}>
                  <span className={`ah-dot ${s.busy ? "ah-busy" : ""}`} aria-hidden="true" />
                  <span className="ah-session-text">
                    <span className="ah-session-title">{s.title}</span>
                    <span className="ah-session-meta">
                      {s.model ? `${s.model.replace(/:latest$/, "")} · ` : ""}
                      {relativeTime(s.updated_at)}
                    </span>
                  </span>
                </button>
                <button className="ah-icon-btn ah-delete" title="Delete chat" aria-label={`Delete ${s.title}`} onClick={() => void removeSession(s.id)}>
                  <TrashIcon />
                </button>
              </li>
            ))}
          </ul>
        </section>
      ) : (
        <section className="ah-chat" aria-label="Chat" ref={scroller} aria-live="polite">
          {state.items.length === 0 && (
            <div className="ah-welcome">
              <p>{session ? "Send a message to continue." : "Ask anything, or tell the agent what to do."}</p>
            </div>
          )}
          {state.items.map((item) => (
            <Item key={`${item.kind}-${item.id}`} item={item} onAnswer={(id, d) => session && void act(() => client.answerPermission(session.id, id, d))} />
          ))}
        </section>
      )}

      {error && (
        <div className="ah-banner" role="alert">
          {error}
        </div>
      )}

      <div className="ah-composer">
        {props.tip && state.items.length === 0 && (
          <div className="ah-tip">
            <strong>Tip:</strong> {props.tip}
          </div>
        )}
        <textarea
          className="ah-input"
          rows={2}
          placeholder={props.placeholder ?? "Chat with the agent"}
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={onKeyDown}
          onFocus={() => view === "sessions" && setView("chat")}
          aria-label="Message"
        />
        <div className="ah-controls">
          <select className="ah-select" aria-label="Mode" value={settings.mode} onChange={(e) => update({ mode: e.target.value as ChatMode })}>
            {(info?.modes ?? ["agent", "ask", "plan"]).map((m) => (
              <option key={m} value={m}>
                {MODE_LABELS[m]}
              </option>
            ))}
          </select>
          <select className="ah-select ah-model" aria-label="Model" value={settings.model ?? ""} onChange={(e) => update({ model: e.target.value })} disabled={!models.length}>
            {!models.length && <option value="">No models found</option>}
            {models.map((m) => (
              <option key={m.id} value={m.id}>
                {m.label}
              </option>
            ))}
          </select>
          {!!info?.efforts.length && (
            <select className="ah-select" aria-label="Reasoning effort" value={settings.effort ?? ""} onChange={(e) => update({ effort: e.target.value })}>
              {info.efforts.map((ef) => (
                <option key={ef} value={ef}>
                  {ef[0]!.toUpperCase() + ef.slice(1)}
                </option>
              ))}
            </select>
          )}
          <span className="ah-context" title="Context used / available">
            {usage ? `${kTokens(usage.current)} / ${kTokens(usage.limit)}` : info ? kTokens(info.context_tokens) : ""}
          </span>
          <span className="ah-spacer" />
          {busy ? (
            <button className="ah-icon-btn ah-send" title="Stop" aria-label="Stop" onClick={() => session && void act(() => client.cancel(session.id))}>
              <StopIcon />
            </button>
          ) : (
            <button className="ah-icon-btn ah-send" title="Send" aria-label="Send" onClick={() => void send()} disabled={!input.trim() || sending}>
              <SendIcon />
            </button>
          )}
        </div>
      </div>
      <footer className="ah-footer">
        <button
          className="ah-chip"
          title={`Click to switch to "${PERMISSION_LABELS[nextPermission]}"`}
          onClick={() => update({ permission_mode: nextPermission })}
        >
          <ShieldIcon />
          {PERMISSION_LABELS[settings.permission_mode]}
        </button>
      </footer>
    </div>
  );
}
