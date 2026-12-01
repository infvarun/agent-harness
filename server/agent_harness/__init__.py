"""Embeddable Copilot-style agent server built on the Microsoft Copilot SDK."""
from .api import create_router, harness_lifespan
from .config import HarnessConfig
from .engine import Harness, HarnessError
from .permissions import ChatMode, PermissionMode
from .tools import AppTool, Risk, tool

__all__ = [
    "AppTool",
    "ChatMode",
    "Harness",
    "HarnessConfig",
    "HarnessError",
    "PermissionMode",
    "Risk",
    "create_router",
    "harness_lifespan",
    "tool",
]
