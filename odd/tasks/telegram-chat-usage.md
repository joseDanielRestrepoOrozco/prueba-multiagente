# Telegram conversational bot + usage reporting

Objective: close the two remaining core requirements of the exercise — a two-way Telegram channel to query findings and get remediation guidance, and cost aggregation with projection at different usage volumes. Branch: `agent-audit`. Delivery: work-unit commits on `agent-audit`, then push to trigger the GitHub Action. Test runner: `uv run pytest`.

## Specs

S1. Bot intake: a long-polling loop reads updates from `getUpdates` with an offset, extracts text messages, and dispatches them to the chat service. Empty or non-text updates are ignored. The loop survives HTTP and provider failures: it logs, backs off, and keeps running until SIGINT/SIGTERM.

S2. Authorization: only chats listed in `AUDIT_TELEGRAM_ALLOWED_CHAT_IDS` (comma separated) may talk to the bot. When that list is empty, only `AUDIT_TELEGRAM_CHAT_ID` is allowed. An unauthorized chat gets no reply and no persisted message.

S3. Audit query tools: the ChatAgent has read-only tools over stored data — recent runs, one run, run findings (filter by severity/dimension), one finding, run events, latest run for a repository. It answers with the run status, findings, and concrete remediation guidance; it never claims a run exists when the tool returned none.

S4. Conversation context: the last `AUDIT_CHAT_HISTORY_MESSAGES` messages of the same chat are included as context. Messages are stored per chat, in order.

S5. Usage accounting: every assistant turn stores `prompt_tokens`, `completion_tokens` and `cost_usd`; the user message stores zeros. Chat cost is exposed to the usage report.

S6. Reliability: an agent failure returns a short fallback message instead of crashing the bot; the inbound user message is still stored. A duplicate Telegram `update_id` is processed once (idempotent). Text is redacted and capped below the Telegram 4096-character limit before sending.

S7. Usage report: `UsageService.report(days, runs_per_month, volumes)` returns, for the window, run counts by status, findings total, prompt/completion tokens, audit cost, chat tokens/cost, average cost per run, and one projection per volume (`runs_per_month` × average cost per run). Chat projection is the window chat cost scaled to 30 days. The math is pure and computed from repository aggregates.

S8. `GET /api/v1/usage?days=30&runs_per_month=1000` exposes the report (Asia/UTC timestamps, no secrets). Invalid parameters return 422.

S9. Config, docs and deployment updated: new settings in `config.py` and `.env.example`, a `bot` service in `docker-compose.yml`, README sections for the conversational bot and the usage report, and the README "not implemented" list corrected.

## Tasks

| ID | Spec | Route | Status | Evidence |
| --- | --- | --- | --- | --- |
| T1 | S5 | inline | done | `chat_messages`/`processed_updates`, `SqlChatRepository`, per-turn tokens/cost; 6 tests |
| T2 | S3, S6 | inline | done | six read-only tools, `ChatAgent`, `ChatService`; 10 tests |
| T3 | S1, S2, S6 | inline | done | `TelegramBotClient`, `run_bot` loop, allow-list; 7 tests |
| T4 | S7 | inline | done | `SqlUsageRepository`, `UsageService`; 6 tests |
| T5 | S8 | inline | done | `GET /api/v1/usage`; 3 tests |
| T6 | S9 | inline | done | config, composition builders, bot service, README |
| T7 | all | inline | done | 161 tests + ruff clean; live chat turn verified |

## Interfaces

