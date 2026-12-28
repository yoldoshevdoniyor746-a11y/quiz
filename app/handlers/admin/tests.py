from __future__ import annotations

from datetime import datetime

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config.settings import Settings
from app.database.models import User
from app.keyboards.admin import (
    admin_choice_categories_kb,
    admin_choice_subjects_kb,
    admin_confirm_kb,
    admin_skip_kb,
    admin_test_detail_kb,
    admin_tests_kb,
    test_status_label,
)
from app.keyboards.common import btn, cancel_kb, clamp_page, markup
from app.services import catalog
from app.states import AdminTestCreateStates, AdminTestEditStates
from app.utils.i18n import t
from app.utils.text import esc
from app.utils.time import format_datetime, parse_user_datetime
from app.utils.ui import edit_or_send, parse_int, safe_answer, split_callback

router = Router(name="admin_tests")
PER_PAGE = 8


def _parse_dt(value) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


async def _ensure_state(state: FSMContext, expected) -> bool:
    return await state.get_state() == expected.state


async def tests_list_view(session, lang: str, page: int) -> tuple[str, object]:
    page = max(0, page)
    cards, total = await catalog.list_tests_admin(session, page, PER_PAGE)
    clamped, pages = clamp_page(page, total, PER_PAGE)
    if clamped != page:
        page = clamped
        cards, total = await catalog.list_tests_admin(session, page, PER_PAGE)
    text = t("ad.tests_title", lang, total=total)
    if total == 0:
        text += "\n\n" + t("ad.tests_empty", lang)
    else:
        text += "\n\n" + t("common.page", lang, page=page + 1, pages=pages)
    return text, admin_tests_kb(cards, page, total, PER_PAGE, lang)


async def test_detail_view(session, test, lang: str, settings: Settings) -> tuple[str, object]:
    questions_count = await catalog.count_questions(session, test.id)
    attempts_count = await catalog.count_attempts_for_test(session, test.id)
    subject_name = test.subject.name if test.subject is not None else t("ad.no_value", lang)
    category_name = test.category.name if test.category is not None else t("ad.no_value", lang)

    def fmt(value: datetime | None) -> str:
        return format_datetime(value, settings.tz) if value is not None else t("ad.no_value", lang)

    text = t(
        "ad.test_detail",
        lang,
        title=esc(test.title),
        subject=esc(subject_name),
        category=esc(category_name),
        minutes=test.time_limit_seconds // 60,
        status=test_status_label(test, lang),
        questions=questions_count,
        attempts=attempts_count,
        id=test.id,
        **{"from": fmt(test.available_from), "to": fmt(test.available_until)},
    )
    return text, admin_test_detail_kb(test.id, questions_count, lang)


async def _subject_choice_kb(session, lang: str, page: int, mode: str):
    cards = await catalog.list_subjects_with_counts(session)
    total = len(cards)
    if total == 0:
        kb = markup(
            [
                [btn(t("ad.btn_go_subjects", lang), "ad:subs:0")],
                [btn(t("common.btn_cancel", lang), "x:cancel")],
            ]
        )
        return None, t("ad.no_subjects", lang), kb
    page, _pages = clamp_page(max(0, page), total, PER_PAGE)
    chunk = cards[page * PER_PAGE : (page + 1) * PER_PAGE]
    return (
        page,
        t("ad.choose_subject", lang),
        admin_choice_subjects_kb(chunk, page, total, PER_PAGE, lang, mode=mode),
    )


async def _category_choice_kb(session, lang: str, page: int, mode: str):
    cards = await catalog.list_categories_with_counts(session)
    total = len(cards)
    if total == 0:
        kb = markup(
            [
                [btn(t("ad.btn_go_categories", lang), "ad:cats:0")],
                [btn(t("common.btn_cancel", lang), "x:cancel")],
            ]
        )
        return None, t("ad.no_categories", lang), kb
    page, _pages = clamp_page(max(0, page), total, PER_PAGE)
    chunk = cards[page * PER_PAGE : (page + 1) * PER_PAGE]
    return (
        page,
        t("ad.choose_category", lang),
        admin_choice_categories_kb(chunk, page, total, PER_PAGE, lang, mode=mode),
    )


async def _create_test(
    session,
    user: User,
    data: dict,
    available_from: datetime | None,
    available_until: datetime | None,
):
    title = data.get("title")
    subject_id = parse_int(str(data.get("subject_id")))
    category_id = parse_int(str(data.get("category_id")))
    seconds = parse_int(str(data.get("time_limit_seconds")))
    if not title or subject_id is None or category_id is None or seconds is None:
        raise LookupError("incomplete")
    return await catalog.create_test(
        session,
        title=str(title),
        subject_id=subject_id,
        category_id=category_id,
        time_limit_seconds=seconds,
        created_by=user.id,
        available_from=available_from,
        available_until=available_until,
    )


