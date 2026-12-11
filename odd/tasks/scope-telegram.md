# Diff-scoped audits + Telegram completion notification

Objective: audit only the files changed by a push, and notify a Telegram chat when the run finishes. Base branch `feature/scope-telegram` (stacked on `feature/github-action`). Delivery: work-unit commits. Test runner: `uv run pytest`.

## Specs

S1. `POST /api/v1/runs` accepts optional `paths` (repo-relative, max 200). The API normalizes slashes, rejects absolute paths and `..`, dedupes, and persists the scope per run. Idempotent replay keeps the existing scope.

S2. When a run has a scope, the inventory, the deterministic scan and all agents operate only on those paths. Paths missing from the snapshot (deleted/binary) are ignored and counted. No scope means the whole snapshot, exactly as before.

S3. The GitHub Action computes changed files from `github.event.before..github.sha` through the compare API and sends `paths`. It falls back to a full audit on a new branch (zero or empty before), a compare API error, or a comparison at the 300-file API limit. More than 200 usable paths also falls back to a full audit.

S4. When a run finishes (`completed`, `partial` or `failed`), the worker sends one Telegram message: status, repo@sha, summary, findings count and severity breakdown, up to eight findings (severity, title, path:line), tokens/cost, and the partial/failure note.

S5. Notification failures never change the run status; they are recorded as an error event. No notifier configured means no notification and no event, preserving the baseline event list.

S6. The message contains no evidence snippets or secret values. It is plain text, bounded below the Telegram 4096-character limit, and truncates findings cleanly.

S7. Config: `AUDIT_TELEGRAM_BOT_TOKEN`, `AUDIT_TELEGRAM_CHAT_ID`, optional `AUDIT_TELEGRAM_API_URL`. Empty token or chat disables the notifier.

S8. Tests: scope validation/persistence/filtering, workflow path extraction with a mock, message formatting/truncation, notifier HTTP adapter with a mock transport, pipeline notification success/failure, baseline event lists preserved.

S9. Docs updated: README scope + Telegram sections, `.env.example`, workflow docs.

## Tasks

| ID | Spec | Route | Status | Evidence |
| --- | --- | --- | --- | --- |
| T1 | S1, S2 | delegated (writer A) | done | scope model/repo + inventory filter |
| T2 | S4, S5, S6 | delegated (writer B) | done | message builder + Telegram adapter |
| T3 | S1, S2, S5 | inline (parent) | done | API/run service/audit service wiring |
| T4 | S3, S7 | inline (parent) | done | workflow diff + config/composition |
| T5 | S8, S9 | inline | done | integration tests, docs |

## Ownership (disjoint edit surfaces)

Writer A: `src/audit_agent/infrastructure/models.py` (append only), `src/audit_agent/infrastructure/repositories/scopes.py` (new), `src/audit_agent/infrastructure/inventory.py`, `tests/test_scope_repository.py` (new), `tests/test_inventory_scope.py` (new).

Writer B: `src/audit_agent/domain/notifications.py` (new), `src/audit_agent/infrastructure/telegram.py` (new), `tests/test_notifications.py` (new).

Parent: everything else, including `services/ports.py`, `services/run_service.py`, `services/audit_service.py`, `api/schemas.py`, `api/controllers.py`, `infrastructure/config.py`, `composition.py`, `.github/workflows/agent-audit.yml`, `tests/test_github_action_workflow.py`, `tests/test_scope_pipeline.py`, `tests/test_notification_pipeline.py`, README, `.env.example`.

## Interfaces (parent-owned; writers implement against them)

