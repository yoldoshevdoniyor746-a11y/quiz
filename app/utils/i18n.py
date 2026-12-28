from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

LOCALES_DIR = Path(__file__).resolve().parent.parent / "locales"
DEFAULT_LANGUAGE = "uz"
LANGUAGES = ("uz", "ru", "en")
LANGUAGE_LABELS = {"uz": "🇺🇿 O'zbekcha", "ru": "🇷🇺 Русский", "en": "🇬🇧 English"}


@lru_cache(maxsize=8)
def _load_locale(lang: str) -> dict[str, str]:
    path = LOCALES_DIR / f"{lang}.json"
    with path.open("r", encoding="utf-8") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        raise ValueError(f"Locale {lang} must be a JSON object")
    return {str(k): str(v) for k, v in data.items()}


def reload_locales() -> None:
    _load_locale.cache_clear()


def normalize_lang(lang: str | None) -> str:
    if lang in LANGUAGES:
        return lang
    return DEFAULT_LANGUAGE


def locale_keys(lang: str) -> set[str]:
    return set(_load_locale(lang).keys())


def t(message_key: str, lang: str = DEFAULT_LANGUAGE, **kwargs: Any) -> str:
    lang = normalize_lang(lang)
    locale = _load_locale(lang)
    fallback = _load_locale(DEFAULT_LANGUAGE)
    template = locale.get(message_key)
    if template is None:
        template = fallback.get(message_key, message_key)
    if kwargs:
        try:
            return template.format(**kwargs)
        except (KeyError, IndexError, ValueError):
            return template
    return template


def has_key(key: str, lang: str = DEFAULT_LANGUAGE) -> bool:
    return key in _load_locale(normalize_lang(lang))