def _create_error_key(exc: Exception) -> str:
    code = str(exc)
    return {
        "invalid_title": "ad.test_title_invalid",
        "invalid_time": "ad.invalid_time",
        "invalid_window": "ad.invalid_window",
    }.get(code, "ad.test_title_invalid")


@router.callback_query(F.data.startswith("ad:tests:"))
async def admin_tests_list(callback: CallbackQuery, lang: str, session) -> None:
    parts = split_callback(callback.data or "")
    page = parse_int(parts[2], 0) if len(parts) > 2 else 0
    text, kb = await tests_list_view(session, lang, page or 0)
    await safe_answer(callback)
    await edit_or_send(callback, text, kb)


@router.callback_query(F.data == "ad:test:add")
async def admin_test_add(
    callback: CallbackQuery, state: FSMContext, lang: str
) -> None:
    await state.clear()
    await state.set_state(AdminTestCreateStates.title)
    await safe_answer(callback)
    await edit_or_send(callback, t("ad.ask_test_title", lang), cancel_kb(lang))


@router.callback_query(F.data.startswith("tc:"))
async def admin_test_create_choice(
    callback: CallbackQuery,
    state: FSMContext,
    lang: str,
    session,
    settings: Settings,
) -> None:
    parts = split_callback(callback.data or "")
    action = parts[1] if len(parts) > 1 else ""

    if action == "subjpage":
        if not await _ensure_state(state, AdminTestCreateStates.subject):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        page = parse_int(parts[2], 0) if len(parts) > 2 else 0
        _page, text, kb = await _subject_choice_kb(session, lang, page or 0, "new")
        await safe_answer(callback)
        await edit_or_send(callback, text, kb)
        return

    if action == "subj":
        if not await _ensure_state(state, AdminTestCreateStates.subject):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        subject_id = parse_int(parts[2]) if len(parts) > 2 else None
        subject = await catalog.get_subject(session, subject_id) if subject_id else None
        if subject is None:
            await safe_answer(callback, t("ad.subject_not_found", lang), show_alert=True)
            return
        await state.update_data(subject_id=subject.id, subject_name=subject.name)
        await state.set_state(AdminTestCreateStates.category)
        _page, text, kb = await _category_choice_kb(session, lang, 0, "new")
        await safe_answer(callback)
        await edit_or_send(callback, text, kb)
        return

    if action == "catpage":
        if not await _ensure_state(state, AdminTestCreateStates.category):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        page = parse_int(parts[2], 0) if len(parts) > 2 else 0
        _page, text, kb = await _category_choice_kb(session, lang, page or 0, "new")
        await safe_answer(callback)
        await edit_or_send(callback, text, kb)
        return

    if action == "cat":
        if not await _ensure_state(state, AdminTestCreateStates.category):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        category_id = parse_int(parts[2]) if len(parts) > 2 else None
        category = await catalog.get_category(session, category_id) if category_id else None
        if category is None:
            await safe_answer(callback, t("ad.category_not_found", lang), show_alert=True)
            return
        await state.update_data(category_id=category.id, category_name=category.name)
        await state.set_state(AdminTestCreateStates.time)
        await safe_answer(callback)
        await edit_or_send(callback, t("ad.ask_test_time", lang), cancel_kb(lang))
        return

    if action == "skipfrom":
        if not await _ensure_state(state, AdminTestCreateStates.start):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        await state.update_data(available_from=None)
        await state.set_state(AdminTestCreateStates.end)
        await safe_answer(callback)
        await edit_or_send(
            callback,
            t("ad.ask_test_to", lang),
            admin_skip_kb(lang, "tc:skipto", "ad.btn_skip_to"),
        )
        return

    if action == "skipto":
        if not await _ensure_state(state, AdminTestCreateStates.end):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        data = await state.get_data()
        user_obj = await _admin_user(session, callback.from_user.id)
        if user_obj is None:
            await safe_answer(callback, t("common.not_registered", lang), show_alert=True)
            return
        from_dt = _parse_dt(data.get("available_from"))
        try:
            test = await _create_test(session, user_obj, data, from_dt, None)
        except (ValueError, LookupError) as exc:
            await safe_answer(callback, t(_create_error_key(exc), lang), show_alert=True)
            return
        await state.clear()
        text, kb = await test_detail_view(session, test, lang, settings)
        await safe_answer(callback)
        await edit_or_send(
            callback,
            t("ad.test_created", lang, title=esc(test.title)) + "\n\n" + text,
            kb,
        )
        return

    await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)


