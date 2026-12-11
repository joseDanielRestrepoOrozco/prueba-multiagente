# GitHub Action (CI trigger)

Objective: trigger an audit run automatically on every push to `agent-audit`, signed with HMAC, using the existing `POST /api/v1/runs` contract. Base branch `feature/github-action` (from `main`). Delivery: work-unit commits.

## Specs

S1. `.github/workflows/agent-audit.yml` runs on `push` to `agent-audit` and on manual `workflow_dispatch`.

S2. The workflow sends `repo_full_name`, `commit_sha` and `ref` from the GitHub context (`github.repository`, `github.sha`, `github.ref`).

S3. The exact raw request body is signed with HMAC-SHA256 and sent as `X-Audit-Signature: sha256=<hex>`, matching `api/security.py` byte for byte.

S4. Configuration comes from repository secrets `AUDIT_API_URL` and `AUDIT_WEBHOOK_SECRET`; the job fails fast with an actionable error if either is missing.

S5. `202` (new run) and `200` (idempotent replay) are success; any other status fails the job. The run id and status are exposed as step outputs and in the job summary.

S6. Least privilege (`contents: read`), no checkout, timeouts and transport retries on the HTTP call, and concurrency keyed by repository plus SHA.

S7. Docs cover secrets, the requirement that the API is reachable from GitHub runners, and that the workflow must exist on the pushed branch.

Non-goals: changed-files scoping, Telegram, deploying the API.

## Tasks

| ID | Spec | Route | Status | Evidence |
| --- | --- | --- | --- | --- |
| T1 | S1, S2, S3, S5, S6 | inline | done | workflow + local HMAC validation |
| T2 | S4, S7 | inline | done | README section + feature doc |

## Log

L1 (2026-12-10, user request verbatim):
"listo, vamos a contruir el github action"

Context: the DOCX requires the solution to run from CI on every push to `agent-audit`. The API already accepts signed run requests; the workflow is the missing trigger.

L2 (2026-12-10, implementation): workflow uses the GitHub context, signs the exact body with openssl HMAC-SHA256, accepts 202/200, publishes run id/status, and runs with `contents: read`, no checkout, a 5-minute timeout and per-SHA concurrency. Validated locally: YAML parse, `bash -n` on the step script, and `openssl` signature accepted by `verify_signature` while a forged signature is rejected.

L3 (2026-12-10, docs): README documents the two repository secrets, the reachability requirement (no localhost), the private-repo token on the server side, the branch requirement, and a local signature test.

L4 (2026-12-10, native review): two lenses (`review-risk`, `review-reliability`) were captured and admitted `approved`; the exact acknowledgement burned the authority (`gentle-ai.review-acknowledged/v1`). No blocking findings.
- Risk lens: WARNING that `AUDIT_API_URL` is not forced to `https`; SUGGESTION that the HMAC secret reaches `openssl` argv; SUGGESTION to sanitize API response fields written to `GITHUB_OUTPUT`/summary.
- Reliability lens (captured): WARNING that retry behavior is pinned only by substring assertions; WARNING that an accepted 200/202 with a non-JSON body fails the job after acceptance; SUGGESTION that shape tests are coupled to literals. A duplicate late lens result added coverage suggestions (mock does not assert the endpoint path, no unreachable-API test, README prose assertions) after approval; informational only, not part of the receipt.

Risk: item 5 (CI trigger), reviewed and approved.
