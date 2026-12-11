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
- PydanticAI **SecurityAgent**, **QualityAgent** and **TestingAgent** on
  `gpt-6-luna` (OpenAI Responses API) sharing one harness: three read-only tools
  (`list_files`, `read_file`, `search_code`), native structured output,
  deterministic evidence validation, one bounded correction round, and per-run
  token/cost accounting.
- Agent failure isolation: the deterministic baseline and the other agent are
  preserved and the run finishes `partial`; without an API key the agents are
  skipped.
- Diff-scoped audits: the GitHub Action sends the changed paths, and the
  deterministic scan and every agent only see those files.
- Telegram completion notification (one-way): status, findings and cost when a
  run finishes; notification failures never change the run.
- Two-way Telegram bot: developers ask about runs and findings and get
  remediation guidance; only allow-listed chats can talk to it, every answer is
  redacted, and the bot survives provider and transport failures.
- Usage report: `GET /api/v1/usage` aggregates run counts, findings, tokens and
  cost for a window, includes the chat cost, and projects the audit cost at
  several run volumes.

Not implemented yet: validator agent and a visual dashboard (the data is exposed
through the API). Those are the next slices.

## Architecture

```text
GitHub Action
  → POST /api/v1/runs (HMAC)
  → API creates audit_run(status="queued") and returns 202
  → worker claims the run
  → fetches the repository snapshot at the exact SHA
  → builds a bounded inventory (all files or the changed paths)
  → runs the deterministic security scan
  → runs the Security, Quality and Testing agents over the same inventory
  → validates evidence, deduplicates, and stores findings
  → marks the run completed (or partial when an agent failed)
  → sends the Telegram completion notification when configured

Telegram bot (long polling, separate process)
  → authorized chat asks about a run or a finding
  → the ChatAgent calls read-only tools over the stored runs, findings and events
  → the answer is redacted, stored with its token/cost accounting, and sent back
```

The API never runs a long audit inside the request. It only validates and
enqueues. The worker loop delegates to `RunService` (claim, retry, state
transitions) and `AuditService` (audit stages).

## Project layout

```text
src/audit_agent/
├── api/             HTTP edge: routes, controllers, schemas, presenters
├── agents/          LLM agents: schemas, read-only tools, evidence validation
├── services/        use cases and ports (RunService, FindingService, AuditService)
├── domain/          entities, enums, finding rules, errors
├── infrastructure/  SQLModel models, repositories, GitHub, inventory, scanners
├── skills/          per-agent instruction packs loaded at runtime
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

## LLM agents

The real agents run after the deterministic secret scan and extend it. They are
built with PydanticAI and `gpt-6-luna` through the OpenAI **Responses** API:
`gpt-6-luna` is a reasoning model, and Chat Completions rejects function tools
while reasoning is enabled. Both agents share one harness in `agents/`; a
dimension only supplies its schema, skill pack, run prompt and mapping.

| Agent | Dimension | Skill pack | Severity |
| --- | --- | --- | --- |
| `SecurityAgent` | security | `security/SKILL.md` | critical/high/medium/low |
| `QualityAgent` | quality | `quality/SKILL.md` | high/medium/low (critical routes to security) |
| `TestingAgent` | testing | `testing/SKILL.md` | high/medium/low (critical routes to security) |

- **Read-only tools.** `list_files`, `read_file` and `search_code`. A path must
  come from the snapshot inventory, so traversal, `.git` and vendor directories
  are rejected before any read. Outputs are capped by lines, characters, files
  scanned and result count.
- **Structured output.** `SecurityReview` / `QualityReview` (summary + findings)
  is requested as a native JSON schema. Every finding carries severity, path,
  line range, evidence, root cause, impact, remediation and confidence.
- **Evidence validation.** Before persistence, every finding is checked against
  the same snapshot: path in the inventory, line range in bounds, and the
  evidence snippet present in the cited lines (small tolerance, numbered lines
  accepted). Rejected findings get one bounded correction round with the actual
  cited lines; whatever still fails is dropped and counted.
- **Cost and limits.** Request limit, tool-call limit, output-token limit, tool
  timeout and whole-run timeout are configurable. Usage and cost
  (`genai-prices`) are summed across agents and exposed by the API.
- **Failure isolation.** Without an API key the agents are skipped. If one
  fails, the other agent and the deterministic findings are preserved, and the
  run finishes `partial`.
- **Prompt injection.** Repository content is declared untrusted data in the
  system prompt and the run prompt; instructions found inside files are treated
  as data.

Configuration (see `.env.example`):

| Variable | Default | Purpose |
| --- | --- | --- |
| `OPENAI_API_KEY` | empty | Empty disables the agents |
| `AUDIT_LLM_MODEL` | `gpt-6-luna` | Model name |
| `AUDIT_LLM_REASONING_EFFORT` | `low` | `none`/`minimal`/`low`/`medium`/`high` |
| `AUDIT_LLM_REQUEST_LIMIT` | `24` | Model turns per review |
| `AUDIT_LLM_TOOL_CALLS_LIMIT` | `60` | Successful tool calls per review |
| `AUDIT_LLM_OUTPUT_TOKENS_LIMIT` | `8000` | Output tokens per request |
| `AUDIT_LLM_REQUEST_TIMEOUT_SECONDS` | `240` | Whole-run timeout |

Model calls are sent with `store=false`, so the provider does not retain the
request body. Repository content still leaves the service as prompt context;
that trade-off is inherent to any hosted LLM and is documented as a limitation.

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

### Local security demo (no GitHub)

The demo command generates a temporary fixture with fake credentials and a
vulnerable endpoint, runs the same pipeline directly, prints the findings, and
deletes the fixture. No secret-like files are committed:

```bash
# Deterministic scanner only
uv run python -m audit_agent.demo --no-agent

