"""Security agent built on PydanticAI.

The agent reads a snapshot through three read-only tools, returns a structured
review, and validates every finding against the same snapshot. Findings that
fail validation get one bounded correction round; what still fails is dropped.

`gpt-6-luna` is a reasoning model: the OpenAI integration must use the Responses
API, because Chat Completions rejects function tools while reasoning is on.
"""

import logging
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic_ai import Agent, NativeOutput, UsageLimits
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models import Model
from pydantic_ai.settings import ModelSettings
from pydantic_ai.usage import RunUsage

from audit_agent.agents.security.evidence import EvidenceValidator
from audit_agent.agents.security.mapping import finding_to_draft
from audit_agent.agents.security.prompts import (
    build_correction_prompt,
    build_run_prompt,
    build_system_prompt,
)
from audit_agent.agents.security.schema import SecurityReview
from audit_agent.agents.security.tools import (
    RepositoryContext,
    list_files,
    read_file,
    search_code,
)
from audit_agent.domain.entities import AuditRun
from audit_agent.domain.enums import Severity
from audit_agent.domain.findings import SEVERITY_RANK, AgentReviewResult
from audit_agent.domain.snapshots import Inventory, TextReader
from audit_agent.skills.loader import load_skill

logger = logging.getLogger("audit_agent.agents.security")

TOOL_TIMEOUT_SECONDS = 60.0


@dataclass(frozen=True, slots=True)
class AgentLimits:
    """Hard bounds for one review, so a bad run cannot burn the budget."""

    request_limit: int = 24
    tool_calls_limit: int = 60
    output_tokens_limit: int | None = 8_000
    run_timeout_seconds: float = 240.0
    correction_rounds: int = 1
    max_list_results: int = 300
    max_read_lines: int = 400
    max_read_chars: int = 24_000
    max_search_results: int = 60
    max_search_bytes: int = 5_000_000

    def usage_limits(self) -> UsageLimits:
        return UsageLimits(
            request_limit=self.request_limit,
            tool_calls_limit=self.tool_calls_limit,
            output_tokens_limit=self.output_tokens_limit or None,
        )


class SecurityAgent:
    """First real agent of the audit system: the security dimension."""

    def __init__(
        self,
        *,
        model: Model | str,
        limits: AgentLimits | None = None,
        max_findings: int = 200,
        model_settings: ModelSettings | None = None,
        system_prompt: str | None = None,
    ) -> None:
        self.limits = limits or AgentLimits()
        self.max_findings = max(1, max_findings)
        self._agent: Agent[RepositoryContext, SecurityReview] = Agent(
            model,
            deps_type=RepositoryContext,
            output_type=NativeOutput(SecurityReview),
            system_prompt=system_prompt or build_system_prompt(load_skill("security")),
            model_settings=model_settings,
            retries={"tools": 1, "output": 1},
            tool_timeout=TOOL_TIMEOUT_SECONDS,
        )
        self._agent.tool(list_files)
        self._agent.tool(read_file)
        self._agent.tool(search_code)

    def review(
        self,
        run: AuditRun,
        inventory: Inventory,
        reader: TextReader,
    ) -> AgentReviewResult:
        deps = RepositoryContext(
            inventory=inventory,
            reader=reader,
            max_list_results=self.limits.max_list_results,
            max_read_lines=self.limits.max_read_lines,
            max_read_chars=self.limits.max_read_chars,
            max_search_results=self.limits.max_search_results,
            max_search_bytes=self.limits.max_search_bytes,
        )
        validator = EvidenceValidator(reader, allowed_paths=deps.paths)
        usage = RunUsage()
        corrections = 0

        result = self._run(
            build_run_prompt(run, inventory, self.max_findings),
            deps,
            usage,
        )
        review = result.output
        issues = validator.validate(review)

        while issues and corrections < self.limits.correction_rounds:
            corrections += 1
            logger.info(
                "Correction round %s for %s: %s finding(s) rejected",
                corrections,
                run.id,
                len(issues),
            )
            result = self._run(
                build_correction_prompt(issues, review),
                deps,
                usage,
                history=result.all_messages(),
            )
            review = result.output
            issues = validator.validate(review)

        invalid_indexes = {issue.index for issue in issues}
        candidates = [
            finding
            for index, finding in enumerate(review.findings)
            if index not in invalid_indexes
        ]
        findings = sorted(
            candidates,
            key=lambda finding: SEVERITY_RANK[Severity(finding.severity)],
        )
        reported = len(review.findings)
        findings = findings[: self.max_findings]
        drafts = [finding_to_draft(finding) for finding in findings]

        return AgentReviewResult(
            drafts=drafts,
            summary=review.summary.strip(),
            reported=reported,
            rejected=max(0, reported - len(drafts)),
            corrections=corrections,
            prompt_tokens=usage.input_tokens,
            completion_tokens=usage.output_tokens,
            cost_usd=float(usage.cost) if usage.cost is not None else 0.0,
        )

    def _run(
        self,
        prompt: str,
        deps: RepositoryContext,
        usage: RunUsage,
        history: Sequence[ModelMessage] | None = None,
    ):
        result = self._agent.run_sync(
            prompt,
            deps=deps,
            message_history=history,
            usage_limits=self.limits.usage_limits(),
            timeout=self.limits.run_timeout_seconds,
        )
        usage.incr(result.usage)
        return result
