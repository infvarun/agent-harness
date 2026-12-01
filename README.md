# agent-harness

An embeddable, Copilot-style agent chat for your own apps. It has a sessions list, streaming chat, Agent / Ask / Plan modes, a model picker, an effort picker, and an **Ask before edits** permission toggle. The agent works through tools you define in Python.

- **Engine:** the [Microsoft Copilot SDK](https://github.com/microsoft/copilot-sdk), the same agent runtime as Copilot CLI. It runs your models through BYOK (bring your own key), so no Copilot subscription is needed. The default setup uses local **Ollama** models.
- **Server:** `agent_harness`, a Python package that gives you a FastAPI router (HTTP + Server-Sent Events).
- **UI:** `@agent-harness/react` provides `<AgentPanel/>` for React apps and an `<agent-panel>` web component for any page.

```
 Your app (Vite)                              Your backend (Python)
┌──────────────────────────┐   HTTP + SSE   ┌──────────────────────────────┐
│ <AgentPanel/> or         │ ─────────────▶ │ agent_harness router         │
│ <agent-panel> element    │ ◀───────────── │  permissions · sessions      │
│  @agent-harness/client   │                │  Copilot SDK runtime         │
└──────────────────────────┘                └──────────────┬───────────────┘
                                                           │ OpenAI-compatible API
                                                    Ollama (muse-glimmer, …)
```

## Quick start (demo)

Requires Python 3.11+, Node 22+, and [Ollama](https://ollama.com).

```bash
# 1. A local model with tool support. Raise Ollama's context length (see "Context length" below).
ollama pull muse-glimmer
OLLAMA_CONTEXT_LENGTH=32768 ollama serve

# 2. Backend
python -m venv .venv && source .venv/bin/activate
pip install -e "server[dev]"
python -m copilot download-runtime --in-process   # one-time runtime download (~100 MB)
HARNESS_DEFAULT_MODEL=muse-glimmer:latest uvicorn examples.demo.server.app:app --port 8000

# 3. Frontend (second terminal)
npm install
npm run demo        # http://localhost:5173
```

Ask "What notes do I have?" and the agent calls a read tool without asking. Ask "Add a note to water the plants" and you get an **Allow / Allow for this chat / Deny** card before the note is saved.

## Add it to your app

### Backend (FastAPI)

```python
from fastapi import Depends, FastAPI
from pydantic import BaseModel
from agent_harness import Harness, HarnessConfig, create_router, harness_lifespan, tool

@tool(description="Look up an order by id", risk="read")
def get_order(order_id: str) -> dict: ...

class Refund(BaseModel):
    order_id: str
    amount: float

@tool(description="Refund an order")  # risk defaults to "edit", so it asks first
async def refund_order(params: Refund) -> str: ...

harness = Harness(
    HarnessConfig.from_env(system_prompt="You are the support assistant for Acme."),
    tools=[get_order, refund_order],
)
app = FastAPI(lifespan=harness_lifespan(harness))
app.include_router(
    create_router(harness, dependencies=[Depends(require_user)]),  # your auth
    prefix="/api/agent",
)
```

If your backend isn't FastAPI (Flask, Django), run the harness as a small separate FastAPI service and proxy `/api/agent` to it.

**Tool risk levels decide what "Ask before edits" means.** Use `read` for tools with no side effects, `edit` for tools that change data (the default), and `execute` for tools that run anything. A tool wrongly marked `read` runs without asking, so leave the default unless you're sure.

### Frontend: React

```bash
npm install @agent-harness/react
```

```tsx
import { AgentPanel } from "@agent-harness/react";
import "@agent-harness/react/styles.css";

<div style={{ height: "100vh", width: 420 }}>
  <AgentPanel endpoint="/api/agent" theme="dark" tip="Ask about your orders." />
</div>
```

Props: `endpoint`, `theme` (`dark` | `light` | `auto`), `title`, `placeholder`, `tip`, `sessionId`, `onSessionChange`, `headers` (e.g. auth), `credentials`, `className`. You can also build your own UI with the `useHarness` and `useSession` hooks, or with `HarnessClient` plus the `applyEvent` reducer from `@agent-harness/client`.

### Frontend: any page (web component)

```html
<script type="module" src="/path/to/agent-panel.js"></script>
<agent-panel endpoint="/api/agent" theme="dark" style="height:100vh;width:420px"></agent-panel>
```

The element bundles React and keeps its styles in a shadow root, so it can't clash with the host page's styles. It fires a `session-change` event.

Theme it by overriding the `--ah-*` CSS variables (see `packages/react/src/styles.css`).

## Modes and permissions

| Mode | What the agent may do |
|---|---|
| **Agent** | Use any tool, subject to the permission setting |
| **Ask** | Read-only tools only. Other calls are denied with a note to the model |
| **Plan** | Read-only tools, then reply with a plan. Changes are denied |

| Permission setting | read | edit / execute |
|---|---|---|
| **Ask before edits** (default) | runs | asks |
| **Ask always** | asks | asks |
| **Auto-approve** | runs | runs |

Permissions are enforced on the server. The UI only shows requests and sends answers. Unanswered requests are denied after `permission_timeout` (15 minutes by default), and cancelling a turn denies anything still pending. "Allow for this chat" grants that one tool for the rest of the session.

## Configuration

`HarnessConfig` (or environment variables via `HarnessConfig.from_env()`):

| Field | Env var | Default |
|---|---|---|
| `model_base_url` | `HARNESS_MODEL_BASE_URL` | `http://localhost:11434/v1` |
| `ollama_api_url` (model listing) | `HARNESS_OLLAMA_URL` | `http://localhost:11434` |
| `api_key` (hosted OpenAI-compatible providers) | `HARNESS_API_KEY` | none |
| `default_model` | `HARNESS_DEFAULT_MODEL` | first model Ollama lists |
| `context_tokens` | `HARNESS_CONTEXT_TOKENS` | `32768` |
| `base_directory` (session storage) | `HARNESS_HOME` | `.agent-harness` |
| `system_prompt`, `system_prompt_mode` (`append` / `replace`) | n/a | none, `append` |
| `efforts`, `default_effort` | n/a | `low…xhigh`, `medium` |

### Context length (read this)

Ollama's default context window is small, and the runtime's system prompt plus tool definitions take about 1.5K tokens before the conversation starts. If the conversation outgrows Ollama's window, **Ollama silently drops the start of the conversation** and the agent starts behaving strangely. Start Ollama with `OLLAMA_CONTEXT_LENGTH` at least as large as `context_tokens`. A larger context uses more memory.

## Honest limitations

- **Local models are the weak link.** Tool calling is only as reliable as the model. Use a model Ollama lists with the `tools` capability (Muse Glimmer, Qwen 3.x, and so on) and expect more mistakes on long multi-step tasks than with hosted frontier models.
- **The effort picker** is passed to the model as `reasoning_effort`. Whether a given Ollama model honours it over the OpenAI-compatible API hasn't been verified yet.
- **The runtime runs inside your Python process** (in-process native library). It has no sandbox or crash isolation. To isolate it, run `copilot-runtime --server` separately and pass a `client` built with `RuntimeConnection.for_tcp(...)`.
- **The harness uses `mode="empty"`.** The runtime's own file, shell and web tools are disabled, so the agent can only call your tools. That is the safe default for a web app.
- **Multi-user:** the router trusts every caller and every caller sees every session. Put your auth in `dependencies=[...]`, and scope sessions per user (for example, one `Harness` with its own `base_directory` per tenant) before exposing this to more than one person.
- **The Copilot SDK is moving fast.** Multi-provider BYOK is marked experimental, so pin the SDK version you test with.

## Develop

```bash
npm install
npm test               # TypeScript unit + component tests (vitest)
npm run typecheck
npm run build          # library builds: packages/*/dist
cd server && pytest    # Python tests, including end-to-end runs of the real Copilot runtime
```

The Python integration tests start the real Copilot runtime against `server/tests/fake_openai.py`, a scripted OpenAI-compatible server that stands in for Ollama. They cover streaming, tool calls, approve and deny, plan mode, and resuming a stored session.

## Layout

```
server/agent_harness/   Python package: engine, permissions, tools, FastAPI router, protocol
packages/client/        Framework-free TS client, protocol types, transcript reducer
packages/react/         <AgentPanel/>, hooks, styles, <agent-panel> web component
examples/demo/          Vite + React page and a FastAPI backend with notes tools
```
