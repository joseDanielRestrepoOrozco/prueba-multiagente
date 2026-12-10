from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Protocol


class TextReader(Protocol):
    def read_text(self, relative_path: str) -> str | None: ...


@dataclass(slots=True)
class Snapshot:
    root: Path
    repo_full_name: str
    commit_sha: str
    _cleanup: Callable[[], None] = field(default=lambda: None, repr=False)

    def close(self) -> None:
        self._cleanup()


@dataclass(frozen=True, slots=True)
class SnapshotFile:
    path: str
    size: int
    language: str


@dataclass(slots=True)
class Inventory:
    files: list[SnapshotFile]
    total_files_seen: int
    skipped_binary: int
    skipped_large: int
    truncated: bool
