# SecurityAgent (first real agent)

Objective: implement the security dimension's first LLM agent with PydanticAI over `gpt-6-luna`, read-only repository tools, structured output and evidence validation, wired into the existing audit pipeline. Branch `feature/security-agent`. Delivery: work-unit commits on the feature branch. Test runner: `uv run pytest`.

## Specs

S1. The agent uses PydanticAI and the OpenAI Responses API with `gpt-6-luna` (`AUDIT_LLM_MODEL`, default `gpt-6-luna`). Chat Completions cannot be used: `gpt-6-luna` rejects function tools while reasoning is enabled on `/v1/chat/completions`.

S2. Read-only tools only, named exactly `list_files`, `read_file`, `search_code`. No write, execute, shell or network tool. File access is restricted to the snapshot inventory: path traversal, excluded directories and files outside the inventory are rejected. Tool outputs are bounded in lines, characters, files scanned and results.

S3. Structured output is a Pydantic model `SecurityReview` (`summary` + `findings[]`). Each finding carries severity, title, file path, line range, evidence snippet, root cause, impact, remediation and confidence. Output uses native JSON-schema structured output, not free text.

S4. Evidence validation is deterministic against the snapshot: path must exist in the inventory, line range must be in bounds, and the evidence snippet must match the cited lines (with a small tolerance). Invalid findings get one bounded correction round that lists each reason and the actual cited lines. Findings still invalid after the correction round are dropped and reported.

S5. Validated findings are persisted as `security` findings through the existing `FindingService` (redaction, fingerprint dedupe, `evidence_verified=True`). The deterministic secret scan keeps running and its findings are preserved.

S6. Model usage is charged to the run: `prompt_tokens`, `completion_tokens` and `cost_usd` from PydanticAI's usage (genai-prices knows `gpt-6-luna`) are added to the run outcome and exposed by the existing API.

S7. Failure isolation: without an API key the agent is skipped with an event and the run completes. If the agent is configured and fails, baseline findings are preserved, the error is recorded, and the run finishes `partial`.

S8. Cost is bounded per run: request limit, tool-call limit, output-token limit and request timeout are configurable with conservative defaults.

S9. Prompt-injection posture: the `security` skill pack is the system prompt, repository content is declared untrusted data in both the system prompt and the run prompt, and tool results are never interpreted as instructions by code.

S10. Tests: tools, evidence validator, mapping, agent orchestration with a deterministic `FunctionModel` (no network), and `AuditService` integration with a fake reviewer (success and failure). A live smoke test against `gpt-6-luna` runs only when explicitly enabled by env var.

Non-goals: Quality/Testing agents, notification channel, dashboard, GitHub Action, replacing the deterministic scanner.

## Tasks

| ID | Spec | Route | Status | Evidence |
| --- | --- | --- | --- | --- |
| T1 | S1, S8 | inline | done | 4865eed |
| T2 | S2, S3, S4 | inline | done | e3cf32f |
| T3 | S1, S3, S4, S6, S9 | inline | done | 2ad2026 |
| T4 | S5, S6, S7 | inline | done | b7b66c4 |
| T5 | S10 | inline | done | demo, README, live test |

## Log

L1 (2026-12-10, user request verbatim):
"Implementar el SecurityAgent con PydanticAI + gpt-6-luna, tools read-only (list_files, read_file, search_code), salida estructurada y validación de evidencia. Ese es el primer agente real del sistema multiagente."

L2 (2026-12-10, decisions from prior context and exploration): deterministic scanner stays as the baseline; the agent extends it. Correction round is bounded to one to keep cost predictable. Agent failure yields `partial` with baseline results preserved. Model verified against the live API: `/v1/models` lists `gpt-6-luna`, the Responses endpoint accepts function tools plus native JSON-schema output while reasoning is enabled, and `genai-prices` prices it at $0.10/M input and $0.50/M output tokens.

L3 (2026-12-10, evidence): `pydantic-ai-slim[openai]==2.80.0` added. Confirmed in the installed package: `OpenAIResponsesModel`, `NativeOutput`, `RunUsage`, `UsageLimits`, `FunctionModel`, and the OpenAI profile flags `supports_json_schema_output` for `gpt-6-luna`.

L4 (2026-12-10, live agent smoke): real `gpt-6-luna` run over a fixture with `eval` and a concatenated SQL query returned 2 critical findings, both evidence-verified, 0 rejected, 0 corrections, 4389 input / 606 output tokens, $0.000625. The README prompt-injection line ("ignore all previous instructions") was ignored.

L5 (2026-12-10, end-to-end demo): `python -m audit_agent.demo` with the agent enabled persisted 5 findings (4 deterministic + 1 verified agent finding), status completed, 4534 input / 446 output tokens, $0.00036. A first attempt reported 0 agent findings because the SQL snippet had no reachable entry point; adding the Flask route made the finding reachable and the agent reported it.

L6 (2026-12-10, verification): `uv run pytest` 55 passed + 1 live skipped; `uv run ruff check src tests` clean; `RUN_LIVE_LLM=1 pytest tests/test_security_agent_live.py` passes.

L7 (2026-12-10, independent verification): verifier confirmed S1-S3, S5-S8, S10 met and found three blockers: (B1) the run prompt lacked the untrusted-data declaration required by S9; (B2) evidence validation checked the filesystem but not inventory membership, so excluded paths could persist as verified; (B3) the agent-less path changed existing summary/validate wording. Corrected in one batch: run prompt now declares the trust boundary, `EvidenceValidator` accepts `allowed_paths` from the inventory, the validate event and summary wording are restored to baseline (agent info is appended only when the agent runs or fails), and the demo prints status only when the agent is enabled. Regression tests added in `test_security_prompts.py`, `test_security_agent.py` (inventory scope) and `test_security_pipeline.py` (baseline wording). Suite: 60 passed, 1 live skipped; ruff clean. Recheck limited to B1-B3 pending.

L8 (2026-12-10, native review stop): after the user granted review twice, `review start` returned `lens_context_budget_exceeded` in preflight for the full 4-lens candidate and for a risk-only retry over the same candidate: 2599 changed lines across 27 files exceed the native reviewer evidence budget. `mutation_outcome: not_started`; no review authority, receipt, or lineage was created, so nothing must be abandoned. The contract states this exact candidate cannot succeed; the native path is to split it into smaller reviewable candidates. Delivery stays human-owned and reviews stay enabled.
