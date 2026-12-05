"""Shared naming rules for user-created modes."""
from __future__ import annotations


def normalize_route_hint(raw: str) -> str:
    """Remove accidental leading ``to`` prefixes from a mode name."""
    value = str(raw or "").strip()
    while (
        len(value) > 2
        and value[:2].lower() == "to"
        and (not value[2].isascii() or value[2:4].lower() == "to")
    ):
        value = value[2:].strip()
    return value