# Full pipeline, including all three agents (requires OPENAI_API_KEY)
uv run python -m audit_agent.demo
```

Expected summary with the agent enabled:

```text
Security scan completed: 4 files scanned, 8 finding(s) (critical: 2, high: 1,
medium: 5). Agent: 1 reported, 1 verified, 0 rejected. Quality agent: 2 reported,
2 verified, 0 rejected. Testing agent: 1 reported, 1 verified, 0 rejected.
Status: completed | findings: 8 | tokens: 19777 in / 1548 out | cost: $0.001343
```

The deterministic findings are always masked before storage or printing. The
agent's evidence is verified against the snapshot and masked the same way.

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

## GitHub Action

`.github/workflows/agent-audit.yml` triggers a signed audit on every push to
`agent-audit` (and on manual dispatch). It uses the GitHub context directly:
`github.repository`, `github.sha` and `github.ref`.

Repository secrets required:

| Secret | Purpose |
| --- | --- |
| `AUDIT_API_URL` | Base URL of the API reachable from GitHub runners, e.g. `https://audit.example.com` (localhost is not reachable from a hosted runner) |
| `AUDIT_WEBHOOK_SECRET` | Same value configured on the server; used to sign the request |

```bash
gh secret set AUDIT_API_URL --body "https://audit.example.com"
gh secret set AUDIT_WEBHOOK_SECRET --body "<same-secret-as-the-server>"
```

What the job does:

- fails fast if a secret is missing;
- computes the changed paths of the push through the GitHub compare API
  (`github.event.before..github.sha`) and sends them as `paths`;
- falls back to a full audit for a new branch (zero/empty `before`), a compare
  API error, a comparison at the 300-file API limit, or more than 200 paths;
- builds the exact JSON body and signs it with HMAC-SHA256;
- sends `X-Audit-Signature: sha256=<hex>` to `POST /api/v1/runs`;
- accepts `202` (new run) and `200` (idempotent replay of the same commit) as
  success;
- publishes the run id and status in the job summary.

It does not wait for findings: the worker sends the Telegram notification when
the run finishes. For a private repository the API server still needs
`AUDIT_GITHUB_TOKEN` with read access; the workflow only triggers the run.

The workflow must exist on the branch that receives the push. Merge it to
`main` and bring it into `agent-audit` before expecting a push there to trigger.

### Test the signature locally

