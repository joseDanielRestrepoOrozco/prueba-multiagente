# Agent Audit

Multi-agent code audit service designed to run from CI. A GitHub Action will
trigger an audit on every push to `agent-audit`; a backend service downloads the
repository snapshot, runs the analysis pipeline, stores the findings, and
notifies the team through a conversational channel when something critical
appears.

## Current slice

The queue and worker are working, and the security dimension has its first real
implementation:

- FastAPI API that accepts and enqueues audit runs.
- SQLite persistence with a durable queue in `audit_runs`.
- Separate worker process that claims runs and executes a pipeline.
- State machine: `queued` → `running` → `completed` / `failed` / `partial`.
- Retry budget and stale-run reaper (if a worker dies mid-run).
- Per-run event log (`run_events`) and token/cost fields ready for the cost
  model, even though the traceability dashboard comes later.
- Idempotency by `repo_full_name + commit_sha`.
- Optional HMAC signature on the trigger endpoint.
- GitHub snapshot ingestion at the exact commit SHA, with download/uncompressed
  size limits, member limits, and safe tar extraction.
- Repository inventory with vendor/binary/large-file exclusions and a file cap.
- Deterministic secret scanner (AWS, GitHub, Google, Slack, Stripe, private keys,
  generic credentials) with masked evidence.
- Findings persisted in `findings`, deduplicated by fingerprint, and exposed
  through the API.

Not implemented yet: LLM agents, quality/testing dimensions, GitHub Action,
Telegram bot, cost dashboard. Those are the next slices.

## Architecture

```text
GitHub Action
  → POST /api/v1/runs (HMAC)
  → API creates audit_run(status="queued") and returns 202
  → worker claims the run
  → fetches the repository snapshot at the exact SHA
  → builds a bounded inventory
  → runs the deterministic security scan
  → validates, deduplicates, and stores findings
  → marks the run completed
  → (next slices) LLM agents, Telegram notification, conversation
```

The API never runs a long audit inside the request. It only validates and
enqueues. The worker loop delegates to `RunService` (claim, retry, state
transitions) and `AuditService` (audit stages).

## Project layout

```text
src/audit_agent/
├── api/             HTTP edge: routes, controllers, schemas, presenters
├── services/        use cases and ports (RunService, FindingService, AuditService)
├── domain/          entities, enums, finding rules, errors
├── infrastructure/  SQLModel models, repositories, GitHub, inventory, scanners
├── composition.py   wiring of concrete adapters into services
├── worker.py        queue loop (interface adapter)
└── main.py          FastAPI entrypoint
```

Dependency direction:

```text
api → services → domain
repositories/infrastructure → ports (implemented)
composition → everything (wiring)
```

Rules:

- `api/routes.py` only declares HTTP routes, status codes, and dependencies.
- `api/controllers.py` handles request/response concerns, HMAC, validation, and
  calls services.
- `services/` contains use cases and does not import FastAPI, SQLModel, or HTTP
  clients.
- `repositories/` translates between SQLModel models and domain entities.
- `domain/` has no framework or database imports.
- `infrastructure/` holds adapters: config, database, GitHub, filesystem,
  redaction, and scanners.

## Agent skill packs

Each product agent loads a focused, read-only instruction pack from
`src/audit_agent/skills/`:

| Agent | Pack | Adapted from |
|---|---|---|
| SecurityAgent | `security/SKILL.md` | `security-reviewer`, `audit-context-building`, OWASP ASVS/Top 10, CWE Top 25 |
| QualityAgent | `quality/SKILL.md` | `code-review-excellence`, `code-review-expert` |
| TestingAgent | `testing/SKILL.md` | `test-driven-development`, `systematic-debugging` |
| ValidatorAgent | `validator/SKILL.md` | `requesting-code-review`, `receiving-code-review` |
| ChatAgent | `chat/SKILL.md` | review feedback principles, remediation guidance |

The third-party skills installed in `.agents/skills/` are local development
references. They are not loaded verbatim into the audit agents: those skills
assume write access, git, and shell commands, while the audit agents are
read-only and must return the product's structured finding schema. The packs in
`src/audit_agent/skills/` are the adapted versions. See
`src/audit_agent/skills/README.md` for sources and security notes.

