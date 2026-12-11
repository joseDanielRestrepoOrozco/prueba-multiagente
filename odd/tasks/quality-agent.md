# QualityAgent (second dimension)

Objective: add the quality dimension using the shared review harness extracted from the SecurityAgent, so the system reaches the three required dimensions with security and the deterministic baseline. Base branch `feature/quality-agent` (stacked on `feature/security-agent`). Delivery: work-unit commits. Test runner: `uv run pytest`.

## Specs

S1. Extract the reusable agent harness into `agents/`: read-only tools, evidence validation, prompt helpers, limits and the review loop (structured output, inventory scope, correction round, usage). `SecurityAgent` keeps its public behavior and tests green.

S2. `QualityAgent` uses the same PydanticAI/`gpt-6-luna` Responses setup and the `quality` skill pack, with `NativeOutput(QualityReview)`.

S3. Quality output uses severity `high|medium|low` (the skill reserves critical for security/data loss), with path, line range, evidence, root cause, impact, remediation and confidence.

S4. Evidence validation is identical: inventory membership, line bounds, snippet match, one correction round, drop-and-count.

S5. Findings persist with `dimension=quality` through `FindingService` (redaction, dedupe, `evidence_verified=True`).

S6. The audit pipeline runs security and quality reviewers independently: one failing does not block the other, its findings are preserved, and the run finishes `partial` if any configured reviewer fails. Token/cost usage is summed.

S7. Existing behavior is preserved: agent-less output and events stay at baseline; security-only output keeps its current wording.

S8. Tests: harness regressions, quality agent with a deterministic model, pipeline with both reviewers (success, partial, unconfigured), and a live smoke gated by env var. Docs updated.

Non-goals: TestingAgent, ValidatorAgent, GitHub Action, Telegram, dashboard.

## Tasks

| ID | Spec | Route | Status | Evidence |
| --- | --- | --- | --- | --- |
| T1 | S1, S7 | inline | pending | shared harness + security delegation |
| T2 | S2, S3, S4 | inline | pending | quality package + tests |
| T3 | S5, S6, S7 | inline | pending | pipeline/composition/demo + tests |
| T4 | S8 | inline | pending | live smoke + docs |

## Log

L1 (2026-12-10, user request verbatim):
"procedamos con ese quealityAgent"

Context: continuation of "Implementar el SecurityAgent... primer agente real del sistema multiagente"; the DOCX requires at least three dimensions, security is done, quality and testing remain.

L2 (2026-12-10, decisions): extract the harness before the third agent instead of duplicating the loop; quality imports shared modules, never security modules. Quality severity excludes `critical`. One OpenAI model/limits configuration serves both agents; usage is summed per run. Branch stacked on `feature/security-agent` because that branch is not merged yet.
