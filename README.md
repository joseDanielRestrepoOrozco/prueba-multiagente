# Agent Audit

Multi-agent code audit service designed to run from CI. A GitHub Action will
trigger an audit on every push to `agent-audit`; a backend service downloads the
repository snapshot, runs the analysis pipeline, stores the findings, and
notifies the team through a conversational channel when something critical
appears.

## Current slice

This is the plumbing slice, before any LLM work:

- FastAPI API that accepts and enqueues audit runs.
- SQLite persistence with a durable queue in `audit_runs`.
- Separate worker process that claims runs and executes a pipeline.
- State machine: `queued` → `running` → `completed` / `failed` / `partial`.
- Retry budget and stale-run reaper (if a worker dies mid-run).
- Per-run event log (`run_events`) and token/cost fields ready for the cost
  model, even though the traceability dashboard comes later.
- Idempotency by `repo_full_name + commit_sha`.
- Optional HMAC signature on the trigger endpoint.
- Stub pipeline that walks the real stages without calling an LLM.

Not implemented yet: repository download, security/quality/testing agents,
GitHub Action, Telegram bot, findings persistence. Those are the next slices.

## Architecture

```text
GitHub Action
  → POST /api/v1/runs (HMAC)
  → API creates audit_run(status="queued") and returns 202
  → worker claims the run
  → worker executes the audit pipeline
  → worker stores events/results and marks the run completed
  → (next slice) Telegram notification + conversation
```

The API never runs a long audit inside the request. It only validates and
enqueues. The worker owns the state machine, retries, and heartbeat.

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

### Create a run

```bash
curl -s -X POST http://localhost:8000/api/v1/runs \
  -H 'Content-Type: application/json' \
  -d '{
    "repo_full_name": "acme/demo",
    "commit_sha": "0123456789abcdef0123456789abcdef01234567",
    "ref": "refs/heads/agent-audit"
  }'
```

The response is `202 Accepted` with the run id. Repeating the same
`repo_full_name + commit_sha` returns `200 OK` with the existing run.

### Inspect it

```bash
curl -s http://localhost:8000/api/v1/runs/<run_id>
curl -s http://localhost:8000/api/v1/runs/<run_id>/events
curl -s http://localhost:8000/api/v1/runs
```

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

The tests cover the API contract, idempotency, HMAC enforcement, event
recording, worker claim, stale-run recovery, and retry behavior.

## Design decisions

- **API enqueues, worker executes.** GitHub runners are ephemeral; the audit
  needs durable state, retries, and a conversation service that outlives the
  run.
- **DB-backed queue.** No Redis or Celery in the MVP. A status column plus an
  atomic `UPDATE ... WHERE status = 'queued'` is enough for one worker and
  keeps the deployment small. Postgres can replace SQLite without changing the
  API contract.
- **Idempotency by commit.** A re-run of the same commit returns the existing
  run instead of duplicating work.
- **Events from day one.** Traceability UI is deferred, but the data needed for
  it (stages, attempts, errors, tokens, cost) is recorded now.

## Next step

Add repository snapshot ingestion and the first real specialist agent
(security), keeping the same queue, state machine, and event contract.