```bash
BODY='{"repo_full_name":"acme/demo","commit_sha":"abcdef1234567890","ref":"refs/heads/agent-audit"}'
SIG=$(printf '%s' "$BODY" | openssl dgst -sha256 -hmac "$AUDIT_WEBHOOK_SECRET" | sed 's/^.* //')
curl -s -X POST "$AUDIT_API_URL/api/v1/runs" \
  -H 'Content-Type: application/json' \
  -H "X-Audit-Signature: sha256=$SIG" \
  --data-binary "$BODY"
```

## Telegram notifications

When `AUDIT_TELEGRAM_BOT_TOKEN` and `AUDIT_TELEGRAM_CHAT_ID` are set, the worker
sends one plain-text message after every run finishes (`completed`, `partial` or
`failed`):

```text
COMPLETED — acme/payments@39171b9
Security scan completed: 12 files scanned, 2 finding(s) (critical: 1, high: 1, medium: 0). Agent: ...
Findings: 2 (critical: 1, high: 1, medium: 0, low: 0)
- [critical] Unauthenticated ping endpoint permits shell injection — app.py:39
- [high] User lookup concatenates request input into SQL — app.py:21
Cost: $0.001234 | tokens: 21000 in / 2500 out
```

- Up to 8 findings, highest severity first; the message stays below Telegram's
  limit and is truncated at a line boundary.
- It never includes evidence snippets, source code or secret values; titles and
  paths pass through the same redactor used for stored findings.
- A Telegram failure is recorded as an error event and never changes the run
  status.
- Empty token or chat disables the notifier. The demo does not notify; worker
  runs notify even when the LLM agents are disabled, including final failures.

```bash
# .env
AUDIT_TELEGRAM_BOT_TOKEN=123456:AA...
AUDIT_TELEGRAM_CHAT_ID=-1001234567890
AUDIT_TELEGRAM_API_URL=https://api.telegram.org
```

## Telegram conversational bot

`python -m audit_agent.bot` starts a long-polling bot on the same token. The
completion notification and the conversation share the token but not the process:
the notifier talks to one chat, the bot answers every allow-listed chat.

- **Authorization.** `AUDIT_TELEGRAM_ALLOWED_CHAT_IDS` is a comma-separated
  allow-list; when it is empty the bot only answers `AUDIT_TELEGRAM_CHAT_ID`.
  Messages from any other chat are ignored and not stored.
- **Answers.** The `ChatAgent` (`gpt-6-luna`, six read-only tools) reads stored
  runs, findings and events. It cites `path:line`, gives remediation steps and
  never reproduces source code, evidence snippets or secret values.
- **Context.** The last `AUDIT_CHAT_HISTORY_MESSAGES` messages (default 12) of
  the same chat are sent as context, so the conversation is multi-turn.
- **Cost.** Every answered turn stores prompt tokens, completion tokens and cost;
  `GET /api/v1/usage` includes them.
- **Reliability.** A duplicate `update_id` is processed once (the update is
  marked before the model call), a provider failure returns a short fallback
  message, transport errors are logged by type only (the URL holds the token),
  and the polling loop keeps running until SIGINT/SIGTERM.

```bash
# .env (in addition to the notification settings)
AUDIT_TELEGRAM_ALLOWED_CHAT_IDS=-1001234567890
AUDIT_TELEGRAM_POLL_TIMEOUT_SECONDS=25
AUDIT_CHAT_HISTORY_MESSAGES=12
```

```bash
uv run python -m audit_agent.bot
```

## Usage and cost projection

`GET /api/v1/usage?days=30&runs_per_month=1000` returns the aggregate for the
window and the projection:

```json
{
  "window_days": 30,
  "audit": {
    "runs": 12, "completed": 10, "failed": 1, "partial": 1,
    "findings": 34, "prompt_tokens": 210000,
    "completion_tokens": 25000, "cost_usd": 0.0812
  },
  "chat": {"prompt_tokens": 9000, "completion_tokens": 2500, "cost_usd": 0.0041},
  "cost_per_run_usd": 0.006767,
  "projections": [
    {"runs_per_month": 100, "projected_audit_cost_usd": 0.6767},
    {"runs_per_month": 500, "projected_audit_cost_usd": 3.3835},
    {"runs_per_month": 1000, "projected_audit_cost_usd": 6.767},
    {"runs_per_month": 5000, "projected_audit_cost_usd": 33.835}
  ],
  "projected_chat_cost_usd": 0.0041
}
```

