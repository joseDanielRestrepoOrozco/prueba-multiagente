"""Plain-text completion message for the Telegram notifier.

The message intentionally carries no evidence snippets: findings are rendered
from their metadata (severity, title, location) so a chat notification never
leaks source code or secrets. The text is kept below the Telegram limit and
truncated at a line boundary when needed.
"""

from collections.abc import Sequence

from audit_agent.domain.entities import AuditRun, Finding
from audit_agent.domain.findings import SEVERITY_RANK, severity_counts
from audit_agent.domain.outcomes import RunOutcome

MAX_MESSAGE_CHARS = 3900
MAX_FINDINGS = 8
TRUNCATION_MARKER = "… (truncated)"


def _finding_line(finding: Finding) -> str:
    return (
        f"- [{finding.severity.value}] {finding.title} "
        f"— {finding.file_path}:{finding.line_start}"
    )


def _truncate(text: str) -> str:
    if len(text) <= MAX_MESSAGE_CHARS:
        return text

    # Reserve room for the marker and the newline that precedes it, then cut at
    # the last complete line inside that budget.
    budget = MAX_MESSAGE_CHARS - len(TRUNCATION_MARKER) - 1
    head = text[:budget]
    boundary = head.rfind("\n")
    if boundary == -1:
        return f"{head}\n{TRUNCATION_MARKER}"
    return f"{head[:boundary]}\n{TRUNCATION_MARKER}"


def build_completion_message(
    run: AuditRun,
    findings: Sequence[Finding],
    outcome: RunOutcome,
) -> str:
    counts = severity_counts(findings)
    ordered = sorted(
        findings,
        key=lambda finding: (
            SEVERITY_RANK[finding.severity],
            finding.file_path,
            finding.line_start,
        ),
    )

    breakdown = (
        f"critical: {counts['critical']}, high: {counts['high']}, "
        f"medium: {counts['medium']}, low: {counts['low']}"
    )
    if counts["info"]:
        breakdown += f", info: {counts['info']}"

    lines = [
        f"{outcome.status.value.upper()} — {run.repo_full_name}@{run.commit_sha[:7]}",
        outcome.summary,
        f"Findings: {len(findings)} ({breakdown})",
    ]
    lines.extend(_finding_line(finding) for finding in ordered[:MAX_FINDINGS])
    lines.append(
        f"Cost: ${outcome.cost_usd:.6f} | tokens: {outcome.prompt_tokens} in / "
        f"{outcome.completion_tokens} out"
    )

    return _truncate("\n".join(lines))
