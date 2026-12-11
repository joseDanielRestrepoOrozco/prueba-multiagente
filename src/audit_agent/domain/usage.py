"""Cost aggregation and projection types for audit runs and chat turns."""

from dataclasses import dataclass
from datetime import datetime
from typing import Protocol


@dataclass(frozen=True, slots=True)
class UsageTotals:
    runs: int = 0
    completed: int = 0
    failed: int = 0
    partial: int = 0
    findings: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0


@dataclass(frozen=True, slots=True)
class UsageProjection:
    runs_per_month: int
    projected_audit_cost_usd: float


@dataclass(frozen=True, slots=True)
class UsageReport:
    window_days: int
    audit: UsageTotals
    chat_prompt_tokens: int
    chat_completion_tokens: int
    chat_cost_usd: float
    cost_per_run_usd: float
    projections: tuple[UsageProjection, ...]
    projected_chat_cost_usd: float


class UsageRepository(Protocol):
    def totals_since(self, since: datetime) -> UsageTotals: ...


class ChatUsageReader(Protocol):
    def cost_since(self, since: datetime) -> tuple[int, int, float]: ...
