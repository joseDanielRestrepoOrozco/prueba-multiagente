from audit_agent.domain.enums import Dimension
from audit_agent.domain.findings import FindingDraft
from audit_agent.domain.snapshots import Inventory, TextReader
from audit_agent.infrastructure.redaction import (
    SECRET_PATTERNS,
    SecretPattern,
    redact_secrets,
)

PLACEHOLDER_VALUES = {
    "password",
    "passwd",
    "secret",
    "token",
    "apikey",
    "api_key",
    "changeme",
    "change-me",
    "example",
    "dummy",
    "test",
    "none",
    "null",
    "true",
    "false",
    "xxxxxxxx",
}

LOW_SIGNAL_PATH_PARTS = (
    "test",
    "tests",
    "spec",
    "fixture",
    "fixtures",
    "example",
    "examples",
    "sample",
    "samples",
    "docs",
)


def _looks_like_secret(value: str) -> bool:
    stripped = value.strip()
    lowered = stripped.lower()

    if not stripped or lowered in PLACEHOLDER_VALUES:
        return False
    if lowered.startswith(
        ("your_", "your-", "<", "example", "sample", "changeme", "change-me", "xxx", "***")
    ):
        return False
    if len(stripped) < 12:
        return False
    if not any(character.isalpha() for character in stripped):
        return False
    if not any(character.isdigit() for character in stripped):
        return False
    return not stripped.startswith(("http://", "https://", "/", "./", "../"))


def _line_number(text: str, position: int) -> int:
    return text.count("\n", 0, position) + 1


def _line_text(text: str, position: int) -> str:
    line_start = text.rfind("\n", 0, position) + 1
    line_end = text.find("\n", position)
    if line_end == -1:
        line_end = len(text)
    return text[line_start:line_end].strip()


def _draft_for_match(
    *,
    file_path: str,
    line_number: int,
    line: str,
    secret_pattern: SecretPattern,
    confidence: float,
) -> FindingDraft:
    return FindingDraft(
        dimension=Dimension.security,
        severity=secret_pattern.severity,
        title=secret_pattern.title,
        file_path=file_path,
        line_start=line_number,
        line_end=line_number,
        evidence=redact_secrets(line)[:300],
        root_cause="A credential is hardcoded in source control.",
        impact=secret_pattern.impact,
        remediation=secret_pattern.remediation,
        confidence=confidence,
        evidence_verified=True,
        rule_id=secret_pattern.name,
    )


def scan_secrets(
    inventory: Inventory,
    reader: TextReader,
    *,
    limit: int = 200,
) -> list[FindingDraft]:
    """Scan text files for high-signal credential patterns.

    The raw secret never leaves this function: evidence is redacted before it
    is stored or sent anywhere.
    """

    drafts: list[FindingDraft] = []
    seen: set[tuple[str, str, int]] = set()

    for snapshot_file in inventory.files:
        lowered_path = snapshot_file.path.lower()
        text = reader.read_text(snapshot_file.path)
        if text is None:
            continue

        for secret_pattern in SECRET_PATTERNS:
            if secret_pattern.name == "generic_credential" and any(
                part in lowered_path for part in LOW_SIGNAL_PATH_PARTS
            ):
                continue

            for match in secret_pattern.pattern.finditer(text):
                if secret_pattern.value_group:
                    candidate = match.group(secret_pattern.value_group)
                    if not _looks_like_secret(candidate):
                        continue

                line_number = _line_number(text, match.start())
                key = (snapshot_file.path, secret_pattern.name, line_number)
                if key in seen:
                    continue
                seen.add(key)

                confidence = secret_pattern.confidence
                if any(part in lowered_path for part in LOW_SIGNAL_PATH_PARTS):
                    confidence = round(confidence * 0.7, 2)

                drafts.append(
                    _draft_for_match(
                        file_path=snapshot_file.path,
                        line_number=line_number,
                        line=_line_text(text, match.start()),
                        secret_pattern=secret_pattern,
                        confidence=confidence,
                    )
                )

                if len(drafts) >= limit:
                    return drafts

    return drafts


class SecretScannerAdapter:
    def scan(
        self,
        inventory: Inventory,
        reader: TextReader,
        *,
        limit: int,
    ) -> list[FindingDraft]:
        return scan_secrets(inventory, reader, limit=limit)
