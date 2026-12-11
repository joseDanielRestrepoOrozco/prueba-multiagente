from collections.abc import Sequence
from datetime import timedelta

from audit_agent.domain.time import utcnow
from audit_agent.domain.usage import (
    ChatUsageReader,
    UsageProjection,
    UsageReport,
    UsageRepository,
)

DEFAULT_VOLUMES: tuple[int, ...] = (100, 500, 1000, 5000)


class UsageService:
    """Cost aggregation and volume projection for the audit service.

    The projections are estimates: they apply the average cost per run observed
    in the window to other run volumes. They are labelled as estimates wherever
    they are surfaced; they are not a billing guarantee.
    """

    def __init__(
        self,
        runs: UsageRepository,
        *,
        chats: ChatUsageReader | None = None,
    ) -> None:
        self.runs = runs
        self.chats = chats

    def report(
        self,
        *,
        days: int = 30,
        runs_per_month: int = 1000,
        volumes: Sequence[int] = DEFAULT_VOLUMES,
    ) -> UsageReport:
        if days < 1:
            raise ValueError("days must be at least 1")
        if runs_per_month < 1:
            raise ValueError("runs_per_month must be at least 1")
        if any(volume < 1 for volume in volumes):
            raise ValueError("every volume must be at least 1")

        since = utcnow() - timedelta(days=days)
        audit = self.runs.totals_since(since)

        chat_prompt, chat_completion, chat_cost = (0, 0, 0.0)
        if self.chats is not None:
            chat_prompt, chat_completion, chat_cost = self.chats.cost_since(since)

        cost_per_run = audit.cost_usd / audit.runs if audit.runs else 0.0
        projections = tuple(
            UsageProjection(
                runs_per_month=volume,
                projected_audit_cost_usd=round(volume * cost_per_run, 6),
            )
            for volume in volumes
        )

        return UsageReport(
            window_days=days,
            audit=audit,
            chat_prompt_tokens=int(chat_prompt),
            chat_completion_tokens=int(chat_completion),
            chat_cost_usd=round(float(chat_cost), 6),
            cost_per_run_usd=round(cost_per_run, 6),
            projections=projections,
            projected_chat_cost_usd=round(float(chat_cost) / days * 30, 6),
        )
