from __future__ import annotations

from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup

from app.database.models import Attempt, Question, Test, User
from app.keyboards.common import btn, list_kb, markup
from app.services import catalog
from app.services.catalog import SubjectCard, TestCard
from app.utils.i18n import t
from app.utils.text import truncate


def admin_panel_kb(lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [
                btn(t("ad.btn_stats", lang), "ad:stats"),
                btn(t("ad.btn_users", lang), "ad:users:0"),
            ],
            [
                btn(t("ad.btn_subjects", lang), "ad:subs:0"),
                btn(t("ad.btn_categories", lang), "ad:cats:0"),
            ],
            [
                btn(t("ad.btn_tests", lang), "ad:tests:0"),
                btn(t("ad.btn_questions", lang), "ad:qs:0"),
            ],
            [
                btn(t("ad.btn_import", lang), "ad:import:0"),
                btn(t("ad.btn_export", lang), "ad:export"),
            ],
            [btn(t("common.btn_menu", lang), "m:menu")],
        ]
    )


def admin_back_panel_kb(lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [
                btn(t("ad.btn_panel", lang), "ad:panel"),
                btn(t("common.btn_menu", lang), "m:menu"),
            ]
        ]
    )


def admin_confirm_kb(yes_data: str, no_data: str, lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [btn(t("ad.btn_delete_yes", lang), yes_data)],
            [btn(t("common.btn_no", lang), no_data)],
        ]
    )


def admin_subjects_kb(
    cards: list[SubjectCard], page: int, total: int, per_page: int, lang: str
) -> InlineKeyboardMarkup:
    items = [
        (
            t("ad.subjects_btn", lang, name=truncate(card.subject.name, 26), tests=card.tests_count),
            f"ad:subj:{card.subject.id}",
        )
        for card in cards
    ]
    return list_kb(
        items,
        page,
        total,
        per_page,
        "ad:subs:",
        lang,
        per_row=2,
        back_data="ad:panel",
        top_rows=[[btn(t("ad.btn_add_subject", lang), "ad:subj:add")]],
        menu=True,
    )


def admin_subject_detail_kb(subject_id: int, lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [
                btn(t("ad.btn_rename", lang), f"ad:subj:ren:{subject_id}"),
                btn(t("ad.btn_delete", lang), f"ad:subj:del:{subject_id}"),
            ],
            [
                btn(t("common.btn_back", lang), "ad:subs:0"),
                btn(t("common.btn_menu", lang), "m:menu"),
            ],
        ]
    )


def admin_categories_kb(
    cards: list[SubjectCard], page: int, total: int, per_page: int, lang: str
) -> InlineKeyboardMarkup:
    items = [
        (
            t("ad.categories_btn", lang, name=truncate(card.subject.name, 26), tests=card.tests_count),
            f"ad:cat:{card.subject.id}",
        )
        for card in cards
    ]
    return list_kb(
        items,
        page,
        total,
        per_page,
        "ad:cats:",
        lang,
        per_row=2,
        back_data="ad:panel",
        top_rows=[[btn(t("ad.btn_add_category", lang), "ad:cat:add")]],
        menu=True,
    )


def admin_category_detail_kb(category_id: int, lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [
                btn(t("ad.btn_rename", lang), f"ad:cat:ren:{category_id}"),
                btn(t("ad.btn_delete", lang), f"ad:cat:del:{category_id}"),
            ],
            [
                btn(t("common.btn_back", lang), "ad:cats:0"),
                btn(t("common.btn_menu", lang), "m:menu"),
            ],
        ]
    )


def test_status_label(test: Test, lang: str) -> str:
    status = catalog.test_status(test)
    key = {
        catalog.TEST_ACTIVE: "ad.test_status_active",
        catalog.TEST_INACTIVE: "ad.test_status_inactive",
        catalog.TEST_SCHEDULED: "ad.test_status_scheduled",
        catalog.TEST_ENDED: "ad.test_status_ended",
    }[status]
    return t(key, lang)


def admin_tests_kb(
    cards: list[TestCard], page: int, total: int, per_page: int, lang: str
) -> InlineKeyboardMarkup:
    items = [
        (
            t(
                "ad.tests_btn",
                lang,
                title=truncate(card.test.title, 28),
                status=test_status_label(card.test, lang),
            ),
            f"ad:test:{card.test.id}",
        )
        for card in cards
    ]
    return list_kb(
        items,
        page,
        total,
        per_page,
        "ad:tests:",
        lang,
        per_row=1,
        back_data="ad:panel",
        top_rows=[[btn(t("ad.btn_add_test", lang), "ad:test:add")]],
        menu=True,
    )


