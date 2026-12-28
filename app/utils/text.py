from __future__ import annotations

import html
import re
import unicodedata

_SPACE_RE = re.compile(r"\s+")
_NAME_ALLOWED_EXTRA = {"'", "‘", "’", "`", "-", ".", " "}


def esc(value: object) -> str:
    """Escape dynamic text for Telegram HTML parse mode."""
    return html.escape(str(value), quote=False)


def one_line(value: str) -> str:
    return _SPACE_RE.sub(" ", value).strip()


def truncate(value: str, limit: int) -> str:
    value = one_line(value)
    if len(value) <= limit:
        return value
    if limit <= 1:
        return value[:limit]
    return value[: limit - 1].rstrip() + "…"


def clean_name(raw: str) -> str | None:
    """Normalize and validate a first/last name. Returns None when invalid."""
    value = one_line(raw)
    if not (2 <= len(value) <= 50):
        return None
    if not any(unicodedata.category(ch).startswith("L") for ch in value):
        return None
    for ch in value:
        if ch in _NAME_ALLOWED_EXTRA:
            continue
        category = unicodedata.category(ch)
        if category.startswith("L"):
            continue
        return None
    return value


def clean_single_line(raw: str, min_len: int, max_len: int) -> str | None:
    value = one_line(raw)
    if not (min_len <= len(value) <= max_len):
        return None
    return value


def clean_multiline(raw: str, min_len: int, max_len: int) -> str | None:
    value = raw.replace("\r\n", "\n").replace("\r", "\n").strip()
    value = re.sub(r"\n{3,}", "\n\n", value)
    if not (min_len <= len(value) <= max_len):
        return None
    return value


def normalize_correct_letters(raw: str) -> list[str]:
    """Parse answer key strings like ``A``, ``AC``, ``A,C``, ``A; C`` into keys."""
    letters: list[str] = []
    for ch in raw.upper():
        if ch.isalpha():
            if ch not in "ABCD":
                raise ValueError(f"invalid option letter: {ch}")
            if ch not in letters:
                letters.append(ch)
        elif ch in {",", ";", "/", "|", "+", " "}:
            continue
        else:
            raise ValueError(f"invalid character in answer key: {ch}")
    if not letters:
        raise ValueError("answer key is empty")
    return letters
