"""Read-only repository tools for the security agent.

The tools are the agent's only view of the code. They never touch the network,
never write, and never leave the snapshot inventory: a path must come from the
inventory built by the pipeline, so traversal and excluded directories are
rejected before any read happens.

Each tool is a thin wrapper over a plain function that receives the snapshot
context, which keeps the logic unit-testable without an agent run.
"""

import fnmatch
import json
from dataclasses import dataclass, field

from pydantic_ai import ModelRetry, RunContext

from audit_agent.domain.findings import safe_relative_path
from audit_agent.domain.snapshots import Inventory, TextReader


@dataclass(slots=True)
class RepositoryContext:
    """Snapshot view injected into every tool call."""

    inventory: Inventory
    reader: TextReader
    max_list_results: int = 300
    max_read_lines: int = 400
    max_read_chars: int = 24_000
    max_search_results: int = 60
    max_search_bytes: int = 5_000_000
    max_search_line_chars: int = 240
    paths: frozenset[str] = field(init=False, default=frozenset())

    def __post_init__(self) -> None:
        self.paths = frozenset(snapshot_file.path for snapshot_file in self.inventory.files)


def _require_inventory_path(deps: RepositoryContext, path: str) -> str:
    relative = safe_relative_path(path)
    if relative is None or not relative:
        raise ModelRetry(
            "Invalid path. Use a repository-relative path exactly as returned by list_files."
        )
    if relative not in deps.paths:
        raise ModelRetry(
            f"File {relative!r} is not in the repository inventory. "
            "Call list_files and use one of the returned paths."
        )
    return relative


def _dumps(payload: dict) -> str:
    return json.dumps(payload, ensure_ascii=False, separators=(",", ":"))


def list_repository_files(
    deps: RepositoryContext,
    pattern: str | None = None,
    limit: int = 200,
) -> str:
    if limit < 1:
        raise ModelRetry("limit must be at least 1.")

    max_results = min(limit, deps.max_list_results, 500)
    paths = sorted(deps.paths)
    if pattern:
        paths = [path for path in paths if fnmatch.fnmatch(path, pattern)]

    files = paths[:max_results]
    return _dumps(
        {
            "files": files,
            "total": len(paths),
            "returned": len(files),
            "truncated": len(paths) > len(files),
            "inventory_truncated": deps.inventory.truncated,
        }
    )


def read_repository_file(
    deps: RepositoryContext,
    path: str,
    start_line: int = 1,
    end_line: int | None = None,
) -> str:
    relative = _require_inventory_path(deps, path)
    text = deps.reader.read_text(relative)
    if text is None:
        raise ModelRetry(f"File {relative!r} is not readable as text or exceeds the size cap.")

    lines = text.splitlines()
    total_lines = len(lines)
    if start_line < 1:
        raise ModelRetry("start_line must be at least 1.")
    if start_line > total_lines:
        raise ModelRetry(f"start_line {start_line} is beyond the end of the file ({total_lines}).")
    if end_line is not None and end_line < start_line:
        raise ModelRetry("end_line must be greater than or equal to start_line.")

    requested_end = total_lines if end_line is None else min(end_line, total_lines)
    last_line = min(requested_end, start_line + deps.max_read_lines - 1)

    numbered: list[str] = []
    used_chars = 0
    for number in range(start_line, last_line + 1):
        line = f"{number}: {lines[number - 1]}"
        if used_chars + len(line) + 1 > deps.max_read_chars:
            break
        numbered.append(line)
        used_chars += len(line) + 1

    actual_end = start_line + len(numbered) - 1 if numbered else start_line - 1
    truncated = len(numbered) < (last_line - start_line + 1) or last_line < requested_end
    return _dumps(
        {
            "path": relative,
            "total_lines": total_lines,
            "start_line": start_line,
            "end_line": actual_end,
            "truncated": truncated,
            "content": "\n".join(numbered),
        }
    )


def search_repository_code(
    deps: RepositoryContext,
    query: str,
    case_sensitive: bool = False,
    limit: int = 40,
) -> str:
    needle = query.strip()
    if len(needle) < 2:
        raise ModelRetry("query must contain at least two non-space characters.")
    if limit < 1:
        raise ModelRetry("limit must be at least 1.")

    max_results = min(limit, deps.max_search_results, 200)
    haystack_needle = needle if case_sensitive else needle.casefold()

    matches: list[dict] = []
    scanned_bytes = 0
    files_scanned = 0
    truncated = False

    for snapshot_file in deps.inventory.files:
        if scanned_bytes >= deps.max_search_bytes:
            truncated = True
            break
        text = deps.reader.read_text(snapshot_file.path)
        if text is None:
            continue
        files_scanned += 1
        scanned_bytes += len(text.encode("utf-8", errors="ignore"))

        for number, line in enumerate(text.splitlines(), start=1):
            haystack = line if case_sensitive else line.casefold()
            if haystack_needle not in haystack:
                continue
            matches.append(
                {
                    "path": snapshot_file.path,
                    "line": number,
                    "text": line.strip()[: deps.max_search_line_chars],
                }
            )
            if len(matches) >= max_results:
                truncated = True
                break
        if truncated:
            break

    return _dumps(
        {
            "query": needle,
            "matches": matches,
            "returned": len(matches),
            "files_scanned": files_scanned,
            "scanned_bytes": scanned_bytes,
            "truncated": truncated,
        }
    )


def list_files(
    ctx: RunContext[RepositoryContext],
    pattern: str | None = None,
    limit: int = 200,
) -> str:
    """List repository files from the snapshot inventory.

    Args:
        pattern: Optional glob such as '*.py' or 'src/*/*.ts'. Omit to list all.
        limit: Maximum number of paths to return (1-500).
    """
    return list_repository_files(ctx.deps, pattern, limit)


def read_file(
    ctx: RunContext[RepositoryContext],
    path: str,
    start_line: int = 1,
    end_line: int | None = None,
) -> str:
    """Read a repository file with 1-based numbered lines.

    Args:
        path: Repository-relative path exactly as returned by list_files.
        start_line: First line to read (1-based).
        end_line: Last line to read (inclusive). Omit to read up to the cap.
    """
    return read_repository_file(ctx.deps, path, start_line, end_line)


def search_code(
    ctx: RunContext[RepositoryContext],
    query: str,
    case_sensitive: bool = False,
    limit: int = 40,
) -> str:
    """Search a literal string across the snapshot inventory.

    Args:
        query: Literal text to find. Regular expressions are not supported.
        case_sensitive: Match case exactly when true.
        limit: Maximum number of matches to return (1-200).
    """
    return search_repository_code(ctx.deps, query, case_sensitive, limit)
