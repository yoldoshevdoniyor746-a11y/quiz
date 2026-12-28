from __future__ import annotations

import math

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.utils.i18n import LANGUAGE_LABELS, LANGUAGES, t


def btn(text: str, data: str) -> InlineKeyboardButton:
    return InlineKeyboardButton(text=text, callback_data=data)


def markup(rows: list[list[InlineKeyboardButton]]) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup(inline_keyboard=rows)


def page_count(total: int, per_page: int) -> int:
    return max(1, math.ceil(total / per_page)) if total > 0 else 1


def clamp_page(page: int, total: int, per_page: int) -> tuple[int, int]:
    pages = page_count(total, per_page)
    return max(0, min(page, pages - 1)), pages


def language_kb(
    prefix: str,
    lang: str,
    *,
    active_code: str | None = None,
    back_data: str | None = None,
    back_label: str | None = None,
) -> InlineKeyboardMarkup:
    buttons = []
    for code in LANGUAGES:
        label = LANGUAGE_LABELS[code]
        if code == active_code:
            label = f"✅ {label}"
        buttons.append(btn(label, f"{prefix}:{code}"))
    rows = [buttons[:2], buttons[2:]]
    if back_data:
        rows.append([btn(back_label or t("common.btn_back", lang), back_data)])
    return markup(rows)


def main_menu_kb(lang: str, is_admin: bool, has_active: bool = False) -> InlineKeyboardMarkup:
    rows = []
    if has_active:
        rows.append([btn(t("menu.btn_resume", lang), "att:open")])
    rows += [
        [btn(t("menu.btn_test", lang), "m:test")],
        [
            btn(t("menu.btn_subjects", lang), "m:subjects"),
            btn(t("menu.btn_results", lang), "m:results"),
        ],
        [
            btn(t("menu.btn_rating", lang), "m:rating"),
            btn(t("menu.btn_history", lang), "m:history"),
        ],
        [
            btn(t("menu.btn_profile", lang), "m:profile"),
            btn(t("menu.btn_settings", lang), "m:settings"),
        ],
    ]
    if is_admin:
        rows.append([btn(t("menu.btn_admin", lang), "m:admin")])
    return markup(rows)


def cancel_kb(lang: str) -> InlineKeyboardMarkup:
    return markup([[btn(t("common.btn_cancel", lang), "x:cancel")]])


def back_to_menu_kb(lang: str, back_data: str = "m:menu", back_label: str | None = None) -> InlineKeyboardMarkup:
    rows = []
    if back_data != "m:menu":
        rows.append([btn(back_label or t("common.btn_back", lang), back_data), btn(t("common.btn_menu", lang), "m:menu")])
    else:
        rows.append([btn(back_label or t("common.btn_menu", lang), "m:menu")])
    return markup(rows)


def list_kb(
    items: list[tuple[str, str]],
    page: int,
    total: int,
    per_page: int,
    nav_prefix: str,
    lang: str,
    *,
    back_data: str | None = None,
    back_label: str | None = None,
    per_row: int = 2,
    menu: bool = True,
    extra_rows: list[list[InlineKeyboardButton]] | None = None,
    top_rows: list[list[InlineKeyboardButton]] | None = None,
) -> InlineKeyboardMarkup:
    rows: list[list[InlineKeyboardButton]] = []
    if top_rows:
        rows.extend(top_rows)
    for index in range(0, len(items), per_row):
        chunk = items[index : index + per_row]
        rows.append([btn(label, data) for label, data in chunk])
    pages = page_count(total, per_page)
    nav: list[InlineKeyboardButton] = []
    if page > 0:
        nav.append(btn(t("common.btn_prev", lang), f"{nav_prefix}{page - 1}"))
    if page + 1 < pages:
        nav.append(btn(t("common.btn_next", lang), f"{nav_prefix}{page + 1}"))
    if nav:
        rows.append(nav)
    if extra_rows:
        rows.extend(extra_rows)
    bottom: list[InlineKeyboardButton] = []
    if back_data:
        bottom.append(btn(back_label or t("common.btn_back", lang), back_data))
    if menu:
        bottom.append(btn(t("common.btn_menu", lang), "m:menu"))
    if bottom:
        rows.append(bottom)
    return markup(rows)
