"""Mapping helpers shared by dimension agents."""

import re

RULE_ID_MAX_LENGTH = 64
SLUG_SEPARATORS = re.compile(r"[^a-z0-9]+")


def normalize_rule_id(value: str | None) -> str | None:
    if not value:
        return None
    slug = SLUG_SEPARATORS.sub("-", value.strip().lower()).strip("-")
    if not slug:
        return None
    return slug[:RULE_ID_MAX_LENGTH]
