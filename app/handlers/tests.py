from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from app.cache import BaseCache
from app.config.settings import Settings
from app.database.models import Attempt, User
from app.keyboards.common import back_to_menu_kb, clamp_page, main_menu_kb
from app.keyboards.results import history_kb, results_summary_kb
from app.keyboards.tests import (
    active_attempt_kb,
    analysis_kb,
    confirm_finish_kb,
    result_kb,
    subjects_kb,
    test_detail_kb,
    tests_list_kb,
)
from app.middlewares.state import ClearStateMiddleware
from app.services import attempts as attempts_service
from app.services import catalog
from app.services import results as results_service
from app.utils.i18n import t
from app.utils.render import (
    fmt_pct,
    render_active_attempt,
    render_analysis_item,
    render_question,
    render_result_summary,
    render_test_detail,
)
from app.utils.text import esc
from app.utils.ui import edit_or_send, parse_int, safe_answer, split_callback

router = Router(name="tests")
router.callback_query.middleware(ClearStateMiddleware())
PER_PAGE = 8
PER_PAGE_SUBJECTS = 8
HISTORY_PER_PAGE = 5


async def _not_registered(callback: CallbackQuery, lang: str) -> None:
    await safe_answer(callback, t("common.not_registered", lang), show_alert=True)


async def _show_result(callback: CallbackQuery, attempt: Attempt, lang: str, tz) -> None:
    await edit_or_send(callback, render_result_summary(attempt, lang, tz), result_kb(attempt.id, lang))


async def _show_subjects(callback: CallbackQuery, session, lang: str, page: int) -> None:
    cards = [
        card
        for card in await catalog.list_subjects_with_counts(session, available_only=True)
        if card.tests_count > 0
    ]
    total = len(cards)
    page, pages = clamp_page(page, total, PER_PAGE_SUBJECTS)
    if total == 0:
        await edit_or_send(
            callback,
            t("subjects.title", lang) + "\n\n" + t("subjects.empty", lang),
            back_to_menu_kb(lang),
        )
        return
    start = page * PER_PAGE_SUBJECTS
    chunk = cards[start : start + PER_PAGE_SUBJECTS]
    text = t("subjects.title", lang) + "\n\n" + t("common.page", lang, page=page + 1, pages=pages)
    await edit_or_send(callback, text, subjects_kb(chunk, page, total, PER_PAGE_SUBJECTS, lang))


async def _show_tests(
    callback: CallbackQuery,
    session,
    lang: str,
    page: int,
    subject_id: int | None = None,
) -> None:
    page = max(0, page)
    cards, total = await catalog.list_available_tests(
        session, page=page, per_page=PER_PAGE, subject_id=subject_id
    )
    clamped, pages = clamp_page(page, total, PER_PAGE)
    if clamped != page:
        page = clamped
        cards, total = await catalog.list_available_tests(
            session, page=page, per_page=PER_PAGE, subject_id=subject_id
        )

    if subject_id is not None:
        subject = await catalog.get_subject(session, subject_id)
        title = esc(subject.name) if subject is not None else "—"
        header = t("subjects.tests_title", lang, name=title)
        back_data = "slist:0"
        back_label = t("tests.back_to_subjects", lang)
    else:
        header = t("tests.title", lang)
        back_data = "m:menu"
        back_label = None

    if total == 0:
        empty_key = "subjects.no_tests" if subject_id is not None else "tests.empty"
        kb = (
            back_to_menu_kb(lang, back_data="slist:0", back_label=t("tests.back_to_subjects", lang))
            if subject_id is not None
            else back_to_menu_kb(lang)
        )
        await edit_or_send(callback, header + "\n\n" + t(empty_key, lang), kb)
        return

    text = header + "\n\n" + t("common.page", lang, page=page + 1, pages=pages)
    await edit_or_send(
        callback,
        text,
        tests_list_kb(cards, page, total, PER_PAGE, lang, subject_id=subject_id),
    )


