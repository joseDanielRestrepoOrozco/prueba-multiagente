"""Deterministic evidence validation for agent findings.

The model is asked to cite exact lines, but a model can hallucinate a path, a
line number or a snippet. Nothing reaches the database until the finding is
checked against the snapshot the tools read from. Invalid findings are returned
to the model once for correction; what still fails is dropped.
"""

import re
from collections.abc import Collection, Sequence
from dataclasses import dataclass
from typing import Protocol

from audit_agent.domain.findings import safe_relative_path
from audit_agent.domain.snapshots import TextReader


class EvidenceFinding(Protocol):
    file_path: str
    line_start: int
    line_end: int | None
    evidence: str


class EvidenceReview(Protocol):
    findings: Sequence[EvidenceFinding]

LINE_NUMBER_PREFIX = re.compile(r"^\s*\d+:\s?")
MAX_CITED_LINES = 40
MAX_CITED_LINE_CHARS = 200


def _clean_line(line: str) -> str:
    return LINE_NUMBER_PREFIX.sub("", line.strip()).strip()


def _normalized_block(lines: Sequence[str]) -> str:
    return "\n".join(cleaned for line in lines if (cleaned := _clean_line(line)))


@dataclass(frozen=True, slots=True)
class EvidenceIssue:
    """A finding that failed validation, ready to be sent back to the model."""

    index: int
    reason: str
    cited_lines: str | None = None


class EvidenceValidator:
    """Validate findings against the snapshot text the tools can read.

    When `allowed_paths` is provided, findings must also cite a file that the
    tools can reach: a path excluded from the inventory is rejected even if it
    exists on disk.
    """

    def __init__(
        self,
        reader: TextReader,
        *,
        tolerance: int = 2,
        allowed_paths: Collection[str] | None = None,
    ) -> None:
        self.reader = reader
        self.tolerance = max(0, tolerance)
        self.allowed_paths = None if allowed_paths is None else frozenset(allowed_paths)
        self._cache: dict[str, list[str] | None] = {}

    def _lines(self, relative_path: str) -> list[str] | None:
        if relative_path not in self._cache:
            text = self.reader.read_text(relative_path)
            self._cache[relative_path] = None if text is None else text.splitlines()
        return self._cache[relative_path]

    def validate(self, review: EvidenceReview) -> list[EvidenceIssue]:
        issues: list[EvidenceIssue] = []
        for index, finding in enumerate(review.findings):
            reason, cited_lines = self._check(finding)
            if reason is not None:
                issues.append(EvidenceIssue(index=index, reason=reason, cited_lines=cited_lines))
        return issues

    def _check(self, finding: EvidenceFinding) -> tuple[str | None, str | None]:
        relative_path = safe_relative_path(finding.file_path)
        if relative_path is None:
            return "path is not a safe repository-relative path", None
        if self.allowed_paths is not None and relative_path not in self.allowed_paths:
            return f"file {relative_path!r} is not in the repository inventory", None

        lines = self._lines(relative_path)
        if lines is None:
            return f"file {relative_path!r} does not exist in the snapshot", None

        total_lines = len(lines)
        start = finding.line_start
        end = finding.line_end or finding.line_start
        if start > total_lines:
            return (
                f"line_start {start} is outside 1..{total_lines}",
                self._cited(lines, 1, total_lines),
            )
        if end < start:
            return "line_end is smaller than line_start", None
        if end > total_lines:
            return f"line_end {end} is outside 1..{total_lines}", self._cited(
                lines, start, total_lines
            )

        snippet = _normalized_block(finding.evidence.splitlines())
        if not snippet:
            return "evidence snippet is empty", None

        window_start = max(1, start - self.tolerance)
        window_end = min(total_lines, end + self.tolerance)
        window = _normalized_block(lines[window_start - 1 : window_end])
        if snippet not in window:
            return (
                f"evidence snippet does not match cited lines {start}-{end}",
                self._cited(lines, start, end),
            )
        return None, None

    def _cited(self, lines: Sequence[str], start: int, end: int) -> str:
        last = min(end, start + MAX_CITED_LINES - 1, len(lines))
        return "\n".join(
            f"{number}: {lines[number - 1][:MAX_CITED_LINE_CHARS]}"
            for number in range(max(1, start), last + 1)
        )