@router.callback_query(F.data.startswith("ad:test:"))
async def admin_test_detail(
    callback: CallbackQuery, lang: str, session, settings: Settings
) -> None:
    parts = split_callback(callback.data or "")
    test_id = parse_int(parts[2]) if len(parts) > 2 else None
    test = await catalog.get_test(session, test_id) if test_id else None
    if test is None:
        await safe_answer(callback, t("ad.test_not_found", lang), show_alert=True)
        return
    text, kb = await test_detail_view(session, test, lang, settings)
    await safe_answer(callback)
    await edit_or_send(callback, text, kb)


@router.callback_query(F.data.startswith("ad:te:"))
async def admin_test_edit_actions(
    callback: CallbackQuery,
    state: FSMContext,
    lang: str,
    session,
    settings: Settings,
) -> None:
    parts = split_callback(callback.data or "")
    action = parts[2] if len(parts) > 2 else ""
    test_id = parse_int(parts[3]) if len(parts) > 3 else None
    test = await catalog.get_test(session, test_id) if test_id else None
    if test is None:
        await safe_answer(callback, t("ad.test_not_found", lang), show_alert=True)
        return

    if action == "title":
        await state.set_state(AdminTestEditStates.title)
        await state.update_data(test_id=test.id)
        await safe_answer(callback)
        await edit_or_send(callback, t("ad.ask_test_title_edit", lang), cancel_kb(lang))
        return
    if action == "time":
        await state.set_state(AdminTestEditStates.time)
        await state.update_data(test_id=test.id)
        await safe_answer(callback)
        await edit_or_send(callback, t("ad.ask_test_time", lang), cancel_kb(lang))
        return
    if action == "from":
        await state.set_state(AdminTestEditStates.start)
        await state.update_data(test_id=test.id)
        await safe_answer(callback)
        await edit_or_send(
            callback,
            t("ad.ask_test_from", lang),
            admin_skip_kb(lang, "te:skipfrom", "ad.btn_skip_from"),
        )
        return
    if action == "to":
        await state.set_state(AdminTestEditStates.end)
        await state.update_data(test_id=test.id)
        await safe_answer(callback)
        await edit_or_send(
            callback,
            t("ad.ask_test_to", lang),
            admin_skip_kb(lang, "te:skipto", "ad.btn_skip_to"),
        )
        return
    if action == "subj":
        await state.set_state(AdminTestEditStates.subject)
        await state.update_data(test_id=test.id)
        _page, text, kb = await _subject_choice_kb(session, lang, 0, "edit")
        await safe_answer(callback)
        await edit_or_send(callback, text, kb)
        return
    if action == "cat":
        await state.set_state(AdminTestEditStates.category)
        await state.update_data(test_id=test.id)
        _page, text, kb = await _category_choice_kb(session, lang, 0, "edit")
        await safe_answer(callback)
        await edit_or_send(callback, text, kb)
        return
    if action == "toggle":
        await catalog.toggle_test_active(session, test)
        key = "ad.test_active_on" if test.is_active else "ad.test_active_off"
        await safe_answer(callback, t(key, lang))
        text, kb = await test_detail_view(session, test, lang, settings)
        await edit_or_send(callback, text, kb)
        return
    if action == "del":
        await safe_answer(callback)
        await edit_or_send(
            callback,
            t("ad.confirm_delete_test", lang, title=esc(test.title)),
            admin_confirm_kb(f"ad:te:dely:{test.id}", f"ad:test:{test.id}", lang),
        )
        return
    if action == "dely":
        await catalog.delete_test(session, test)
        await safe_answer(callback, t("ad.test_deleted", lang))
        text, kb = await tests_list_view(session, lang, 0)
        await edit_or_send(callback, text, kb)
        return
    await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)


