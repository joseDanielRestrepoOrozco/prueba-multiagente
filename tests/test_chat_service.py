import pytest
from sqlmodel import Session

from audit_agent.domain.chat import ChatReply
from audit_agent.infrastructure.redaction import SecretRedactorAdapter
from audit_agent.infrastructure.repositories.chat import SqlChatRepository
from audit_agent.services.chat_service import ChatService


class FakeAgent:
    def __init__(self, reply: ChatReply | None = None, error: Exception | None = None) -> None:
        self.reply = reply or ChatReply(text="the answer")
        self.error = error
        self.prompts: list[str] = []

    def answer(self, prompt: str, deps) -> ChatReply:
        self.prompts.append(prompt)
        if self.error is not None:
            raise self.error
        return self.reply


class StubReader:
    """The chat service only forwards the reader to the agent deps."""


def _service(
    session: Session, agent: FakeAgent, allowed=("42",)
) -> tuple[ChatService, SqlChatRepository]:
    chats = SqlChatRepository(session)
    service = ChatService(
        chats=chats,
        reader=StubReader(),
        agent=agent,
        redactor=SecretRedactorAdapter(),
        allowed_chat_ids=allowed,
    )
    return service, chats


def test_unauthorized_chat_gets_no_reply_and_nothing_is_stored(session: Session) -> None:
    agent = FakeAgent()
    service, chats = _service(session, agent)

    reply = service.handle_text(update_id=1, chat_id="999", text="hello")

    assert reply is None
    assert agent.prompts == []
    assert chats.history("999", 10) == []


def test_duplicate_update_is_processed_once(session: Session) -> None:
    agent = FakeAgent()
    service, chats = _service(session, agent)

    first = service.handle_text(update_id=7, chat_id="42", text="show findings")
    second = service.handle_text(update_id=7, chat_id="42", text="show findings")

    assert first == "the answer"
    assert second is None
    assert len(agent.prompts) == 1
    assert len(chats.history("42", 10)) == 2


def test_happy_path_stores_usage_and_returns_reply(session: Session) -> None:
    agent = FakeAgent(
        ChatReply(
            text="Run abc is completed.",
            prompt_tokens=120,
            completion_tokens=30,
            cost_usd=0.002,
        )
    )
    service, chats = _service(session, agent)

    reply = service.handle_text(update_id=2, chat_id="42", text="status?")

    assert reply == "Run abc is completed."
    messages = chats.history("42", 10)
    assert [message.role for message in messages] == ["user", "assistant"]
    assert messages[0].content == "status?"
    assert messages[1].prompt_tokens == 120
    assert messages[1].completion_tokens == 30
    assert messages[1].cost_usd == pytest.approx(0.002)
    assert "status?" in agent.prompts[0]


def test_agent_failure_returns_fallback_and_still_stores_the_user_message(session: Session) -> None:
    agent = FakeAgent(error=RuntimeError("provider down"))
    service, chats = _service(session, agent)

    reply = service.handle_text(update_id=3, chat_id="42", text="show findings")

    assert reply is not None
    assert "unavailable" in reply.lower()
    messages = chats.history("42", 10)
    assert [message.role for message in messages] == ["user", "assistant"]


def test_reply_is_redacted_and_capped(session: Session) -> None:
    secret = "AKIAIOSFODNN7EXAMPLE"
    agent = FakeAgent(ChatReply(text=f"key {secret} " + "x" * 5000))
    service, _ = _service(session, agent)

    reply = service.handle_text(update_id=4, chat_id="42", text="leak?")

    assert reply is not None
    assert secret not in reply
    assert len(reply) == 3900


def test_empty_text_is_ignored(session: Session) -> None:
    agent = FakeAgent()
    service, chats = _service(session, agent)

    assert service.handle_text(update_id=5, chat_id="42", text="   ") is None
    assert chats.history("42", 10) == []
