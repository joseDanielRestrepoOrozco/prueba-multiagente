class DomainError(Exception):
    """Base class for errors that belong to the domain or use cases."""


class NotFoundError(DomainError):
    def __init__(self, resource: str, identifier: str) -> None:
        super().__init__(f"{resource} not found: {identifier}")
        self.resource = resource
        self.identifier = identifier


class RunNotFoundError(NotFoundError):
    def __init__(self, run_id: str) -> None:
        super().__init__("Run", run_id)


class FindingNotFoundError(NotFoundError):
    def __init__(self, finding_id: str) -> None:
        super().__init__("Finding", finding_id)


class DuplicateRunError(DomainError):
    """Raised when the repository hits the repo + commit uniqueness rule."""


class SnapshotError(DomainError):
    """Raised when a repository snapshot cannot be fetched or extracted safely."""