```python
# infrastructure/repositories/scopes.py
class SqlRunScopeRepository:
    def __init__(self, session: Session) -> None: ...
    def replace(self, run_id: str, paths: Sequence[str]) -> None: ...
    def get(self, run_id: str) -> tuple[str, ...]: ...

# infrastructure/models.py (append)
class RunScopeModel(SQLModel, table=True):
    __tablename__ = "run_scopes"
    run_id: str = Field(primary_key=True, foreign_key="audit_runs.id")
    paths_json: str

# infrastructure/inventory.py
FileInventoryBuilder.build(root, *, allowed_paths: Collection[str] | None = None) -> Inventory
build_inventory(root, *, allowed_paths: Collection[str] | None = None, ...) -> Inventory

# domain/notifications.py
MAX_MESSAGE_CHARS = 3900
def build_completion_message(run: AuditRun, findings: Sequence[Finding], outcome: RunOutcome) -> str: ...

# infrastructure/telegram.py
class TelegramNotifier:
    def __init__(self, *, bot_token: str, chat_id: str, api_url: str = "https://api.telegram.org", timeout: float = 10.0, client: httpx.Client | None = None) -> None: ...
    def send(self, text: str) -> None: ...
```

## Log

L1 (2026-12-11, user request verbatim):
"bueno mientras tanto vamos a auditar solo los diff del push y tambien agregar conectividad con telegram cuando termine el proceso de auditar se enviara un mensaje de notificacion a telegram avisando que fue lo que paso. si puedes realiza este proceso con multiples agentes"

L2 (2026-12-11, decisions): scope persisted in a new `run_scopes` table (no column migration on an existing SQLite DB); scoped inventory is the single source of truth for scanner and agent tools; the message is plain text without evidence to preserve confidentiality; notification failures are isolated from the run result. Two writers run in parallel on disjoint files; the parent owns the shared seams, workflow and docs.

L3 (2026-12-11, parallel writers): Writer A added `RunScopeModel`/`SqlRunScopeRepository` and the `allowed_paths` filter with 12 focused tests; writer B added the plain-text completion builder and the Telegram adapter with 11 focused tests. Both reported no interface deviation.

L4 (2026-12-11, parent wiring): API accepts/normalizes/persists `paths`, `RunService` stores and exposes the scope, `AuditService` builds the scoped inventory and records `scope_paths`/`scope_missing`, and the notifier runs after completion with redaction and failure isolation. The controller now serializes validation errors without context objects (the new path validator exposed a non-JSON-serializable `ctx`).

L5 (2026-12-11, workflow): the action computes changed paths via the compare API, filters removed files, and falls back to a full audit on no base, compare errors, the 300-file limit or more than 200 paths; the send step includes `paths`. Action tests cover all fallbacks and the `paths` payload.

L6 (2026-12-11, verification): `uv run pytest` 127 passed + 3 live skipped; `uv run ruff check src tests` clean. Integration tests cover scoped execution (only changed files scanned, missing counted), API scope validation/roundtrip/idempotency, notification content (no evidence, redacted), failure isolation and baseline event lists.

L7 (2026-12-11, independent verification): two blockers found. B1: a run that exhausted retries finished `failed` without notifying; fixed by notifying terminal `failed` runs from `execute` and by passing `AuditService.notify_failed` as the reaper callback. B2: the global 422 hardening stripped `input`/`ctx`/`url` from pre-existing validation errors; fixed by reverting the controller and raising `PydanticCustomError` only in the new path validator, so the baseline envelope is back and path errors stay JSON-serializable. Also added `low` (and `info` when present) to the notification breakdown and fixed the README sentence about agent-less worker runs. Regression probes committed (`test_notification_failed_run.py`, `test_api_validation_detail.py`); suite 131 passed + 3 live skipped; ruff clean. Bounded recheck pending.

L8 (2026-12-11, native review): the risk lens was captured and admitted `approved`; the exact acknowledgement burned the authority (`gentle-ai.review-acknowledged/v1`). Two non-blocking WARNINGs: (1) the Telegram bot token is part of the request URL, so any httpx request/exception logging at INFO/DEBUG would expose it — `_notify` suppresses the application's own exception text but not a third-party logger; (2) the caller-supplied scope is HMAC-authenticated but never checked against the commit's real diff, so a buggy or malicious caller can omit changed files and still finish `completed` (the summary and recon event do say the run was scoped). A duplicate late lens result added a SUGGESTION to delete the compare response from the runner workspace. Follow-ups, not blockers: force the `httpx`/`httpcore` loggers to WARNING, expose the scope in `RunRead`, recompute or verify the diff server-side, and remove `compare.json` after parsing.
