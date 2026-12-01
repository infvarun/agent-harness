import { AgentPanel } from "@agent-harness/react";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import "./demo.css";

function App() {
  return (
    <div className="demo">
      <main className="demo-main">
        <h1>Notes app</h1>
        <p>
          This page stands in for your web app. The panel on the right is the embeddable agent. Try “What notes do I have?”, then “Add a
          note to water the plants” and watch it ask before saving.
        </p>
      </main>
      <aside className="demo-panel">
        <AgentPanel endpoint="/api/agent" theme="dark" title="Chat" tip="Ask about your notes, or ask the agent to add or delete one." />
      </aside>
    </div>
  );
}

createRoot(document.getElementById("root")!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
