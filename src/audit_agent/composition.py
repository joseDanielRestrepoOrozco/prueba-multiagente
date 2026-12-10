from sqlmodel import Session

from audit_agent.infrastructure.config import settings
from audit_agent.infrastructure.github import GitHubSnapshotFetcher
from audit_agent.infrastructure.inventory import (
    FileInventoryBuilder,
    FileTextReaderFactory,
)
from audit_agent.infrastructure.redaction import SecretRedactorAdapter
from audit_agent.infrastructure.repositories.events import SqlEventRepository
from audit_agent.infrastructure.repositories.findings import SqlFindingRepository
from audit_agent.infrastructure.repositories.runs import SqlRunRepository
from audit_agent.infrastructure.scanners.secrets import SecretScannerAdapter
from audit_agent.services.audit_service import AuditService
from audit_agent.services.finding_service import FindingService
from audit_agent.services.ports import SnapshotFetcher
from audit_agent.services.run_service import RunService


def build_run_service(session: Session) -> RunService:
    return RunService(
        runs=SqlRunRepository(session),
        events=SqlEventRepository(session),
        default_max_attempts=settings.default_max_attempts,
    )


def build_finding_service(session: Session) -> FindingService:
    return FindingService(
        findings=SqlFindingRepository(session),
        redactor=SecretRedactorAdapter(),
    )


def build_audit_service(
    session: Session,
    *,
    fetcher: SnapshotFetcher | None = None,
    run_service: RunService | None = None,
    finding_service: FindingService | None = None,
) -> AuditService:
    run_service = run_service or build_run_service(session)
    finding_service = finding_service or build_finding_service(session)
    return AuditService(
        runs=run_service,
        findings=finding_service,
        fetcher=fetcher
        or GitHubSnapshotFetcher(
            token=settings.github_token or None,
            api_url=settings.github_api_url,
        ),
        inventory_builder=FileInventoryBuilder(
            max_files=settings.inventory_max_files,
            max_file_bytes=settings.inventory_max_file_bytes,
        ),
        reader_factory=FileTextReaderFactory(
            max_file_bytes=settings.inventory_max_file_bytes,
        ),
        scanner=SecretScannerAdapter(),
        max_findings=settings.max_findings_per_scan,
    )


def build_worker_services(session: Session) -> tuple[RunService, AuditService]:
    run_service = build_run_service(session)
    finding_service = build_finding_service(session)
    audit_service = build_audit_service(
        session,
        run_service=run_service,
        finding_service=finding_service,
    )
    return run_service, audit_service


def build_demo_services(
    session: Session,
    fetcher: SnapshotFetcher,
) -> tuple[RunService, AuditService, FindingService]:
    run_service = build_run_service(session)
    finding_service = build_finding_service(session)
    audit_service = build_audit_service(
        session,
        fetcher=fetcher,
        run_service=run_service,
        finding_service=finding_service,
    )
    return run_service, audit_service, finding_service