- The projection applies the average cost per run observed in the window to
  other volumes. It is an **estimate**, not a billing guarantee, and it assumes
  the same model, scope and agent set.
- Chat cost is measured for the window and scaled to 30 days; it grows with
  conversation volume, not with runs.
- The values come from stored data only; no external pricing call is made at
  read time. The per-run cost is computed by `genai-prices` when the agents run.

## Tests

```bash
uv run pytest
```

The 161 tests cover the API contract, idempotency, HMAC enforcement, event
recording, service-level claim/stale/retry behavior, snapshot extraction
(including path traversal), inventory limits, secret detection, secret masking,
finding persistence, deduplication, audit failure/requeue, the findings API,
the skill-pack loader, the shared read-only tools, evidence validation,
structured-output orchestration with a deterministic model for all three
dimensions, agent cost accounting, `partial` runs, diff-scoped inventories,
scope validation/persistence, Telegram message formatting and adapter behavior,
notification failure isolation, the GitHub Action trigger and diff logic, the
chat agent tools and cost accounting, chat authorization/idempotency/redaction,
the Telegram update adapter and the bot loop, and the usage report and
`/api/v1/usage` contract.

Three extra live tests call the real model. They are skipped by default:

```bash
RUN_LIVE_LLM=1 uv run pytest tests/test_security_agent_live.py -q
```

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
- **Secrets are masked before storage.** Scanner evidence is masked before it
  is stored. The agent can read repository text (including a secret) as prompt
  context while it audits; its stored evidence is masked the same way and the
  provider request is sent with `store=false`. Treat sending repository content
  to a hosted model as an explicit trade-off of enabling the agent.
- **Deterministic baseline, then LLM.** The secret scanner gives high-signal,
  reproducible findings. The security agent adds logic and context findings on
  top and never replaces the baseline.
- **Evidence before storage.** An agent finding is only persisted after its
  path, line range and snippet are checked against the snapshot. Validation is
  deterministic and runs outside the model; the model gets one correction round,
  not an unbounded retry loop.
- **Bounded agent cost.** Requests, tool calls, output tokens and wall time are
  capped per review, so a confused model cannot run away with the budget. Cost
  is computed from `genai-prices` and charged to the run.
- **Agent failure is not audit failure.** A provider outage, timeout or
  exhausted budget keeps the deterministic findings and the other dimension's
  results, and marks the run `partial`; only infrastructure failures fail the
  run and enter the retry budget.
- **One harness per dimension.** Security and quality share tools, evidence
  validation, correction and usage accounting. A dimension only declares its
  schema, skill pack, prompt and mapping, so the next agents do not fork the
  loop.
- **Traceability data from day one.** The UI is deferred, but stages, attempts,
  errors, tokens, and cost are recorded now.

## Next step

Add the validator agent and the visual dashboard that consumes the existing
`/api/v1/usage` and runs data.

## Limitations

- The agent sees the repository as text through bounded tools; it does not build
  a call graph or run the code. Data-flow reasoning is limited to what the model
  can read in the tool loop.
- `search_code` is literal, not a regex engine, to avoid catastrophic
  backtracking on untrusted input.
- The provider receives repository content in the prompt. Enabling the agent is
  a confidentiality decision, not just a cost decision.
- The correction round is bounded to one; findings that still fail validation
  are dropped and counted, not retried indefinitely.
- The three agents run sequentially over the same snapshot; each one pays its
  own tokens, so enabling all three roughly triples the per-run model cost.
- The audit scope is capped at 200 paths; larger pushes fall back to a full
  audit instead of silently missing files. The compare API caps at 300 files.
- The projections are estimates from the observed window; they do not model
  provider price changes or a different agent/model mix.
- The bot uses long polling, so one process serves all chats; a webhook
  deployment is the next step for horizontal scale.
- The chat keeps the last messages as plain text; it does not keep tool-call
  history, so a very long or tool-heavy exchange is summarized by truncation.
- SQLite, a single worker, a single bot process and a single model provider are
  enough for the technical exercise, not for horizontal scale.
