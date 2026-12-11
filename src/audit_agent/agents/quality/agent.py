"""Quality agent built on the shared review harness."""

from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings

from audit_agent.agents.prompts import build_system_prompt
from audit_agent.agents.quality.mapping import finding_to_draft
from audit_agent.agents.quality.prompts import build_run_prompt
from audit_agent.agents.quality.schema import QualityReview
from audit_agent.agents.review import AgentLimits, RepositoryReviewAgent
from audit_agent.domain.entities import AuditRun
from audit_agent.domain.findings import AgentReviewResult
from audit_agent.domain.snapshots import Inventory, TextReader
from audit_agent.skills.loader import load_skill

__all__ = ["QualityAgent"]


class QualityAgent:
    """Second dimension of the audit system: code quality."""

    def __init__(
        self,
        *,
        model: Model | str,
        limits: AgentLimits | None = None,
        max_findings: int = 200,
        model_settings: ModelSettings | None = None,
        system_prompt: str | None = None,
    ) -> None:
        self._runner: RepositoryReviewAgent[QualityReview] = RepositoryReviewAgent(
            model=model,
            output_type=QualityReview,
            system_prompt=system_prompt or build_system_prompt(load_skill("quality")),
            run_prompt=build_run_prompt,
            to_draft=finding_to_draft,
            limits=limits,
            max_findings=max_findings,
            model_settings=model_settings,
        )

    def review(
        self,
        run: AuditRun,
        inventory: Inventory,
        reader: TextReader,
    ) -> AgentReviewResult:
        return self._runner.review(run, inventory, reader)
