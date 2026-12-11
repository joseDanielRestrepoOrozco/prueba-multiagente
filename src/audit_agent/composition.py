from pydantic_ai.models.openai import OpenAIResponsesModel, OpenAIResponsesModelSettings
from pydantic_ai.providers.openai import OpenAIProvider
from sqlmodel import Session

from audit_agent.agents.chat.agent import ChatAgent
from audit_agent.agents.quality.agent import QualityAgent
from audit_agent.agents.review import AgentLimits
from audit_agent.agents.security.agent import SecurityAgent
from audit_agent.agents.testing.agent import TestingAgent
from audit_agent.infrastructure.audit_reader import SqlAuditReader
from audit_agent.infrastructure.config import settings
from audit_agent.infrastructure.github import GitHubSnapshotFetcher
from audit_agent.infrastructure.inventory import (
    FileInventoryBuilder,
    FileTextReaderFactory,
)
from audit_agent.infrastructure.redaction import SecretRedactorAdapter
from audit_agent.infrastructure.repositories.chat import SqlChatRepository
from audit_agent.infrastructure.repositories.events import SqlEventRepository
from audit_agent.infrastructure.repositories.findings import SqlFindingRepository
from audit_agent.infrastructure.repositories.runs import SqlRunRepository
from audit_agent.infrastructure.repositories.scopes import SqlRunScopeRepository
from audit_agent.infrastructure.repositories.usage import SqlUsageRepository
from audit_agent.infrastructure.scanners.secrets import SecretScannerAdapter
from audit_agent.infrastructure.telegram import TelegramNotifier
from audit_agent.infrastructure.telegram_updates import TelegramBotClient
from audit_agent.services.audit_service import AuditService
from audit_agent.services.chat_service import ChatService
from audit_agent.services.finding_service import FindingService
from audit_agent.services.ports import (
    Notifier,
    QualityReviewer,
    SecurityReviewer,
    SnapshotFetcher,
    TestingReviewer,
)
from audit_agent.services.run_service import RunService
from audit_agent.services.usage_service import UsageService


def build_run_service(session: Session) -> RunService:
    return RunService(
        runs=SqlRunRepository(session),
        events=SqlEventRepository(session),
        default_max_attempts=settings.default_max_attempts,
        scopes=SqlRunScopeRepository(session),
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
    security_agent: SecurityReviewer | None = None,
    quality_agent: QualityReviewer | None = None,
    testing_agent: TestingReviewer | None = None,
    notifier: Notifier | None = None,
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
        security_agent=security_agent,
        quality_agent=quality_agent,
        testing_agent=testing_agent,
        notifier=notifier,
    )


def _build_model() -> OpenAIResponsesModel:
    return OpenAIResponsesModel(
        settings.llm_model,
        provider=OpenAIProvider(
            api_key=settings.llm_api_key,
            base_url=settings.llm_base_url or None,
        ),
    )


def _build_limits() -> AgentLimits:
    return AgentLimits(
        request_limit=settings.llm_request_limit,
        tool_calls_limit=settings.llm_tool_calls_limit,
        output_tokens_limit=settings.llm_output_tokens_limit or None,
        run_timeout_seconds=settings.llm_request_timeout_seconds,
    )


def _build_model_settings() -> OpenAIResponsesModelSettings:
    return OpenAIResponsesModelSettings(
        openai_store=False,
        openai_reasoning_effort=settings.llm_reasoning_effort,
    )


def build_security_agent() -> SecurityAgent | None:
    """Build the security agent only when an API key is configured."""

    if not settings.llm_api_key:
        return None
    return SecurityAgent(
        model=_build_model(),
        limits=_build_limits(),
        max_findings=settings.max_findings_per_scan,
        model_settings=_build_model_settings(),
    )


def build_quality_agent() -> QualityAgent | None:
    """Build the quality agent only when an API key is configured."""

    if not settings.llm_api_key:
        return None
    return QualityAgent(
        model=_build_model(),
        limits=_build_limits(),
        max_findings=settings.max_findings_per_scan,
        model_settings=_build_model_settings(),
    )


def build_testing_agent() -> TestingAgent | None:
    """Build the testing agent only when an API key is configured."""

    if not settings.llm_api_key:
        return None
    return TestingAgent(
        model=_build_model(),
        limits=_build_limits(),
        max_findings=settings.max_findings_per_scan,
        model_settings=_build_model_settings(),
    )


def build_notifier() -> TelegramNotifier | None:
    """Build the Telegram notifier only when token and chat are configured."""

    if not settings.telegram_bot_token or not settings.telegram_chat_id:
        return None
    return TelegramNotifier(
        bot_token=settings.telegram_bot_token,
        chat_id=settings.telegram_chat_id,
        api_url=settings.telegram_api_url,
    )


def _allowed_chat_ids() -> tuple[str, ...]:
    """Chat ids allowed to talk to the bot; the notifier chat is the fallback."""

    configured = [
        item.strip() for item in settings.telegram_allowed_chat_ids.split(",") if item.strip()
    ]
    if configured:
        return tuple(configured)
    if settings.telegram_chat_id:
        return (settings.telegram_chat_id,)
    return ()


def build_chat_client() -> TelegramBotClient | None:
    """Build the Telegram bot client only when a token and an allowed chat exist."""

    if not settings.telegram_bot_token or not _allowed_chat_ids():
        return None
    return TelegramBotClient(
        bot_token=settings.telegram_bot_token,
        api_url=settings.telegram_api_url,
    )


def build_chat_agent() -> ChatAgent | None:
    """Build the chat agent only when an API key is configured."""

    if not settings.llm_api_key:
        return None
    return ChatAgent(
        model=_build_model(),
        model_settings=_build_model_settings(),
    )


def build_chat_service(session: Session) -> ChatService | None:
    """Build the conversational service; None keeps the bot disabled."""

    agent = build_chat_agent()
    allowed = _allowed_chat_ids()
    if agent is None or not settings.telegram_bot_token or not allowed:
        return None
    return ChatService(
        chats=SqlChatRepository(session),
        reader=SqlAuditReader(session),
        agent=agent,
        redactor=SecretRedactorAdapter(),
        allowed_chat_ids=allowed,
        history_limit=settings.chat_history_messages,
    )


def build_usage_service(session: Session) -> UsageService:
    return UsageService(
        SqlUsageRepository(session),
        chats=SqlChatRepository(session),
    )


def build_worker_services(session: Session) -> tuple[RunService, AuditService]:
    run_service = build_run_service(session)
    finding_service = build_finding_service(session)
    audit_service = build_audit_service(
        session,
        run_service=run_service,
        finding_service=finding_service,
        security_agent=build_security_agent(),
        quality_agent=build_quality_agent(),
        testing_agent=build_testing_agent(),
        notifier=build_notifier(),
    )
    return run_service, audit_service


def build_demo_services(
    session: Session,
    fetcher: SnapshotFetcher,
    *,
    security_agent: SecurityReviewer | None = None,
    quality_agent: QualityReviewer | None = None,
    testing_agent: TestingReviewer | None = None,
    notifier: Notifier | None = None,
) -> tuple[RunService, AuditService, FindingService]:
    run_service = build_run_service(session)
    finding_service = build_finding_service(session)
    audit_service = build_audit_service(
        session,
        fetcher=fetcher,
        run_service=run_service,
        finding_service=finding_service,
        security_agent=security_agent,
        quality_agent=quality_agent,
        testing_agent=testing_agent,
        notifier=notifier,
    )
    return run_service, audit_service, finding_service