@router.callback_query(F.data.startswith("te:"))
async def admin_test_edit_choice(
    callback: CallbackQuery,
    state: FSMContext,
    lang: str,
    session,
    settings: Settings,
) -> None:
    parts = split_callback(callback.data or "")
    action = parts[1] if len(parts) > 1 else ""
    data = await state.get_data()
    test_id = parse_int(str(data.get("test_id")))

    if action in {"subjpage", "catpage"}:
        expected = (
            AdminTestEditStates.subject if action == "subjpage" else AdminTestEditStates.category
        )
        if not await _ensure_state(state, expected):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        page = parse_int(parts[2], 0) if len(parts) > 2 else 0
        if action == "subjpage":
            _page, text, kb = await _subject_choice_kb(session, lang, page or 0, "edit")
        else:
            _page, text, kb = await _category_choice_kb(session, lang, page or 0, "edit")
        await safe_answer(callback)
        await edit_or_send(callback, text, kb)
        return

    if action == "skipfrom":
        if not await _ensure_state(state, AdminTestEditStates.start):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        test = await catalog.get_test(session, test_id) if test_id else None
        if test is None:
            await state.clear()
            await safe_answer(callback, t("ad.test_not_found", lang), show_alert=True)
            return
        await catalog.update_test_fields(session, test, available_from=None)
        await state.clear()
        text, kb = await test_detail_view(session, test, lang, settings)
        await safe_answer(callback, t("ad.updated", lang))
        await edit_or_send(callback, text, kb)
        return

    if action == "skipto":
        if not await _ensure_state(state, AdminTestEditStates.end):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        test = await catalog.get_test(session, test_id) if test_id else None
        if test is None:
            await state.clear()
            await safe_answer(callback, t("ad.test_not_found", lang), show_alert=True)
            return
        await catalog.update_test_fields(session, test, available_until=None)
        await state.clear()
        text, kb = await test_detail_view(session, test, lang, settings)
        await safe_answer(callback, t("ad.updated", lang))
        await edit_or_send(callback, text, kb)
        return

    if action in {"subj", "cat"}:
        expected = (
            AdminTestEditStates.subject if action == "subj" else AdminTestEditStates.category
        )
        if not await _ensure_state(state, expected):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        choice_id = parse_int(parts[2]) if len(parts) > 2 else None
        test = await catalog.get_test(session, test_id) if test_id else None
        if test is None:
            await state.clear()
            await safe_answer(callback, t("ad.test_not_found", lang), show_alert=True)
            return
        if action == "subj":
            choice = await catalog.get_subject(session, choice_id) if choice_id else None
            if choice is None:
                await safe_answer(callback, t("ad.subject_not_found", lang), show_alert=True)
                return
            await catalog.update_test_fields(session, test, subject_id=choice.id)
        else:
            choice = await catalog.get_category(session, choice_id) if choice_id else None
            if choice is None:
                await safe_answer(callback, t("ad.category_not_found", lang), show_alert=True)
                return
            await catalog.update_test_fields(session, test, category_id=choice.id)
        await state.clear()
        text, kb = await test_detail_view(session, test, lang, settings)
        await safe_answer(callback)
        await edit_or_send(callback, t("ad.updated", lang) + "\n\n" + text, kb)
        return

    await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)


async def _admin_user(session, telegram_id: int) -> User | None:
    from app.services import users as users_service

    return await users_service.get_by_telegram_id(session, telegram_id)


@router.message(AdminTestCreateStates.title, F.text)
async def create_title(message: Message, state: FSMContext, lang: str, session) -> None:
    title = " ".join((message.text or "").split())
    if not (2 <= len(title) <= 150):
        await message.answer(t("ad.test_title_invalid", lang))
        return
    await state.update_data(title=title)
    await state.set_state(AdminTestCreateStates.subject)
    _page, text, kb = await _subject_choice_kb(session, lang, 0, "new")
    await message.answer(text, reply_markup=kb)


@router.message(AdminTestCreateStates.time, F.text)
async def create_time(message: Message, state: FSMContext, lang: str) -> None:
    try:
        minutes = int((message.text or "").strip())
        seconds = catalog.validate_time_limit(minutes)
    except (ValueError, TypeError):
        await message.answer(t("ad.invalid_time", lang))
        return
    await state.update_data(time_limit_seconds=seconds)
    await state.set_state(AdminTestCreateStates.start)
    await message.answer(
        t("ad.ask_test_from", lang),
        reply_markup=admin_skip_kb(lang, "tc:skipfrom", "ad.btn_skip_from"),
    )


@router.message(AdminTestCreateStates.start, F.text)
async def create_start(
    message: Message, state: FSMContext, lang: str, settings: Settings
) -> None:
    raw = (message.text or "").strip()
    try:
        value = None if raw == "-" else parse_user_datetime(raw, settings.tz)
    except ValueError:
        await message.answer(t("ad.invalid_datetime", lang))
        return
    await state.update_data(available_from=value.isoformat() if value else None)
    await state.set_state(AdminTestCreateStates.end)
    await message.answer(
        t("ad.ask_test_to", lang),
        reply_markup=admin_skip_kb(lang, "tc:skipto", "ad.btn_skip_to"),
    )


