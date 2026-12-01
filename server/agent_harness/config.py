from __future__ import annotations

import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

SystemPromptMode = Literal["append", "replace"]


@dataclass
class HarnessConfig:
    """Settings for one Harness instance.

    Defaults target a local Ollama install. Every field can also come from an
    environment variable (see ``from_env``).
    """

    # OpenAI-compatible base URL of the model server. Ollama serves one at /v1.
    model_base_url: str = "http://localhost:11434/v1"
    # Native Ollama API, used only to list installed models. None disables listing.
    ollama_api_url: str | None = "http://localhost:11434"
    # API key for hosted OpenAI-compatible providers. Ollama needs none.
    api_key: str | None = None
    # Model selected for new sessions, e.g. "muse-glimmer:latest". None = first listed.
    default_model: str | None = None
    # Prompt budget the runtime assumes for each model. Must not exceed the
    # context length your Ollama server is started with (OLLAMA_CONTEXT_LENGTH),
    # or Ollama silently truncates the conversation.
    context_tokens: int = 32_768
    # Extra models to offer even when they are not returned by Ollama.
    extra_models: list[str] = field(default_factory=list)
    # Where the Copilot runtime keeps session state. One directory per tenant.
    base_directory: Path = field(default_factory=lambda: Path(".agent-harness"))
    # Instructions for your app's agent.
    system_prompt: str | None = None
    # "append" keeps the runtime's safety guidance and adds yours;
    # "replace" uses only yours (removes the runtime's guardrails).
    system_prompt_mode: SystemPromptMode = "append"
    # Allowed reasoning-effort values shown in the picker.
    efforts: tuple[str, ...] = ("low", "medium", "high", "xhigh")
    default_effort: str | None = "medium"
    # Seconds to wait for a person to answer a permission request before denying it.
    permission_timeout: float = 15 * 60

    @classmethod
    def from_env(cls, **overrides) -> "HarnessConfig":
        env = os.environ
        cfg = cls(
            model_base_url=env.get("HARNESS_MODEL_BASE_URL", cls.model_base_url),
            ollama_api_url=env.get("HARNESS_OLLAMA_URL", "http://localhost:11434") or None,
            api_key=env.get("HARNESS_API_KEY") or None,
            default_model=env.get("HARNESS_DEFAULT_MODEL") or None,
            context_tokens=int(env.get("HARNESS_CONTEXT_TOKENS", cls.context_tokens)),
            base_directory=Path(env.get("HARNESS_HOME", ".agent-harness")),
        )
        for key, value in overrides.items():
            setattr(cfg, key, value)
        return cfg