```python
# domain/chat.py (writer A)
@dataclass(slots=True)
class ChatMessage:
    chat_id: str
    role: str          # "user" | "assistant"
    content: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0
    id: int | None = None
    created_at: datetime = field(default_factory=utcnow)

@dataclass(frozen=True, slots=True)
class ChatReply:
    text: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cost_usd: float = 0.0

class ChatRepository(Protocol):
    def is_processed(self, update_id: int) -> bool: ...
    def mark_processed(self, update_id: int, chat_id: str) -> bool: ...
    def append(self, message: ChatMessage) -> ChatMessage: ...
    def history(self, chat_id: str, limit: int = 12) -> list[ChatMessage]: ...
    def cost_since(self, since: datetime) -> tuple[int, int, float]: ...

# domain/queries.py (writer A)
class AuditReader(Protocol):
    def recent_runs(self, limit: int) -> list[AuditRun]: ...
    def get_run(self, run_id: str) -> AuditRun | None: ...
    def latest_run_for_repo(self, repo_full_name: str) -> AuditRun | None: ...
    def run_findings(self, run_id, *, severity=None, dimension=None, limit=50) -> list[Finding]: ...
    def get_finding(self, finding_id: str) -> Finding | None: ...
    def run_events(self, run_id: str, limit: int = 50) -> list[RunEvent]: ...

# agents/chat/agent.py (writer A)
class ChatAgent:
    def __init__(self, *, model, limits: AgentLimits | None = None,
                 model_settings: ModelSettings | None = None,
                 system_prompt: str | None = None) -> None: ...
    def answer(self, prompt: str, deps: ChatContext) -> ChatReply: ...

# services/chat_service.py (writer A)
class ChatService:
    def __init__(self, *, chats: ChatRepository, reader: AuditReader, agent: ChatAgent,
                 redactor: SecretRedactor, allowed_chat_ids: Collection[str],
                 history_limit: int = 12) -> None: ...
    def handle_text(self, *, update_id: int, chat_id: str, text: str) -> str | None: ...

# domain/usage.py (writer B)
@dataclass(frozen=True, slots=True)
class UsageTotals:
    runs: int; completed: int; failed: int; partial: int; findings: int
    prompt_tokens: int; completion_tokens: int; cost_usd: float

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

# services/usage_service.py (writer B)
class UsageService:
    def __init__(self, runs: UsageRepository, *, chats: ChatUsageReader | None = None) -> None: ...
    def report(self, *, days: int = 30, runs_per_month: int = 1000,
               volumes: Sequence[int] = (100, 500, 1000, 5000)) -> UsageReport: ...
```

## Log

L1 (2026-12-10, user request verbatim):
"de momento concentremonos en lo principal que pide el documento por cubrir me imagino que sera conectar un agente con mi bot de telegram para poder consultarle sobre los resultados de auditoria y registrar tambien el consumo correcto?"

L2 (2026-12-10, user authorization verbatim):
"procede con las ultimas implementaciones lanza subagentes para cubrir unicamente lo primordial y realiza un push en la rama para disparar el action y probar"

L3 (2026-12-10, decisions): the bot uses long polling over plain `httpx` (no new dependency); chat history is stored as plain user/assistant text (no serialized tool history) to keep the schema simple; per-turn cost uses the same `RunUsage` accounting as the review agents; usage projection is derived from stored run costs and the measured chat cost, and is labelled as an estimate.

L4 (2026-12-10, routing): the runtime denied the `subagent` tool (`permission.rejected`), so the two planned parallel writers were not launched and the parent implemented both units inline with the same file ownership. No interface changed.

L5 (2026-12-10, T4/T5 RED→GREEN): `tests/test_usage_service.py` failed with `ModuleNotFoundError: audit_agent.domain.usage` before the implementation and passed after it (6 tests). `GET /api/v1/usage` was added with `days`/`runs_per_month` bounded by `Query`; 3 API tests cover aggregation, defaults and 422s.

L6 (2026-12-10, T1-T3 RED→GREEN): `tests/test_chat_service.py` failed with `ModuleNotFoundError: audit_agent.domain.chat` before the implementation and passed after it. Added the two chat tables (append-only in `models.py`), the audit reader, six read-only tools, the agent, the service (authorization, idempotent `update_id`, fallback, redaction, 3900-char cap), the Telegram update adapter and the polling loop.

L7 (2026-12-10, live verification): a real turn through `build_chat_service` against `data/audit.db` answered in 5.5s with the latest run, its severity breakdown, `path:line` citations and concrete remediation. The turn stored 5623 prompt / 326 completion tokens and $0.000653; `/api/v1/usage` reports them under `chat`.

L8 (2026-12-10, T7): `uv run pytest` 161 collected, 158 passed + 3 live skipped; `uv run ruff check src tests` clean. The suite now isolates `settings.webhook_secret` in `conftest.py`, because a local `.env` with a real secret made the API tests return 401.
