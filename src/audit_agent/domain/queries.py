"""Read-only query port the chat agent uses over stored audit data."""

from typing import Protocol

from audit_agent.domain.entities import AuditRun, Finding, RunEvent
from audit_agent.domain.enums import Dimension, Severity


class AuditReader(Protocol):
    def recent_runs(self, limit: int) -> list[AuditRun]: ...

    def get_run(self, run_id: str) -> AuditRun | None: ...

    def latest_run_for_repo(self, repo_full_name: str) -> AuditRun | None: ...

    def run_findings(
        self,
        run_id: str,
        *,
        severity: Severity | None = None,
        dimension: Dimension | None = None,
        limit: int = 50,
    ) -> list[Finding]: ...

    def get_finding(self, finding_id: str) -> Finding | None: ...

    def run_events(self, run_id: str, limit: int = 50) -> list[RunEvent]: ...