def admin_test_detail_kb(test_id: int, questions_count: int, lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [
                btn(t("ad.test_questions_btn", lang, count=questions_count), f"ad:testqs:{test_id}:0"),
                btn(t("ad.test_add_question_btn", lang), f"ad:qadd:{test_id}"),
            ],
            [
                btn(t("ad.test_edit_title_btn", lang), f"ad:te:title:{test_id}"),
                btn(t("ad.test_edit_time_btn", lang), f"ad:te:time:{test_id}"),
            ],
            [
                btn(t("ad.test_edit_from_btn", lang), f"ad:te:from:{test_id}"),
                btn(t("ad.test_edit_to_btn", lang), f"ad:te:to:{test_id}"),
            ],
            [
                btn(t("ad.test_edit_subject_btn", lang), f"ad:te:subj:{test_id}"),
                btn(t("ad.test_edit_category_btn", lang), f"ad:te:cat:{test_id}"),
            ],
            [btn(t("ad.test_toggle_btn", lang), f"ad:te:toggle:{test_id}")],
            [btn(t("ad.test_delete_btn", lang), f"ad:te:del:{test_id}")],
            [
                btn(t("ad.test_back_btn", lang), "ad:tests:0"),
                btn(t("common.btn_menu", lang), "m:menu"),
            ],
        ]
    )


def admin_choice_subjects_kb(
    cards: list[SubjectCard],
    page: int,
    total: int,
    per_page: int,
    lang: str,
    *,
    mode: str,
) -> InlineKeyboardMarkup:
    item_prefix = "tc:subj" if mode == "new" else "te:subj"
    nav_prefix = "tc:subjpage:" if mode == "new" else "te:subjpage:"
    items = [(card.subject.name, f"{item_prefix}:{card.subject.id}") for card in cards]
    return list_kb(
        items,
        page,
        total,
        per_page,
        nav_prefix,
        lang,
        per_row=2,
        menu=False,
        extra_rows=[[btn(t("common.btn_cancel", lang), "x:cancel")]],
    )


def admin_choice_categories_kb(
    cards: list[SubjectCard],
    page: int,
    total: int,
    per_page: int,
    lang: str,
    *,
    mode: str,
) -> InlineKeyboardMarkup:
    item_prefix = "tc:cat" if mode == "new" else "te:cat"
    nav_prefix = "tc:catpage:" if mode == "new" else "te:catpage:"
    items = [(card.subject.name, f"{item_prefix}:{card.subject.id}") for card in cards]
    return list_kb(
        items,
        page,
        total,
        per_page,
        nav_prefix,
        lang,
        per_row=2,
        menu=False,
        extra_rows=[[btn(t("common.btn_cancel", lang), "x:cancel")]],
    )


def admin_skip_kb(lang: str, skip_data: str, skip_label_key: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [btn(t(skip_label_key, lang), skip_data)],
            [btn(t("common.btn_cancel", lang), "x:cancel")],
        ]
    )


def admin_questions_kb(
    questions: list[Question],
    test_id: int,
    page: int,
    total: int,
    per_page: int,
    lang: str,
) -> InlineKeyboardMarkup:
    items = [
        (
            t(
                "ad.questions_btn",
                lang,
                num=question.position + 1,
                text=truncate(question.text, 42),
            ),
            f"ad:q:{question.id}:{page}",
        )
        for question in questions
    ]
    return list_kb(
        items,
        page,
        total,
        per_page,
        f"ad:testqs:{test_id}:",
        lang,
        per_row=1,
        back_data=f"ad:test:{test_id}",
        top_rows=[[btn(t("ad.test_add_question_btn", lang), f"ad:qadd:{test_id}")]],
        menu=True,
    )


def admin_question_detail_kb(question: Question, page: int, lang: str) -> InlineKeyboardMarkup:
    qid = question.id
    return markup(
        [
            [
                btn(t("ad.btn_q_edit_text", lang), f"qe:text:{qid}:{page}"),
                btn(t("ad.btn_q_correct", lang), f"qe:correct:{qid}:{page}"),
            ],
            [
                btn(t("ad.btn_q_edit_option", lang, key=key), f"qe:opt:{qid}:{key}:{page}")
                for key in ("A", "B", "C", "D")
            ],
            [
                btn(t("ad.btn_q_explanation", lang), f"qe:expl:{qid}:{page}"),
                btn(t("ad.btn_q_delete", lang), f"qe:del:{qid}:{page}"),
            ],
            [
                btn(t("ad.btn_q_back", lang), f"ad:testqs:{question.test_id}:{page}"),
                btn(t("common.btn_menu", lang), "m:menu"),
            ],
        ]
    )


def admin_q_type_kb(lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [btn(t("ad.q_type_single", lang), "qc:type:single")],
            [btn(t("ad.q_type_multi", lang), "qc:type:multi")],
            [btn(t("common.btn_cancel", lang), "x:cancel")],
        ]
    )