@router.callback_query(F.data == "m:test")
@router.callback_query(F.data.startswith("t:list:"))
async def menu_tests(
    callback: CallbackQuery, user: User | None, lang: str, session, state: FSMContext
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    await state.clear()
    parts = split_callback(callback.data)
    page = parse_int(parts[2], 0) if len(parts) > 2 else 0
    await safe_answer(callback)
    await _show_tests(callback, session, lang, page or 0)


@router.callback_query(F.data == "m:subjects")
@router.callback_query(F.data.startswith("slist:"))
async def menu_subjects(
    callback: CallbackQuery, user: User | None, lang: str, session, state: FSMContext
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    await state.clear()
    parts = split_callback(callback.data)
    page = parse_int(parts[1], 0) if len(parts) > 1 else 0
    await safe_answer(callback)
    await _show_subjects(callback, session, lang, page or 0)


@router.callback_query(F.data.startswith("t:sub:"))
async def subject_tests(callback: CallbackQuery, user: User | None, lang: str, session) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    parts = split_callback(callback.data)
    subject_id = parse_int(parts[2]) if len(parts) > 2 else None
    page = parse_int(parts[3], 0) if len(parts) > 3 else 0
    if subject_id is None:
        await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
        return
    await safe_answer(callback)
    await _show_tests(callback, session, lang, page or 0, subject_id=subject_id)


@router.callback_query(F.data.startswith("t:view:"))
async def view_test(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    parts = split_callback(callback.data or "")
    test_id = parse_int(parts[2]) if len(parts) > 2 else None
    page = parse_int(parts[3], 0) if len(parts) > 3 else 0
    subject_id = parse_int(parts[4], 0) if len(parts) > 4 else 0
    if test_id is None:
        await safe_answer(callback, t("tests.not_found", lang), show_alert=True)
        return
    test = await catalog.get_test(session, test_id)
    if test is None:
        await safe_answer(callback, t("tests.not_found", lang), show_alert=True)
        return
    questions_count = await catalog.count_questions(session, test_id)
    attempts_count = await catalog.count_user_attempts_for_test(session, user.id, test_id)
    text, can_start, _reason = render_test_detail(
        test, questions_count, attempts_count, lang, settings.tz
    )
    kb = test_detail_kb(test_id, page or 0, subject_id or None, lang, can_start=can_start)
    await safe_answer(callback)
    await edit_or_send(callback, text, kb)


@router.callback_query(F.data.startswith("t:start:"))
async def start_test(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session_factory,
    cache: BaseCache,
    settings: Settings,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    test_id = parse_int(split_callback(callback.data)[2])
    if test_id is None:
        await safe_answer(callback, t("tests.unavailable_alert", lang), show_alert=True)
        return
    outcome = await attempts_service.start_attempt(session_factory, cache, user, test_id)
    if outcome.status == "started" and outcome.attempt is not None:
        attempt = outcome.attempt
        item = attempts_service.item_at(attempt, attempt.current_index)
        if item is None:
            await safe_answer(callback, t("flow.not_found_alert", lang), show_alert=True)
            return
        await safe_answer(callback)
        text, kb = render_question(attempt, item, lang)
        await edit_or_send(callback, text, kb)
        return
    if outcome.status == "already_active" and outcome.attempt is not None:
        attempt = outcome.attempt
        await safe_answer(
            callback,
            t("tests.active_other", lang, title=esc(attempt.test_title)),
            show_alert=True,
        )
        await edit_or_send(
            callback,
            render_active_attempt(attempt, lang),
            active_attempt_kb(attempt.id, lang),
        )
        return
    alerts = {
        "not_found": "tests.unavailable_alert",
        "unavailable": "tests.unavailable_alert",
        "no_questions": "tests.no_questions_alert",
        "invalid": "tests.invalid_questions_alert",
        "busy": "common.action_unavailable",
    }
    key = alerts.get(outcome.status, "tests.unavailable_alert")
    await safe_answer(callback, t(key, lang), show_alert=True)


@router.callback_query(F.data == "att:open")
async def open_active_attempt(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    outcome = await attempts_service.resume_attempt(session, user.id)
    if outcome.status == "ok" and outcome.attempt is not None and outcome.item is not None:
        await safe_answer(callback)
        text, kb = render_question(outcome.attempt, outcome.item, lang)
        await edit_or_send(callback, text, kb)
        return
    if outcome.status == "expired" and outcome.attempt is not None:
        await safe_answer(callback, t("flow.time_up_alert", lang), show_alert=True)
        await _show_result(callback, outcome.attempt, lang, settings.tz)
        return
    await safe_answer(callback, t("flow.resume_none", lang), show_alert=True)
    active = await attempts_service.get_active_attempt(session, user.id)
    await edit_or_send(
        callback,
        t("flow.resume_none", lang),
        main_menu_kb(lang, settings.is_admin(user.telegram_id), has_active=active is not None),
    )


@router.callback_query(F.data.startswith("a:"))
async def answer_question(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    parts = split_callback(callback.data or "")
    if len(parts) < 4:
        await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
        return
    attempt_id = parse_int(parts[1])
    item_id = parse_int(parts[2])
    key = parts[3]
    if attempt_id is None or item_id is None:
        await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
        return
    outcome = await attempts_service.answer_option(session, user.id, attempt_id, item_id, key)
    if outcome.status == "ok" and outcome.attempt is not None and outcome.item is not None:
        await safe_answer(callback, t("flow.saved_toast", lang))
        text, kb = render_question(outcome.attempt, outcome.item, lang)
        await edit_or_send(callback, text, kb)
        return
    if outcome.status == "expired" and outcome.attempt is not None:
        await safe_answer(callback, t("flow.time_up_alert", lang), show_alert=True)
        await _show_result(callback, outcome.attempt, lang, settings.tz)
        return
    if outcome.status == "finished" and outcome.attempt is not None:
        await safe_answer(callback, t("flow.already_finished_alert", lang), show_alert=True)
        await _show_result(callback, outcome.attempt, lang, settings.tz)
        return
    alert_key = {
        "not_found": "flow.not_found_alert",
        "invalid_item": "flow.invalid_item_alert",
        "invalid_option": "flow.invalid_option_alert",
    }.get(outcome.status, "common.action_unavailable")
    await safe_answer(callback, t(alert_key, lang), show_alert=True)


@router.callback_query(F.data.startswith("n:"))
async def navigate_question(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    parts = split_callback(callback.data or "")
    attempt_id = parse_int(parts[1]) if len(parts) > 1 else None
    delta = parse_int(parts[2], 0) if len(parts) > 2 else 0
    if attempt_id is None or delta not in (-1, 0, 1):
        await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
        return
    outcome = await attempts_service.move_attempt(session, user.id, attempt_id, delta)
    if outcome.status == "ok" and outcome.attempt is not None and outcome.item is not None:
        await safe_answer(callback)
        text, kb = render_question(outcome.attempt, outcome.item, lang)
        await edit_or_send(callback, text, kb)
        return
    if outcome.status == "expired" and outcome.attempt is not None:
        await safe_answer(callback, t("flow.time_up_alert", lang), show_alert=True)
        await _show_result(callback, outcome.attempt, lang, settings.tz)
        return
    if outcome.status == "finished" and outcome.attempt is not None:
        await safe_answer(callback, t("flow.already_finished_alert", lang), show_alert=True)
        await _show_result(callback, outcome.attempt, lang, settings.tz)
        return
    alert_key = "flow.invalid_item_alert" if outcome.status == "invalid_item" else "flow.not_found_alert"
    await safe_answer(callback, t(alert_key, lang), show_alert=True)


@router.callback_query(F.data.startswith("f:"))
async def ask_finish_attempt(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    parts = split_callback(callback.data or "")
    attempt_id = parse_int(parts[1]) if len(parts) > 1 else None
    if attempt_id is None:
        await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
        return
    outcome = await attempts_service.peek_attempt(session, user.id, attempt_id)
    if outcome.status == "ok" and outcome.attempt is not None:
        attempt = outcome.attempt
        total = max(0, attempt.total_questions)
        answered = sum(1 for item in attempt.items if item.selected)
        unanswered = max(0, total - answered)
        text = t(
            "flow.confirm_finish",
            lang,
            title=esc(attempt.test_title),
            answered=answered,
            unanswered=unanswered,
        )
        await safe_answer(callback)
        await edit_or_send(callback, text, confirm_finish_kb(attempt_id, lang))
        return
    if outcome.status == "expired" and outcome.attempt is not None:
        await safe_answer(callback, t("flow.time_up_alert", lang), show_alert=True)
        await _show_result(callback, outcome.attempt, lang, settings.tz)
        return
    if outcome.status == "finished" and outcome.attempt is not None:
        await safe_answer(callback, t("flow.already_finished_alert", lang), show_alert=True)
        await _show_result(callback, outcome.attempt, lang, settings.tz)
        return
    await safe_answer(callback, t("flow.not_found_alert", lang), show_alert=True)


@router.callback_query(F.data.startswith("fy:"))
async def confirm_finish_attempt(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    parts = split_callback(callback.data or "")
    attempt_id = parse_int(parts[1]) if len(parts) > 1 else None
    if attempt_id is None:
        await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
        return
    outcome = await attempts_service.finish_attempt(session, user.id, attempt_id, timed_out=False)
    if outcome.status == "ok" and outcome.attempt is not None:
        await safe_answer(callback, t("flow.finished_toast", lang))
        await _show_result(callback, outcome.attempt, lang, settings.tz)
        return
    if outcome.status == "finished" and outcome.attempt is not None:
        await safe_answer(callback, t("flow.already_finished_alert", lang), show_alert=True)
        await _show_result(callback, outcome.attempt, lang, settings.tz)
        return
    await safe_answer(callback, t("flow.not_found_alert", lang), show_alert=True)


@router.callback_query(F.data.startswith("r:"))
async def view_result(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    parts = split_callback(callback.data or "")
    attempt_id = parse_int(parts[1]) if len(parts) > 1 else None
    if attempt_id is None:
        await safe_answer(callback, t("result.not_found", lang), show_alert=True)
        return
    attempt = await results_service.get_user_attempt(session, user.id, attempt_id)
    if attempt is None:
        await safe_answer(callback, t("result.not_found", lang), show_alert=True)
        return
    if attempt.status == "in_progress":
        await safe_answer(callback, t("result.not_finished", lang), show_alert=True)
        await edit_or_send(
            callback,
            render_active_attempt(attempt, lang),
            active_attempt_kb(attempt.id, lang),
        )
        return
    await safe_answer(callback)
    await _show_result(callback, attempt, lang, settings.tz)


@router.callback_query(F.data.startswith("ra:"))
async def view_analysis(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    parts = split_callback(callback.data or "")
    attempt_id = parse_int(parts[1]) if len(parts) > 1 else None
    index = parse_int(parts[2], 0) if len(parts) > 2 else 0
    if attempt_id is None:
        await safe_answer(callback, t("result.not_found", lang), show_alert=True)
        return
    attempt = await results_service.get_user_attempt(session, user.id, attempt_id, with_items=True)
    if attempt is None:
        await safe_answer(callback, t("result.not_found", lang), show_alert=True)
        return
    if attempt.status == "in_progress":
        await safe_answer(callback, t("result.not_finished", lang), show_alert=True)
        return
    items = attempts_service.ordered_items(attempt)
    if not items:
        await safe_answer(callback, t("result.not_found", lang), show_alert=True)
        return
    index = max(0, min(len(items) - 1, index or 0))
    text = render_analysis_item(attempt, items[index], index, lang)
    await safe_answer(callback)
    await edit_or_send(callback, text, analysis_kb(attempt.id, index, len(items), lang))


@router.callback_query(F.data == "m:results")
async def menu_results(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
    state: FSMContext,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    await state.clear()
    stats = await results_service.user_stats(session, user.id)
    recent = await results_service.recent_results(session, user.id, limit=3)
    if stats.total == 0 and not recent:
        await safe_answer(callback)
        await edit_or_send(callback, t("results.empty", lang), results_summary_kb(recent, lang))
        return
    lines = [
        t("results.title", lang),
        "",
        t("results.count", lang, count=stats.total),
        t("results.avg", lang, avg=fmt_pct(stats.avg_percentage)),
        t("results.best", lang, best=fmt_pct(stats.best_percentage)),
    ]
    if stats.strongest:
        lines.append("")
        lines.append(t("results.strongest_title", lang))
        for subject_name, avg, count in stats.strongest:
            lines.append(
                t(
                    "results.strongest_line",
                    lang,
                    subject=esc(subject_name),
                    avg=fmt_pct(avg),
                    count=count,
                )
            )
    if recent:
        lines.append("")
        lines.append(t("results.recent_title", lang))
    await safe_answer(callback)
    await edit_or_send(callback, "\n".join(lines), results_summary_kb(recent, lang))


@router.callback_query(F.data == "m:history")
@router.callback_query(F.data.startswith("h:"))
async def history(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
    state: FSMContext,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    await state.clear()
    parts = split_callback(callback.data or "")
    page = parse_int(parts[1], 0) if len(parts) > 1 else 0
    page = max(0, page or 0)
    attempts, total = await results_service.list_user_results(
        session, user.id, page, HISTORY_PER_PAGE
    )
    page, pages = clamp_page(page, total, HISTORY_PER_PAGE)
    if not attempts and total > 0 and page > 0:
        page = pages - 1
        attempts, total = await results_service.list_user_results(
            session, user.id, page, HISTORY_PER_PAGE
        )
    if total == 0:
        text = t("history.title", lang) + "\n\n" + t("history.empty", lang)
    else:
        text = t("history.title", lang) + "\n\n" + t("common.page", lang, page=page + 1, pages=pages)
    await safe_answer(callback)
    await edit_or_send(callback, text, history_kb(attempts, lang, page, total, HISTORY_PER_PAGE))
