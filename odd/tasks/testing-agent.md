# TestingAgent (third dimension)

Objective: add the testing dimension on the shared review harness, completing the three required dimensions (security, quality, testing). Base branch `feature/testing-agent` (stacked on `feature/quality-agent`). Delivery: work-unit commits. Test runner: `uv run pytest`.

## Specs

S1. `TestingAgent` uses the shared harness, the `testing` skill pack, PydanticAI/`gpt-6-luna` and `NativeOutput(TestingReview)`.

S2. Testing findings use severity `high|medium|low` (the skill reserves critical for security/data loss) and the shared evidence fields: path, line range, evidence, root cause, impact, remediation, confidence.

S3. Evidence validation is identical: inventory membership, line bounds, snippet match, one correction round, drop-and-count.

S4. Findings persist with `dimension=testing` (redaction, dedupe, `evidence_verified=True`).

S5. The pipeline runs security, quality and testing sequentially. One failing does not block the others; its findings are absent, the rest are preserved, and the run finishes `partial`. Usage is summed.

S6. Existing behavior is preserved: no-agent runs keep the exact baseline event list, and security-only / security+quality summaries keep their current wording.

S7. Tests: unit tests with a deterministic model, pipeline tests for the three agents (success, each failure, unconfigured), and a live smoke gated by env var. Docs updated.

Non-goals: ValidatorAgent, GitHub Action, Telegram, dashboard.

## Tasks

| ID | Spec | Route | Status | Evidence |
| --- | --- | --- | --- | --- |
| T1 | S1, S2, S3 | inline | done | d4c545d |
| T2 | S4, S5, S6 | inline | done | b3dd927 |
| T3 | S7 | inline | done | live smoke + docs |

## Log

L1 (2026-12-10, user request verbatim):
"bueno sigamos con el testing agent"

Context: security and quality are implemented and verified; the DOCX requires at least three dimensions.

L2 (2026-12-10, implementation): `TestingReview`/`TestingFinding` with severity high|medium|low, a run prompt focused on critical paths, missing coverage vs weak coverage, read-only phrasing and a concrete test in `remediation`; mapping to `Dimension.testing`; thin `TestingAgent` over the shared runner. Pipeline runs security, quality and testing sequentially, sums usage, and joins failure sentences without changing the first two agents' wording. Demo with three live agents: 8 findings, 19777 input / 1548 output tokens, $0.001343, testing agent 1/1 verified.

L3 (2026-12-10, verification): `uv run pytest` 82 passed + 3 live skipped; `uv run ruff check src tests` clean; all three live tests pass with `RUN_LIVE_LLM=1`. The pre-existing advisory about delimiting cited lines in the correction prompt remains a follow-up.

L4 (2026-12-10, RDD assessment): with the feature branch point `0d88fca` as base, the testing candidate is `medium` risk, `under_budget`, `review_due=false` (735 changed lines). The larger boundary `714602d` (including the quality tail the user explicitly left unreviewed when choosing the harness-only review) assesses `high`, but that tail is a previously accepted unreviewed state, not this feature. No native review is due for this candidate; record and continue.

Risk: none (new dimension + additive pipeline wiring; existing behavior is pinned by the suite and the live smoke).
