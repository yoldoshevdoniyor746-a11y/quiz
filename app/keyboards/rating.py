from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup

from app.keyboards.common import btn, list_kb, markup
from app.services.catalog import SubjectCard
from app.utils.i18n import t


def _tabs_rows(lang: str, active: str, scope: int) -> list[list]:
    rows = [
        [
            btn(("• " if active == "all" else "") + t("rating.tab_all", lang), f"rt:all:{scope}:0"),
            btn(("• " if active == "week" else "") + t("rating.tab_week", lang), f"rt:week:{scope}:0"),
        ],
        [
            btn(("• " if active == "best" else "") + t("rating.tab_best", lang), "rt:best:0"),
            btn(("• " if active == "subjects" else "") + t("rating.tab_subjects", lang), "rt:subs:0"),
        ],
    ]
    return rows


def rating_view_kb(
    kind: str,
    scope: int,
    page: int,
    subject_id: int | None,
    lang: str,
    *,
    has_prev: bool,
    has_next: bool,
) -> InlineKeyboardMarkup:
    rows: list[list] = []
    nav = []
    if kind == "sub" and subject_id is not None:
        prev_cb = f"rt:sub:{subject_id}:{scope}:{page - 1}"
        next_cb = f"rt:sub:{subject_id}:{scope}:{page + 1}"
        scope_10 = f"rt:sub:{subject_id}:10:0"
        scope_100 = f"rt:sub:{subject_id}:100:0"
    elif kind == "best":
        prev_cb = f"rt:best:{page - 1}"
        next_cb = f"rt:best:{page + 1}"
        scope_10 = "rt:all:10:0"
        scope_100 = "rt:all:100:0"
    else:
        prev_cb = f"rt:{kind}:{scope}:{page - 1}"
        next_cb = f"rt:{kind}:{scope}:{page + 1}"
        scope_10 = f"rt:{kind}:10:0"
        scope_100 = f"rt:{kind}:100:0"

    if kind in {"all", "week", "sub"}:
        scope_row = [
            btn(("• " if scope == 10 else "") + t("rating.scope_10", lang), scope_10),
            btn(("• " if scope == 100 else "") + t("rating.scope_100", lang), scope_100),
        ]
        rows.append(scope_row)
    nav_row = []
    if has_prev:
        nav_row.append(btn(t("common.btn_prev", lang), prev_cb))
    if has_next:
        nav_row.append(btn(t("common.btn_next", lang), next_cb))
    if nav_row:
        rows.append(nav_row)
    tab_active = "subjects" if kind == "subs" else kind
    if kind == "sub":
        tab_active = "subjects"
    rows.extend(_tabs_rows(lang, tab_active, scope))
    rows.append([btn(t("common.btn_menu", lang), "m:menu")])
    return markup(rows)


def rating_subjects_kb(
    cards: list[SubjectCard], page: int, total: int, per_page: int, lang: str
) -> InlineKeyboardMarkup:
    items = [
        (
            t("subjects.btn", lang, name=card.subject.name, count=card.tests_count),
            f"rt:sub:{card.subject.id}:10:0",
        )
        for card in cards
    ]
    return list_kb(
        items,
        page,
        total,
        per_page,
        "rt:subs:",
        lang,
        per_row=2,
        extra_rows=_tabs_rows(lang, "subjects", 10),
        menu=True,
    )
