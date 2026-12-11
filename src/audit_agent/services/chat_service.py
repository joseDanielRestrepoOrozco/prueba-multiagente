"""Use cases for the conversational Telegram channel."""

import logging
from collections.abc import Collection

from audit_agent.agents.chat.tools import ChatContext
from audit_agent.domain.chat import ChatMessage, ChatReply, ChatRepository
from audit_agent.domain.queries import AuditReader
from audit_agent.services.ports import SecretRedactor

logger = logging.getLogger("audit_agent.services.chat")

FALLBACK_REPLY = "The assistant is temporarily unavailable. Please try again later."
MAX_REPLY_CHARS = 3900
MAX_PROMPT_CHARS = 6000
MAX_USER_CHARS = 2000


class ChatService:
    """Turn one inbound Telegram message into a stored, answered turn."""

    def __init__(
        self,
        *,
        chats: ChatRepository,
        reader: AuditReader,
        agent,
        redactor: SecretRedactor,
        allowed_chat_ids: Collection[str],
        history_limit: int = 12,
    ) -> None:
        self.chats = chats
        self.reader = reader
        self.agent = agent
        self.redactor = redactor
        self.allowed_chat_ids = frozenset(str(chat_id) for chat_id in allowed_chat_ids)
        self.history_limit = max(1, history_limit)

    def handle_text(self, *, update_id: int, chat_id: str, text: str) -> str | None:
        chat_id = str(chat_id)
        if chat_id not in self.allowed_chat_ids:
            logger.warning("Ignoring message from unauthorized chat %s", chat_id)
            return None

        clean = text.strip()
        if not clean:
            return None

        if not self.chats.mark_processed(update_id, chat_id):
            logger.info("Ignoring already processed update %s", update_id)
            return None

        self.chats.append(
            ChatMessage(chat_id=chat_id, role="user", content=clean[:MAX_USER_CHARS])
        )
        prompt = self._build_prompt(chat_id)

        try:
            reply = self.agent.answer(prompt, ChatContext(reader=self.reader))
        except Exception:  # noqa: BLE001 - a chat turn must never kill the bot
            logger.exception("Chat agent failed for chat %s", chat_id)
            reply = ChatReply(text=FALLBACK_REPLY)

        content = self.redactor.redact(reply.text)[:MAX_REPLY_CHARS]
        self.chats.append(
            ChatMessage(
                chat_id=chat_id,
                role="assistant",
                content=content,
                prompt_tokens=reply.prompt_tokens,
                completion_tokens=reply.completion_tokens,
                cost_usd=reply.cost_usd,
            )
        )
        return content

    def _build_prompt(self, chat_id: str) -> str:
        messages = self.chats.history(chat_id, self.history_limit)
        lines = [
            f"{message.role}: {message.content}"
            for message in messages
            if message.role in ("user", "assistant")
        ]
        rendered = "\n".join(lines)
        if len(rendered) > MAX_PROMPT_CHARS:
            rendered = rendered[-MAX_PROMPT_CHARS:]
        return (
            f"Conversation so far (oldest first):\n{rendered}\n\n"
            "Reply to the latest user message."
        )