def admin_q_correct_select_kb(
    options: list[dict],
    selected: list[str] | list[int],
    lang: str,
    *,
    opt_prefix: str,
    confirm_data: str,
    toggle_data: str | None = None,
    toggle_label: str | None = None,
    show_cancel: bool = True,
) -> InlineKeyboardMarkup:
    selected_set = {str(key) for key in selected}
    rows: list[list[InlineKeyboardButton]] = []
    for option in options:
        key = str(option.get("key"))
        text = str(option.get("text", ""))
        mark = "✅ " if key in selected_set else ""
        rows.append(
            [
                btn(
                    f"{mark}{key}. {truncate(text, 32)}",
                    f"{opt_prefix}:{key}",
                )
            ]
        )
    if toggle_data:
        rows.append([btn(toggle_label or t("ad.q_edit_type_toggle", lang), toggle_data)])
    rows.append([btn(t("ad.btn_q_mark_done", lang), confirm_data)])
    if show_cancel:
        rows.append([btn(t("common.btn_cancel", lang), "x:cancel")])
    return markup(rows)


def admin_q_expl_kb(lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [btn(t("ad.btn_q_skip_expl", lang), "qc:skipexpl")],
            [btn(t("common.btn_cancel", lang), "x:cancel")],
        ]
    )


def admin_import_tests_kb(
    cards: list[TestCard], page: int, total: int, per_page: int, lang: str
) -> InlineKeyboardMarkup:
    items = [
        (
            t("ad.import_test_btn", lang, title=truncate(card.test.title, 28), count=card.questions_count),
            f"ad:imp:{card.test.id}",
        )
        for card in cards
    ]
    return list_kb(
        items,
        page,
        total,
        per_page,
        "ad:import:",
        lang,
        per_row=1,
        back_data="ad:panel",
        menu=True,
    )


def admin_import_confirm_kb(token: str, lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [btn(t("ad.import_btn_confirm", lang), f"ad:impy:{token}")],
            [btn(t("common.btn_cancel", lang), "x:cancel")],
        ]
    )


def admin_users_kb(
    users: list[User], page: int, total: int, per_page: int, lang: str
) -> InlineKeyboardMarkup:
    items = [
        (
            t(
                "ad.users_btn",
                lang,
                name=truncate(user.full_name, 24),
                id=user.id,
                blocked=t("ad.user_blocked_flag", lang) if user.is_blocked else "",
            ),
            f"ad:user:{user.id}:{page}",
        )
        for user in users
    ]
    return list_kb(
        items,
        page,
        total,
        per_page,
        "ad:users:",
        lang,
        per_row=1,
        back_data="ad:panel",
        menu=True,
        top_rows=[[btn(t("ad.user_search_btn", lang), "ad:usearch")]],
    )


def admin_user_search_prompt_kb(lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [btn(t("ad.users_back", lang), "ad:users:0")],
            [btn(t("common.btn_cancel", lang), "x:cancel")],
        ]
    )


def admin_user_search_results_kb(users: list[User], lang: str) -> InlineKeyboardMarkup:
    rows = [
        [
            btn(
                t(
                    "ad.users_btn",
                    lang,
                    name=truncate(user.full_name, 24),
                    id=user.id,
                    blocked=t("ad.user_blocked_flag", lang) if user.is_blocked else "",
                ),
                f"ad:user:{user.id}:0",
            )
        ]
        for user in users
    ]
    rows.append([btn(t("ad.user_search_btn", lang), "ad:usearch")])
    rows.append([btn(t("ad.users_back", lang), "ad:users:0")])
    rows.append([btn(t("common.btn_menu", lang), "m:menu")])
    return markup(rows)


def admin_user_detail_kb(user: User, page: int, lang: str) -> InlineKeyboardMarkup:
    action = (
        btn(t("ad.btn_user_unblock", lang), f"ad:ublk:{user.id}:{page}")
        if user.is_blocked
        else btn(t("ad.btn_user_block", lang), f"ad:ublk:{user.id}:{page}")
    )
    return markup(
        [
            [action],
            [
                btn(t("ad.users_back", lang), f"ad:users:{page}"),
                btn(t("common.btn_menu", lang), "m:menu"),
            ],
        ]
    )


def admin_export_kb(lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [
                btn(t("ad.export_xlsx", lang), "ad:exp:xlsx"),
                btn(t("ad.export_csv", lang), "ad:exp:csv"),
            ],
            [
                btn(t("ad.btn_panel", lang), "ad:panel"),
                btn(t("common.btn_menu", lang), "m:menu"),
            ],
        ]
    )
