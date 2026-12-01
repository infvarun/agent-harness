// <agent-panel endpoint="/api/agent" theme="dark" title="Assistant"></agent-panel>
// Standalone web component for pages that don't use React. Styles live in a
// shadow root so the host page's CSS can't break the panel (and vice versa).
import { createRoot, type Root } from "react-dom/client";
import { AgentPanel } from "./AgentPanel";
import css from "./styles.css?inline";

class AgentPanelElement extends HTMLElement {
  static observedAttributes = ["endpoint", "theme", "title", "placeholder", "tip", "session-id", "credentials"];
  private root: Root | null = null;
  private mount: HTMLDivElement | null = null;

  connectedCallback() {
    if (!this.root) {
      const shadow = this.attachShadow({ mode: "open" });
      const style = document.createElement("style");
      style.textContent = `:host{display:block;height:100%}${css}`;
      this.mount = document.createElement("div");
      this.mount.style.height = "100%";
      shadow.append(style, this.mount);
      this.root = createRoot(this.mount);
    }
    this.render();
  }

  attributeChangedCallback() {
    if (this.root) this.render();
  }

  disconnectedCallback() {
    this.root?.unmount();
    this.root = null;
    this.shadowRoot?.replaceChildren();
  }

  private render() {
    const a = (n: string) => this.getAttribute(n) ?? undefined;
    this.root!.render(
      <AgentPanel
        endpoint={a("endpoint")}
        theme={(a("theme") as "dark" | "light" | "auto" | undefined) ?? "auto"}
        title={a("title")}
        placeholder={a("placeholder")}
        tip={a("tip")}
        sessionId={a("session-id")}
        credentials={a("credentials") as RequestCredentials | undefined}
        onSessionChange={(id) => this.dispatchEvent(new CustomEvent("session-change", { detail: { id } }))}
      />,
    );
  }
}

if (!customElements.get("agent-panel")) customElements.define("agent-panel", AgentPanelElement);

export { AgentPanelElement };
