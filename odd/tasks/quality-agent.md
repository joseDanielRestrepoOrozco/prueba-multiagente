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
| T1 | S1, S7 | inline | done | 714602d |
| T2 | S2, S3, S4 | inline | done | 828d332 |
| T3 | S5, S6, S7 | inline | done | 2ff07ac |
| T4 | S8 | inline | done | live smoke + docs |

## Log

L1 (2026-12-10, user request verbatim):
"procedamos con ese quealityAgent"

Context: continuation of "Implementar el SecurityAgent... primer agente real del sistema multiagente"; the DOCX requires at least three dimensions, security is done, quality and testing remain.

L2 (2026-12-10, decisions): extract the harness before the third agent instead of duplicating the loop; quality imports shared modules, never security modules. Quality severity excludes `critical`. One OpenAI model/limits configuration serves both agents; usage is summed per run. Branch stacked on `feature/security-agent` because that branch is not merged yet.

L3 (2026-12-10, harness extraction): moved tools and evidence to `agents/`, added shared `prompts.py`, `findings_schema.py`, `mapping.py` and `review.py` (`AgentLimits` + `RepositoryReviewAgent`); `SecurityAgent` is now a thin wrapper. Security suite stayed green (60 passed, 1 skipped).

L4 (2026-12-10, quality package): `QualityReview`/`QualityFinding` with severity high|medium|low, quality run prompt, mapping to `Dimension.quality`, thin `QualityAgent` over the shared runner. Five unit tests plus mapping cover tool use, correction, inventory rejection, empty review and severity cap.

L5 (2026-12-10, pipeline and live): `AuditService` runs security and quality sequentially, sums usage, keeps the other agent's findings when one fails, and marks the run `partial`. Demo with both live agents: 4 files, 7 findings (1 critical, 2 high, 4 medium), 15148 input / 1104 output tokens, $0.000954, quality agent 2 reported/2 verified. Both live tests (`RUN_LIVE_LLM=1`) pass.

L6 (2026-12-10, verification): `uv run pytest` 70 passed + 2 live skipped; `uv run ruff check src tests` clean.

L7 (2026-12-10, independent verification): verifier confirmed S1-S6 met and found two blockers: (B1) README still listed the quality dimension as unimplemented; (B2) an agent-less run gained an `analyze_quality_agent` skip event, changing the baseline event list. Corrected: README updated; the quality reviewer no longer announces a skip when disabled (security keeps its historical skip event), so agent-less and security-only event lists match baseline. Advisories fixed too: agent-less cost is now the float `0.0`, and `SecurityAgent.limits`/`max_findings` are restored as properties. Regression tests added for the baseline event list and the security-only run. Suite: 72 passed, 2 live skipped; ruff clean. Recheck limited to B1/B2 pending.

L8 (2026-12-10, native review): user chose to review the harness slice. Detached worktree at `714602d`, base `f32860e`, lens `review-risk`. START created authority (`lineage review-4c2daab19db80983`). The first two host-relay launches reported `provider_failed`, but a late result completed; the raw reviewer JSON was captured with `review capture-result --input`, admitted as `approved` with zero findings, and the exact `review acknowledge-approved` invocation burned the authority (`gentle-ai.review-acknowledged/v1`, `authority: burned`). A duplicate late attempt reported one pre-existing advisory: the correction prompt embeds cited repository lines without an explicit untrusted-data delimiter. It is pre-existing (moved unchanged by the refactor), so it is a follow-up, not a blocker.
