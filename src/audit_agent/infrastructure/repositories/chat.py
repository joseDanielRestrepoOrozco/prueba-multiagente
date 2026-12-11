from datetime import datetime

from sqlalchemy import func
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from audit_agent.domain.chat import ChatMessage
from audit_agent.infrastructure.models import ChatMessageModel, ProcessedUpdateModel


def _to_domain(model: ChatMessageModel) -> ChatMessage:
    return ChatMessage(
        chat_id=model.chat_id,
        role=model.role,
        content=model.content,
        prompt_tokens=model.prompt_tokens,
        completion_tokens=model.completion_tokens,
        cost_usd=model.cost_usd,
        id=model.id,
        created_at=model.created_at,
    )


class SqlChatRepository:
    """Persist chat messages and processed Telegram updates."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def is_processed(self, update_id: int) -> bool:
        return self.session.get(ProcessedUpdateModel, update_id) is not None

    def mark_processed(self, update_id: int, chat_id: str) -> bool:
        self.session.add(ProcessedUpdateModel(update_id=update_id, chat_id=chat_id))
        try:
            self.session.commit()
        except IntegrityError:
            self.session.rollback()
            return False
        return True

    def append(self, message: ChatMessage) -> ChatMessage:
        model = ChatMessageModel(
            chat_id=message.chat_id,
            role=message.role,
            content=message.content,
            prompt_tokens=message.prompt_tokens,
            completion_tokens=message.completion_tokens,
            cost_usd=message.cost_usd,
            created_at=message.created_at,
        )
        self.session.add(model)
        self.session.commit()
        self.session.refresh(model)
        return _to_domain(model)

    def history(self, chat_id: str, limit: int = 12) -> list[ChatMessage]:
        models = self.session.exec(
            select(ChatMessageModel)
            .where(ChatMessageModel.chat_id == chat_id)
            .order_by(ChatMessageModel.id.desc())
            .limit(max(1, limit))
        ).all()
        return [_to_domain(model) for model in reversed(models)]

    def cost_since(self, since: datetime) -> tuple[int, int, float]:
        row = self.session.exec(
            select(
                func.coalesce(func.sum(ChatMessageModel.prompt_tokens), 0),
                func.coalesce(func.sum(ChatMessageModel.completion_tokens), 0),
                func.coalesce(func.sum(ChatMessageModel.cost_usd), 0.0),
            ).where(
                ChatMessageModel.role == "assistant",
                ChatMessageModel.created_at >= since,
            )
        ).one()
        return int(row[0] or 0), int(row[1] or 0), float(row[2] or 0.0)