@router.message(AdminTestCreateStates.end, F.text)
async def create_end(
    message: Message,
    state: FSMContext,
    lang: str,
    session,
    user: User | None,
    settings: Settings,
) -> None:
    raw = (message.text or "").strip()
    try:
        until = None if raw == "-" else parse_user_datetime(raw, settings.tz)
    except ValueError:
        await message.answer(t("ad.invalid_datetime", lang))
        return
    data = await state.get_data()
    from_dt = _parse_dt(data.get("available_from"))
    try:
        catalog.validate_test_window(from_dt, until)
    except ValueError:
        await message.answer(t("ad.invalid_window", lang))
        return
    if user is None:
        await state.clear()
        await message.answer(t("common.not_registered", lang))
        return
    try:
        test = await _create_test(session, user, data, from_dt, until)
    except (ValueError, LookupError) as exc:
        await message.answer(t(_create_error_key(exc), lang))
        return
    await state.clear()
    text, kb = await test_detail_view(session, test, lang, settings)
    await message.answer(
        t("ad.test_created", lang, title=esc(test.title)) + "\n\n" + text,
        reply_markup=kb,
    )


@router.message(AdminTestEditStates.title, F.text)
async def edit_title(
    message: Message, state: FSMContext, lang: str, session, settings: Settings
) -> None:
    data = await state.get_data()
    test_id = parse_int(str(data.get("test_id")))
    test = await catalog.get_test(session, test_id) if test_id else None
    if test is None:
        await state.clear()
        await message.answer(t("ad.test_not_found", lang))
        return
    try:
        await catalog.update_test_fields(session, test, title=message.text or "")
    except ValueError:
        await message.answer(t("ad.test_title_invalid", lang))
        return
    await state.clear()
    text, kb = await test_detail_view(session, test, lang, settings)
    await message.answer(t("ad.updated", lang) + "\n\n" + text, reply_markup=kb)


@router.message(AdminTestEditStates.time, F.text)
async def edit_time(
    message: Message, state: FSMContext, lang: str, session, settings: Settings
) -> None:
    try:
        seconds = catalog.validate_time_limit(int((message.text or "").strip()))
    except (ValueError, TypeError):
        await message.answer(t("ad.invalid_time", lang))
        return
    data = await state.get_data()
    test_id = parse_int(str(data.get("test_id")))
    test = await catalog.get_test(session, test_id) if test_id else None
    if test is None:
        await state.clear()
        await message.answer(t("ad.test_not_found", lang))
        return
    await catalog.update_test_fields(session, test, time_limit_seconds=seconds)
    await state.clear()
    text, kb = await test_detail_view(session, test, lang, settings)
    await message.answer(t("ad.updated", lang) + "\n\n" + text, reply_markup=kb)


@router.message(AdminTestEditStates.start, F.text)
async def edit_start(
    message: Message,
    state: FSMContext,
    lang: str,
    session,
    settings: Settings,
) -> None:
    raw = (message.text or "").strip()
    try:
        value = None if raw == "-" else parse_user_datetime(raw, settings.tz)
    except ValueError:
        await message.answer(t("ad.invalid_datetime", lang))
        return
    data = await state.get_data()
    test_id = parse_int(str(data.get("test_id")))
    test = await catalog.get_test(session, test_id) if test_id else None
    if test is None:
        await state.clear()
        await message.answer(t("ad.test_not_found", lang))
        return
    try:
        catalog.validate_test_window(value, test.available_until)
    except ValueError:
        await message.answer(t("ad.invalid_window", lang))
        return
    await catalog.update_test_fields(session, test, available_from=value)
    await state.clear()
    text, kb = await test_detail_view(session, test, lang, settings)
    await message.answer(t("ad.updated", lang) + "\n\n" + text, reply_markup=kb)


@router.message(AdminTestEditStates.end, F.text)
async def edit_end(
    message: Message,
    state: FSMContext,
    lang: str,
    session,
    settings: Settings,
) -> None:
    raw = (message.text or "").strip()
    try:
        value = None if raw == "-" else parse_user_datetime(raw, settings.tz)
    except ValueError:
        await message.answer(t("ad.invalid_datetime", lang))
        return
    data = await state.get_data()
    test_id = parse_int(str(data.get("test_id")))
    test = await catalog.get_test(session, test_id) if test_id else None
    if test is None:
        await state.clear()
        await message.answer(t("ad.test_not_found", lang))
        return
    try:
        catalog.validate_test_window(test.available_from, value)
    except ValueError:
        await message.answer(t("ad.invalid_window", lang))
        return
    await catalog.update_test_fields(session, test, available_until=value)
    await state.clear()
    text, kb = await test_detail_view(session, test, lang, settings)
    await message.answer(t("ad.updated", lang) + "\n\n" + text, reply_markup=kb)
