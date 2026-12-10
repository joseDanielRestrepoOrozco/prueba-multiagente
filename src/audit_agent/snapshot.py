import tarfile
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

import httpx

from audit_agent.config import settings


class SnapshotError(RuntimeError):
    """Raised when a repository snapshot cannot be fetched or extracted safely."""


@dataclass(slots=True)
class Snapshot:
    root: Path
    repo_full_name: str
    commit_sha: str
    tempdir: tempfile.TemporaryDirectory | None = None

    def cleanup(self) -> None:
        if self.tempdir is not None:
            self.tempdir.cleanup()


class SnapshotFetcher(Protocol):
    def fetch(self, repo_full_name: str, commit_sha: str) -> Snapshot: ...


def extract_tarball(archive_path: Path, destination: Path) -> None:
    """Extract a GitHub tarball with size and path-traversal protections."""

    destination.mkdir(parents=True, exist_ok=True)

    with tarfile.open(archive_path, "r:gz") as archive:
        members = archive.getmembers()
        if len(members) > settings.snapshot_max_members:
            raise SnapshotError(
                f"Archive has {len(members)} members, above the "
                f"{settings.snapshot_max_members} limit"
            )

        safe_members = []
        total_size = 0
        for member in members:
            parts = Path(member.name).parts
            if member.name.startswith("/") or ".." in parts:
                raise SnapshotError("Archive contains an unsafe path")

            # Symlinks and hard links are not needed for a read-only audit and
            # can be used to escape the extraction directory.
            if member.issym() or member.islnk():
                continue
            if not (member.isfile() or member.isdir()):
                continue

            total_size += member.size
            if total_size > settings.snapshot_max_uncompressed_bytes:
                raise SnapshotError(
                    "Archive expands beyond the "
                    f"{settings.snapshot_max_uncompressed_bytes} byte limit"
                )
            safe_members.append(member)

        archive.extractall(
            destination,
            members=safe_members,
            filter="data",
        )


def _repository_root(extraction_dir: Path) -> Path:
    children = list(extraction_dir.iterdir())
    directories = [child for child in children if child.is_dir()]
    if len(children) == 1 and len(directories) == 1:
        return directories[0]
    return extraction_dir


class GitHubSnapshotFetcher:
    def __init__(
        self,
        *,
        token: str | None = None,
        api_url: str | None = None,
    ) -> None:
        self.token = token
        self.api_url = (api_url or settings.github_api_url).rstrip("/")

    def fetch(self, repo_full_name: str, commit_sha: str) -> Snapshot:
        if ".." in repo_full_name or "/" not in repo_full_name:
            raise SnapshotError("Invalid repository name")

        url = f"{self.api_url}/repos/{repo_full_name}/tarball/{commit_sha}"
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"

        tempdir = tempfile.TemporaryDirectory(prefix="audit-snapshot-")
        archive_path = Path(tempdir.name) / "repository.tar.gz"

        try:
            with (
                httpx.Client(
                    timeout=httpx.Timeout(30.0, read=120.0),
                    follow_redirects=True,
                ) as client,
                client.stream("GET", url, headers=headers) as response,
            ):
                if response.status_code == 404:
                    raise SnapshotError(
                        f"Repository or commit not found: {repo_full_name}@{commit_sha}"
                    )
                if response.status_code in {401, 403}:
                    raise SnapshotError(
                        "GitHub rejected the request; check AUDIT_GITHUB_TOKEN "
                        "permissions and rate limits"
                    )
                try:
                    response.raise_for_status()
                except httpx.HTTPStatusError as exc:
                    raise SnapshotError(
                        f"GitHub returned {response.status_code} for {repo_full_name}@{commit_sha}"
                    ) from exc

                downloaded = 0
                with archive_path.open("wb") as handle:
                    for chunk in response.iter_bytes(chunk_size=64 * 1024):
                        downloaded += len(chunk)
                        if downloaded > settings.snapshot_max_download_bytes:
                            raise SnapshotError("Snapshot exceeds the download size limit")
                        handle.write(chunk)

            extraction_dir = Path(tempdir.name) / "source"
            extract_tarball(archive_path, extraction_dir)
            root = _repository_root(extraction_dir)

            return Snapshot(
                root=root,
                repo_full_name=repo_full_name,
                commit_sha=commit_sha,
                tempdir=tempdir,
            )
        except SnapshotError:
            tempdir.cleanup()
            raise
        except Exception as exc:
            tempdir.cleanup()
            raise SnapshotError(f"Could not fetch repository snapshot: {exc}") from exc


class LocalSnapshotFetcher:
    """Fetcher used by tests and local demos; it does not copy the directory."""

    def __init__(self, root: Path) -> None:
        self.root = root.resolve()

    def fetch(self, repo_full_name: str, commit_sha: str) -> Snapshot:
        if not self.root.is_dir():
            raise SnapshotError(f"Local snapshot does not exist: {self.root}")
        return Snapshot(
            root=self.root,
            repo_full_name=repo_full_name,
            commit_sha=commit_sha,
        )


def build_fetcher() -> SnapshotFetcher:
    return GitHubSnapshotFetcher(token=settings.github_token or None)
