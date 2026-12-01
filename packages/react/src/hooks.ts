import {
  applyEvent,
  emptyTranscript,
  type HarnessClient,
  type HarnessInfo,
  type SessionInfo,
  type TranscriptState,
} from "@agent-harness/client";
import { useCallback, useEffect, useReducer, useRef, useState } from "react";

/** Server capabilities (models, efforts) and the session list. */
export function useHarness(client: HarnessClient) {
  const [info, setInfo] = useState<HarnessInfo | null>(null);
  const [sessions, setSessions] = useState<SessionInfo[]>([]);
  const [error, setError] = useState<string | null>(null);

  const refresh = useCallback(
    async (refreshModels = false) => {
      try {
        const [i, s] = await Promise.all([client.info(refreshModels), client.listSessions()]);
        setInfo(i);
        setSessions(s);
        setError(null);
      } catch (e) {
        setError(e instanceof Error ? e.message : String(e));
      }
    },
    [client],
  );

  useEffect(() => {
    void refresh();
  }, [refresh]);

  return { info, sessions, setSessions, error, refresh };
}

type Action = { kind: "event"; evt: Parameters<typeof applyEvent>[1] } | { kind: "reset" };

function reducer(state: TranscriptState, action: Action): TranscriptState {
  return action.kind === "reset" ? emptyTranscript : applyEvent(state, action.evt);
}

/** Live transcript for one session, kept in sync over SSE. */
export function useSession(client: HarnessClient, sessionId: string | null) {
  const [state, dispatch] = useReducer(reducer, emptyTranscript);
  const [connected, setConnected] = useState(false);
  const lastSeq = useRef(0);
  lastSeq.current = state.lastSeq;

  useEffect(() => {
    dispatch({ kind: "reset" });
    setConnected(false);
    if (!sessionId) return;
    const close = client.subscribe(
      sessionId,
      (evt) => {
        setConnected(true);
        dispatch({ kind: "event", evt });
      },
      { onError: () => setConnected(false) },
    );
    return close;
  }, [client, sessionId]);

  return { state, connected };
}
