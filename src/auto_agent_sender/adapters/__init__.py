from __future__ import annotations

from ..models import AgentType
from .antigravity import AntigravityAdapter
from .base import BaseAgentAdapter
from .codex import CodexAdapter

_ADAPTERS: dict[AgentType, BaseAgentAdapter] = {
    AgentType.ANTIGRAVITY: AntigravityAdapter(),
    AgentType.CODEX: CodexAdapter(),
}


def get_adapter(agent_type: AgentType) -> BaseAgentAdapter:
    return _ADAPTERS[agent_type]


def list_adapters() -> list[BaseAgentAdapter]:
    return list(_ADAPTERS.values())
