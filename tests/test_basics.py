from __future__ import annotations

import ast
import json
import string
from pathlib import Path

from app.config.settings import Settings, normalize_database_url
from app.utils.i18n import LANGUAGES, has_key, locale_keys, normalize_lang, t
from app.utils.text import (
    clean_multiline,
    clean_name,
    clean_single_line,
    esc,
    normalize_correct_letters,
    truncate,
)
from app.utils.time import (
    format_countdown,
    parse_user_datetime,
    split_duration,
)

ROOT = Path(__file__).resolve().parent.parent
LOCALES = ROOT / "app" / "locales"


def load_locale(lang: str) -> dict[str, str]:
    return json.loads((LOCALES / f"{lang}.json").read_text(encoding="utf-8"))


def placeholder_fields(template: str) -> set[str]:
    return {name for _, name, _, _ in string.Formatter().parse(template) if name}


def test_normalize_database_url_variants():
    assert (
        normalize_database_url("postgres://user:pass@host:5432/db")
        == "postgresql+asyncpg://user:pass@host:5432/db"
    )
    converted = normalize_database_url(
        "postgresql://user:pass@host/db?sslmode=require&channel_binding=require&prepared_statement_cache_size=0"
    )
    assert converted.startswith("postgresql+asyncpg://user:pass@host/db?")
    assert "ssl=require" in converted
    assert "channel_binding" not in converted
    assert "prepared_statement_cache_size=0" in converted
    verify = normalize_database_url("postgresql://u:p@h/db?sslmode=verify-full")
    assert "ssl=verify-full" in verify
    sqlite = "sqlite+aiosqlite:///tmp/test.db"
    assert normalize_database_url(sqlite) == sqlite


def test_settings_parsing():
    settings = Settings(
        _env_file=None,
        admin_ids="111, 222; bad,333",
        default_language="xx",
        timezone="Not/AZone",
        database_url="sqlite+aiosqlite:///:memory:",
    )
    assert settings.admin_id_set == {111, 222, 333}
    assert settings.is_admin(222)
    assert not settings.is_admin(444)
    assert not settings.is_admin(None)
    assert settings.default_lang == "uz"
    assert settings.tz.__class__.__name__ == "timezone"
    assert settings.is_sqlite


def test_time_and_text_helpers():
    assert format_countdown(0) == "00:00"
    assert format_countdown(61) == "01:01"
    assert format_countdown(3661) == "1:01:01"
    assert split_duration(125) == (2, 5)
    assert split_duration(None) == (0, 0)

    tz = Settings(_env_file=None).tz
    parsed = parse_user_datetime("2026-01-02 03:04", tz)
    assert parsed.tzinfo is not None
    assert parse_user_datetime("02.01.2026 03:04", tz) == parsed
    assert parse_user_datetime("2026-01-02", tz).astimezone(tz).hour == 23

    assert clean_name("  Ali   Valiyev ") == "Ali Valiyev"
    assert clean_name("123 !!") is None
    assert clean_single_line("  a  b ", 1, 20) == "a b"
    assert clean_single_line("x", 2, 20) is None
    assert clean_multiline("line1\n\n\n\nline2", 2, 100) == "line1\n\nline2"
    assert normalize_correct_letters(" b, a ") == ["B", "A"]
    assert normalize_correct_letters("ac") == ["A", "C"]
    assert truncate("abcdefgh", 5).endswith("…")
    assert esc("<b>&") == "&lt;b&gt;&amp;"


def test_normalize_correct_letters_rejects_invalid():
    for value in ("", "E", "A,E", "1", "A5"):
        try:
            normalize_correct_letters(value)
        except ValueError:
            continue
        raise AssertionError(f"{value!r} must be rejected")


def test_locales_have_same_keys_and_placeholders():
    base = load_locale("uz")
    assert base
    for lang in LANGUAGES:
        data = load_locale(lang)
        assert set(data) == set(base), f"key mismatch in {lang}"
        for key, value in data.items():
            assert isinstance(value, str) and value.strip(), f"empty value {lang}:{key}"
        for key, template in base.items():
            assert placeholder_fields(data[key]) == placeholder_fields(template), (
                f"placeholder mismatch {lang}:{key}"
            )


def test_all_literal_keys_used_in_code_exist():
    used: dict[str, set[str]] = {}
    for path in (ROOT / "app").rglob("*.py"):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "t"
                and node.args
                and isinstance(node.args[0], ast.Constant)
                and isinstance(node.args[0].value, str)
            ):
                used.setdefault(node.args[0].value, set()).add(str(path))
    keys = locale_keys("uz")
    missing = sorted(key for key in used if key not in keys)
    assert missing == []


def test_dynamic_locale_keys_exist():
    import_issue_codes = (
        "correct",
        "empty_file",
        "explanation",
        "missing_columns",
        "option",
        "question",
        "too_large",
        "too_many_rows",
        "unreadable",
        "unsupported_type",
    )
    for code in import_issue_codes:
        assert has_key(f"ad.import_err.{code}", "uz")
    for key in (
        "rating.subtitle_all",
        "rating.subtitle_week",
        "result.title",
        "result.title_timeout",
        "ad.qtype_single",
        "ad.qtype_multiple",
        "flow.hint_single",
        "flow.hint_multi",
        "ad.test_status_active",
        "ad.test_status_inactive",
        "ad.test_status_scheduled",
        "ad.test_status_ended",
    ):
        assert has_key(key, "uz"), key


def test_translation_formatting_and_keyword_collision():
    assert t("ad.option_line", "uz", key="A", text="2") == "A) 2"
    assert t("common.page", "uz", page=1, pages=2) == "Sahifa 1/2"
    assert normalize_lang("en") == "en"
    assert normalize_lang("de") == "uz"
    assert t("missing.key") == "missing.key"
    # Missing format arguments should not raise.
    assert "{page}" in t("common.page", "uz")
