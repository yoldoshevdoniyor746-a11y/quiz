from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup

from app.database.models import Attempt, AttemptItem
from app.keyboards.common import btn, list_kb, markup
from app.services.catalog import SubjectCard, TestCard
from app.utils.i18n import t
from app.utils.text import truncate


def subjects_kb(
    cards: list[SubjectCard], page: int, total: int, per_page: int, lang: str
) -> InlineKeyboardMarkup:
    items = [
        (
            t("subjects.btn", lang, name=card.subject.name, count=card.tests_count),
            f"t:sub:{card.subject.id}:0",
        )
        for card in cards
    ]
    return list_kb(items, page, total, per_page, "slist:", lang, per_row=2, menu=True)


def tests_list_kb(
    cards: list[TestCard],
    page: int,
    total: int,
    per_page: int,
    lang: str,
    subject_id: int | None = None,
) -> InlineKeyboardMarkup:
    items = [
        (
            t(
                "tests.btn",
                lang,
                title=truncate(card.test.title, 26),
                count=card.questions_count,
                minutes=card.test.time_limit_seconds // 60,
            ),
            f"t:view:{card.test.id}:{page}:{subject_id or 0}",
        )
        for card in cards
    ]
    if subject_id is None:
        return list_kb(items, page, total, per_page, "t:list:", lang, per_row=1, menu=True)
    return list_kb(
        items,
        page,
        total,
        per_page,
        f"t:sub:{subject_id}:",
        lang,
        per_row=1,
        back_data="slist:0",
        back_label=t("tests.back_to_subjects", lang),
        menu=True,
    )


def test_detail_kb(
    test_id: int,
    page: int,
    subject_id: int | None,
    lang: str,
    *,
    can_start: bool,
) -> InlineKeyboardMarkup:
    rows = []
    if can_start:
        rows.append([btn(t("tests.btn_start", lang), f"t:start:{test_id}")])
    back_data = f"t:sub:{subject_id}:{page}" if subject_id else f"t:list:{page}"
    rows.append(
        [
            btn(t("tests.back_to_list", lang), back_data),
            btn(t("common.btn_menu", lang), "m:menu"),
        ]
    )
    return markup(rows)


def active_attempt_kb(attempt_id: int, lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [btn(t("tests.btn_resume", lang), "att:open")],
            [btn(t("tests.btn_finish_active", lang), f"f:{attempt_id}")],
            [btn(t("common.btn_menu", lang), "m:menu")],
        ]
    )


def question_kb(attempt: Attempt, item: AttemptItem, lang: str) -> InlineKeyboardMarkup:
    selected = set(item.selected or [])
    rows = []
    for option in item.options or []:
        key = str(option.get("key"))
        text = str(option.get("text", ""))
        label = f"{'✅ ' if key in selected else ''}{key}. {truncate(text, 45)}"
        rows.append([btn(label, f"a:{attempt.id}:{item.id}:{key}")])

    total = max(1, attempt.total_questions)
    index = item.position
    nav = []
    if index > 0:
        nav.append(btn(t("flow.btn_prev", lang), f"n:{attempt.id}:-1"))
    if index < total - 1:
        nav.append(btn(t("flow.btn_next", lang), f"n:{attempt.id}:1"))
    else:
        nav.append(btn(t("flow.btn_finish", lang), f"f:{attempt.id}"))
    rows.append(nav)
    if index < total - 1:
        rows.append([btn(t("flow.btn_early_finish", lang), f"f:{attempt.id}")])
    return markup(rows)


def confirm_finish_kb(attempt_id: int, lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [btn(t("flow.btn_confirm_finish", lang), f"fy:{attempt_id}")],
            [btn(t("flow.btn_continue", lang), f"n:{attempt_id}:0")],
        ]
    )


def result_kb(attempt_id: int, lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [btn(t("result.btn_analysis", lang), f"ra:{attempt_id}:0")],
            [
                btn(t("result.btn_history", lang), "h:0"),
                btn(t("common.btn_menu", lang), "m:menu"),
            ],
        ]
    )


def analysis_kb(attempt_id: int, index: int, total: int, lang: str) -> InlineKeyboardMarkup:
    rows = []
    nav = []
    if index > 0:
        nav.append(btn(t("flow.btn_analysis_prev", lang), f"ra:{attempt_id}:{index - 1}"))
    if index < total - 1:
        nav.append(btn(t("flow.btn_analysis_next", lang), f"ra:{attempt_id}:{index + 1}"))
    if nav:
        rows.append(nav)
    rows.append([btn(t("flow.btn_analysis_back", lang), f"r:{attempt_id}")])
    rows.append([btn(t("common.btn_menu", lang), "m:menu")])
    return markup(rows)