## Quickstart

Requirements: Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run uvicorn audit_agent.main:app --reload
```

In another terminal:

```bash
uv run python -m audit_agent.worker
```

The database is created automatically at `./data/audit.db`. Copy
`.env.example` to `.env` only if you need to change defaults.

### Create a real scan

The backend downloads public repositories without credentials:

```bash
curl -s -X POST http://localhost:8000/api/v1/runs \
  -H 'Content-Type: application/json' \
  -d '{
    "repo_full_name": "octocat/Hello-World",
    "commit_sha": "7fd1a60b01f91b314f59955a4e4d4e80d8edf11d",
    "ref": "refs/heads/agent-audit"
  }'
```

For private repositories set `AUDIT_GITHUB_TOKEN` to a read-only token before
starting the API and worker.

The response is `202 Accepted` with the run id. Repeating the same
`repo_full_name + commit_sha` returns `200 OK` with the existing run.

### Inspect it

```bash
curl -s http://localhost:8000/api/v1/runs/<run_id>
curl -s http://localhost:8000/api/v1/runs/<run_id>/events
curl -s http://localhost:8000/api/v1/runs/<run_id>/findings
curl -s http://localhost:8000/api/v1/runs
```

The findings endpoint accepts `?severity=critical` and `?dimension=security`.

### Local security demo (no GitHub, no LLM key)

The demo command generates a temporary fixture with fake credentials, runs the
same pipeline and scanners directly, prints the findings, and deletes the
fixture. No secret-like files are committed:

```bash
uv run python -m audit_agent.demo
```

Expected summary:

```text
Security scan completed: 4 files scanned, 4 finding(s)
(critical: 1, high: 1, medium: 2).
```

The evidence is always masked before it is stored or printed.

### HMAC

If `AUDIT_WEBHOOK_SECRET` is set, requests must include:

```text
X-Audit-Signature: sha256=<hex hmac of the raw body>
```

Without the secret the API accepts unsigned requests, which is convenient for
local development but must not be used in production.

## Docker

```bash
docker compose up --build
```

This starts the API on port `8000` and a worker sharing the same SQLite file
through `./data`. SQLite with WAL is enough for the demo; the repository layer
is intentionally small so it can be migrated to Postgres for production.

## Tests

```bash
uv run pytest
```

The 24 tests cover the API contract, idempotency, HMAC enforcement, event
recording, service-level claim/stale/retry behavior, snapshot extraction
(including path traversal), inventory limits, secret detection, secret masking,
finding persistence, deduplication, audit failure/requeue, the findings API,
and the agent skill-pack loader.

## Design decisions

- **API enqueues, worker executes.** GitHub runners are ephemeral; the audit
  needs durable state, retries, and a conversation service that outlives the
  run.
- **Layered boundaries.** Routes only speak HTTP, controllers orchestrate the
  request, services hold use cases, repositories own SQLModel, and the domain
  stays framework-free. `composition.py` is the only place that knows concrete
  adapters.
- **DB-backed queue.** No Redis or Celery in the MVP. A status column plus an
  atomic `UPDATE ... WHERE status = 'queued'` is enough for one worker and
  keeps the deployment small. Postgres can replace SQLite without changing the
  API contract.
- **Idempotency by commit.** A re-run of the same commit returns the existing
  run instead of duplicating work.
- **Snapshot safety.** Tarballs are size-limited, path traversal is rejected,
  symlinks are skipped, and extraction uses Python's safe `data` filter.
- **Secrets never leave the scanner.** Evidence is masked before storage and
  before any future LLM call; the raw value is only used in memory to detect
  the finding.
- **Deterministic baseline, then LLM.** The secret scanner gives high-signal,
  reproducible findings. The LLM security agent will add logic and context
  findings on top, not replace this baseline.
- **Traceability data from day one.** The UI is deferred, but stages, attempts,
  errors, tokens, and cost are recorded now.

## Next step

Add the LLM security agent using the security skill pack, OpenAI `gpt-6-luna`,
read-only tools, and structured findings. Then add the quality and testing
dimensions, the validator, the GitHub Action, and the Telegram conversation.
