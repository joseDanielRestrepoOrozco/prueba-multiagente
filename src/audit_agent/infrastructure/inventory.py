import os
from collections.abc import Collection
from pathlib import Path

from audit_agent.domain.snapshots import Inventory, SnapshotFile
from audit_agent.infrastructure.config import settings

EXCLUDED_DIRS = {
    ".git",
    ".hg",
    ".svn",
    ".venv",
    "venv",
    "node_modules",
    "vendor",
    "dist",
    "build",
    "target",
    "coverage",
    ".next",
    ".nuxt",
    ".pytest_cache",
    ".ruff_cache",
    ".mypy_cache",
    "__pycache__",
}

BINARY_SUFFIXES = {
    ".png",
    ".jpg",
    ".jpeg",
    ".gif",
    ".webp",
    ".ico",
    ".pdf",
    ".zip",
    ".gz",
    ".tgz",
    ".7z",
    ".rar",
    ".woff",
    ".woff2",
    ".ttf",
    ".eot",
    ".mp3",
    ".mp4",
    ".mov",
    ".avi",
    ".wav",
    ".so",
    ".dll",
    ".exe",
    ".pyc",
    ".class",
    ".o",
    ".a",
    ".bin",
    ".jks",
    ".p12",
    ".der",
}

LANGUAGE_BY_SUFFIX = {
    ".py": "python",
    ".js": "javascript",
    ".jsx": "javascript",
    ".mjs": "javascript",
    ".cjs": "javascript",
    ".ts": "typescript",
    ".tsx": "typescript",
    ".go": "go",
    ".java": "java",
    ".kt": "kotlin",
    ".kts": "kotlin",
    ".rb": "ruby",
    ".php": "php",
    ".cs": "csharp",
    ".rs": "rust",
    ".swift": "swift",
    ".scala": "scala",
    ".sh": "shell",
    ".bash": "shell",
    ".zsh": "shell",
    ".yml": "yaml",
    ".yaml": "yaml",
    ".json": "json",
    ".toml": "toml",
    ".ini": "ini",
    ".properties": "properties",
    ".md": "markdown",
    ".sql": "sql",
    ".html": "html",
    ".css": "css",
}

SENSITIVE_PATH_HINTS = (
    "auth",
    "security",
    "secret",
    "password",
    "token",
    "credential",
    "config",
    "settings",
    ".env",
    "dockerfile",
    "compose",
    "server",
    "api",
    "app.",
)


def _is_binary(path: Path) -> bool:
    try:
        with path.open("rb") as handle:
            chunk = handle.read(8192)
    except OSError:
        return True
    return b"\x00" in chunk


def _priority(path: str) -> int:
    lowered = path.lower()
    score = 0
    if any(hint in lowered for hint in SENSITIVE_PATH_HINTS):
        score += 10
    if lowered.endswith(
        (
            ".py",
            ".js",
            ".ts",
            ".go",
            ".java",
            ".rb",
            ".php",
            ".rs",
            ".cs",
            ".env",
            ".yaml",
            ".yml",
            ".json",
            ".toml",
            ".ini",
            ".properties",
        )
    ):
        score += 5
    if lowered.startswith(("test", "tests/", "docs/")) or "/test" in lowered:
        score -= 3
    return score


class FileInventoryBuilder:
    def __init__(self, *, max_files: int, max_file_bytes: int) -> None:
        self.max_files = max_files
        self.max_file_bytes = max_file_bytes

    def build(
        self,
        root: Path,
        *,
        allowed_paths: Collection[str] | None = None,
    ) -> Inventory:
        files: list[SnapshotFile] = []
        total_files_seen = 0
        skipped_binary = 0
        skipped_large = 0
        root = root.resolve()
        allowed = set(allowed_paths) if allowed_paths is not None else None

        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = sorted(
                directory for directory in dirnames if directory not in EXCLUDED_DIRS
            )
            for filename in sorted(filenames):
                total_files_seen += 1
                absolute_path = Path(dirpath) / filename
                relative_path = absolute_path.relative_to(root).as_posix()

                if allowed is not None and relative_path not in allowed:
                    continue

                suffix = absolute_path.suffix.lower()

                if suffix in BINARY_SUFFIXES:
                    skipped_binary += 1
                    continue

                try:
                    size = absolute_path.stat().st_size
                except OSError:
                    skipped_binary += 1
                    continue

                if size > self.max_file_bytes:
                    skipped_large += 1
                    continue

                if _is_binary(absolute_path):
                    skipped_binary += 1
                    continue

                files.append(
                    SnapshotFile(
                        path=relative_path,
                        size=size,
                        language=LANGUAGE_BY_SUFFIX.get(suffix, "text"),
                    )
                )

        files.sort(key=lambda item: (-_priority(item.path), item.path))
        truncated = len(files) > self.max_files

        return Inventory(
            files=files[: self.max_files],
            total_files_seen=total_files_seen,
            skipped_binary=skipped_binary,
            skipped_large=skipped_large,
            truncated=truncated,
        )


class FileTextReader:
    def __init__(self, root: Path, *, max_file_bytes: int) -> None:
        self.root = root.resolve()
        self.max_file_bytes = max_file_bytes

    def read_text(self, relative_path: str) -> str | None:
        candidate = (self.root / relative_path).resolve()
        if not candidate.is_relative_to(self.root) or not candidate.is_file():
            return None
        try:
            if candidate.stat().st_size > self.max_file_bytes:
                return None
            return candidate.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return None


class FileTextReaderFactory:
    def __init__(self, *, max_file_bytes: int) -> None:
        self.max_file_bytes = max_file_bytes

    def for_root(self, root: Path) -> FileTextReader:
        return FileTextReader(root, max_file_bytes=self.max_file_bytes)


def build_inventory(
    root: Path,
    *,
    max_files: int | None = None,
    max_file_bytes: int | None = None,
    allowed_paths: Collection[str] | None = None,
) -> Inventory:
    """Convenience for tests and local tools; services inject a builder."""

    return FileInventoryBuilder(
        max_files=settings.inventory_max_files if max_files is None else max_files,
        max_file_bytes=(
            settings.inventory_max_file_bytes if max_file_bytes is None else max_file_bytes
        ),
    ).build(root, allowed_paths=allowed_paths)
