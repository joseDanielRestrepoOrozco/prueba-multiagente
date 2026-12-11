"""Conversation entities and repository port for the Telegram chat agent."""

from dataclasses import dataclass, field
from datetime import datetime
from typing import Protocol

from audit_agent.domain.time import utcnow


@dataclass(slots=True)
class ChatMessage:
    chat_id: str
    role: str
    content: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    id: int | None = None
    created_at: datetime = field(default_factory=utcnow)


@dataclass(frozen=True, slots=True)
class ChatReply:
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0


class ChatRepository(Protocol):
    def is_processed(self, update_id: int) -> bool: ...

    def mark_processed(self, update_id: int, chat_id: str) -> bool: ...

    def append(self, message: ChatMessage) -> ChatMessage: ...

    def history(self, chat_id: str, limit: int = 12) -> list[ChatMessage]: ...

    def cost_since(self, since: datetime) -> tuple[int, int, float]: ...
