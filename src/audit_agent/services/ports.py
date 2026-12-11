from collections.abc import Collection, Sequence
from datetime import datetime
from pathlib import Path
from typing import Protocol

from audit_agent.domain.entities import AuditRun, Finding, RunEvent
from audit_agent.domain.enums import Dimension, Severity
from audit_agent.domain.findings import AgentReviewResult, FindingDraft
from audit_agent.domain.snapshots import Inventory, Snapshot, TextReader


class RunRepository(Protocol):
    def create(self, run: AuditRun) -> AuditRun: ...

    def get(self, run_id: str) -> AuditRun | None: ...

    def get_by_repo_and_sha(
        self,
        repo_full_name: str,
        commit_sha: str,
    ) -> AuditRun | None: ...

    def list_recent(self, limit: int) -> list[AuditRun]: ...

    def list_stale(self, cutoff: datetime) -> list[AuditRun]: ...

    def claim_next(self, worker_id: str) -> AuditRun | None: ...

    def save(self, run: AuditRun) -> AuditRun: ...


class EventRepository(Protocol):
    def add(self, event: RunEvent) -> RunEvent: ...

    def list_by_run(self, run_id: str, limit: int) -> list[RunEvent]: ...


class FindingRepository(Protocol):
    def list_by_run(
        self,
        run_id: str,
        severity: Severity | None = None,
        dimension: Dimension | None = None,
    ) -> list[Finding]: ...

    def get(self, finding_id: str) -> Finding | None: ...

    def fingerprints_for_run(self, run_id: str) -> set[str]: ...

    def save_many(self, findings: list[Finding]) -> int: ...


class SnapshotFetcher(Protocol):
    def fetch(self, repo_full_name: str, commit_sha: str) -> Snapshot: ...


class InventoryBuilder(Protocol):
    def build(
        self,
        root: Path,
        *,
        allowed_paths: Collection[str] | None = None,
    ) -> Inventory: ...


class TextReaderFactory(Protocol):
    def for_root(self, root: Path) -> TextReader: ...


class SecretScanner(Protocol):
    def scan(
        self,
        inventory: Inventory,
        reader: TextReader,
        *,
        limit: int,
    ) -> list[FindingDraft]: ...


class SecretRedactor(Protocol):
    def redact(self, text: str) -> str: ...


class RunScopeRepository(Protocol):
    def replace(self, run_id: str, paths: Sequence[str]) -> None: ...

    def get(self, run_id: str) -> tuple[str, ...]: ...


class Notifier(Protocol):
    def send(self, text: str) -> None: ...


class SecurityReviewer(Protocol):
    def review(
        self,
        run: AuditRun,
        inventory: Inventory,
        reader: TextReader,
    ) -> AgentReviewResult: ...


QualityReviewer = SecurityReviewer
TestingReviewer = SecurityReviewer
