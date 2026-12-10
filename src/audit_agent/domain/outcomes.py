from dataclasses import dataclass

from audit_agent.domain.enums import RunStatus


@dataclass(slots=True)
class RunOutcome:
    status: RunStatus
    summary: str
    findings_count: int = 0
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
