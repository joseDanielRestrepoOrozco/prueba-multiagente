import re
from dataclasses import dataclass

from audit_agent.domain.enums import Severity


@dataclass(frozen=True, slots=True)
class SecretPattern:
    name: str
    pattern: re.Pattern[str]
    severity: Severity
    confidence: float
    title: str
    impact: str
    remediation: str
    value_group: int = 0


SECRET_PATTERNS: tuple[SecretPattern, ...] = (
    SecretPattern(
        name="private_key",
        pattern=re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |PGP )?PRIVATE KEY-----"),
        severity=Severity.critical,
        confidence=0.99,
        title="Private key committed to the repository",
        impact=(
            "Anyone with repository access can use this private key to "
            "impersonate the service or decrypt protected data."
        ),
        remediation=(
            "Remove the key from the code and Git history, rotate it "
            "immediately, and store it in a secret manager."
        ),
    ),
    SecretPattern(
        name="aws_access_key",
        pattern=re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
        severity=Severity.critical,
        confidence=0.95,
        title="AWS access key committed to the repository",
        impact=(
            "The key may allow access to AWS resources with the permissions "
            "of the associated identity."
        ),
        remediation=(
            "Disable and rotate the key in AWS IAM, remove it from the "
            "repository and its history, and use short-lived credentials."
        ),
    ),
    SecretPattern(
        name="github_token",
        pattern=re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})\b"),
        severity=Severity.high,
        confidence=0.92,
        title="GitHub token committed to the repository",
        impact=(
            "The token may allow reading or modifying repositories and "
            "GitHub resources according to its scopes."
        ),
        remediation=(
            "Revoke the token in GitHub settings, remove it from the code "
            "and history, and use the shortest possible expiry."
        ),
    ),
    SecretPattern(
        name="google_api_key",
        pattern=re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b"),
        severity=Severity.high,
        confidence=0.88,
        title="Google API key committed to the repository",
        impact=(
            "The key may allow billable API usage or access to Google Cloud "
            "resources depending on its restrictions."
        ),
        remediation=(
            "Restrict or rotate the key in Google Cloud Console, remove it "
            "from the repository, and load it from a secret manager."
        ),
    ),
    SecretPattern(
        name="slack_token",
        pattern=re.compile(r"\bxox[baprs]-[0-9A-Za-z-]{10,}\b"),
        severity=Severity.high,
        confidence=0.9,
        title="Slack token committed to the repository",
        impact="The token may allow reading messages or posting as the bot.",
        remediation=(
            "Revoke the token in the Slack app configuration, remove it from "
            "the repository, and rotate it."
        ),
    ),
    SecretPattern(
        name="stripe_secret",
        pattern=re.compile(r"\bsk_live_[0-9A-Za-z]{20,}\b"),
        severity=Severity.critical,
        confidence=0.97,
        title="Stripe live secret key committed to the repository",
        impact=("The key may allow charging customers, issuing refunds, or reading payment data."),
        remediation=(
            "Roll the key in the Stripe dashboard, remove it from the code "
            "and history, and restrict who can read it."
        ),
    ),
    SecretPattern(
        name="generic_credential",
        pattern=re.compile(
            r"(?i)\b(password|passwd|pwd|secret|api[_-]?key|apikey|"
            r"access[_-]?token|auth[_-]?token)\b"
            r"\s*[:=]\s*['\"]([^'\"]{8,})['\"]"
        ),
        severity=Severity.medium,
        confidence=0.62,
        title="Hardcoded credential in source",
        impact=(
            "Anyone with repository access may be able to reuse the "
            "credential against the connected service."
        ),
        remediation=(
            "Move the value to an environment variable or secret manager, "
            "remove it from the code and history, and rotate it."
        ),
        value_group=2,
    ),
)


def mask_secret(value: str) -> str:
    if len(value) <= 8:
        return "*" * len(value)
    return f"{value[:4]}{'*' * max(4, len(value) - 6)}{value[-2:]}"


def _redact_match(match: re.Match[str], secret_pattern: SecretPattern) -> str:
    if secret_pattern.value_group:
        raw_value = match.group(secret_pattern.value_group)
        return match.group(0).replace(raw_value, mask_secret(raw_value), 1)
    return f"[REDACTED:{secret_pattern.name}]"


def redact_secrets(text: str) -> str:
    for secret_pattern in SECRET_PATTERNS:
        text = secret_pattern.pattern.sub(
            lambda match, sp=secret_pattern: _redact_match(match, sp),
            text,
        )
    return text


class SecretRedactorAdapter:
    def redact(self, text: str) -> str:
        return redact_secrets(text)
