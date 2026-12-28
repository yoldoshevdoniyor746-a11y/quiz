from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup

from app.database.models import Attempt
from app.keyboards.common import btn, list_kb, markup
from app.keyboards.tests import result_kb
from app.utils.i18n import t
from app.utils.text import truncate


def results_summary_kb(recent: list[Attempt], lang: str) -> InlineKeyboardMarkup:
    if not recent:
        return markup(
            [
                [btn(t("results.empty_btn", lang), "m:test")],
                [btn(t("common.btn_menu", lang), "m:menu")],
            ]
        )
    rows = []
    for attempt in recent:
        label = t(
            "results.recent_btn",
            lang,
            id=attempt.id,
            title=truncate(attempt.test_title, 24),
            percentage=_fmt_pct(attempt.percentage),
        )
        rows.append([btn(label, f"r:{attempt.id}")])
    rows.append(
        [
            btn(t("results.btn_history", lang), "h:0"),
            btn(t("common.btn_menu", lang), "m:menu"),
        ]
    )
    return markup(rows)


def history_kb(
    attempts: list[Attempt], lang: str, page: int, total: int, per_page: int
) -> InlineKeyboardMarkup:
    items = [
        (
            t(
                "history.btn",
                lang,
                id=attempt.id,
                title=truncate(attempt.test_title, 22),
                percentage=_fmt_pct(attempt.percentage),
            ),
            f"r:{attempt.id}",
        )
        for attempt in attempts
    ]
    return list_kb(
        items,
        page,
        total,
        per_page,
        "h:",
        lang,
        per_row=1,
        back_data="m:results",
        back_label=t("common.btn_back", lang),
        menu=True,
    )


def result_view_kb(attempt_id: int, lang: str) -> InlineKeyboardMarkup:
    return result_kb(attempt_id, lang)


def _fmt_pct(value: float | None) -> str:
    number = round(float(value or 0.0), 1)
    if abs(number - round(number)) < 1e-9:
        return str(int(round(number)))
    return f"{number:.1f}"
