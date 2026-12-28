from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config.settings import Settings
from app.keyboards.admin import (
    admin_confirm_kb,
    admin_subject_detail_kb,
    admin_subjects_kb,
)
from app.keyboards.common import cancel_kb, clamp_page
from app.services import catalog
from app.states import AdminSubjectStates
from app.utils.i18n import t
from app.utils.text import esc
from app.utils.time import format_datetime
from app.utils.ui import edit_or_send, parse_int, safe_answer, split_callback

router = Router(name="admin_subjects")
PER_PAGE = 8


async def subjects_list_view(session, lang: str, page: int) -> tuple[str, object]:
    cards = await catalog.list_subjects_with_counts(session)
    total = len(cards)
    page, pages = clamp_page(max(0, page), total, PER_PAGE)
    text = t("ad.subjects_title", lang, total=total)
    if total == 0:
        text += "\n\n" + t("ad.subjects_empty", lang)
    else:
        text += "\n\n" + t("common.page", lang, page=page + 1, pages=pages)
    chunk = cards[page * PER_PAGE : (page + 1) * PER_PAGE]
    return text, admin_subjects_kb(chunk, page, total, PER_PAGE, lang)


async def subject_detail_view(session, subject, lang: str, settings: Settings) -> tuple[str, object]:
    tests_count = await catalog.count_tests_for_subject(session, subject.id)
    text = t(
        "ad.subject_detail",
        lang,
        name=esc(subject.name),
        tests=tests_count,
        date=format_datetime(subject.created_at, settings.tz),
    )
    return text, admin_subject_detail_kb(subject.id, lang)


@router.callback_query(F.data.startswith("ad:subs:"))
async def admin_subjects_list(callback: CallbackQuery, lang: str, session) -> None:
    parts = split_callback(callback.data or "")
    page = parse_int(parts[2], 0) if len(parts) > 2 else 0
    text, kb = await subjects_list_view(session, lang, page or 0)
    await safe_answer(callback)
    await edit_or_send(callback, text, kb)


@router.callback_query(F.data.startswith("ad:subj:"))
async def admin_subject_actions(
    callback: CallbackQuery,
    state: FSMContext,
    lang: str,
    session,
    settings: Settings,
) -> None:
    parts = split_callback(callback.data or "")
    action = parts[2] if len(parts) > 2 else ""
    if action == "add":
        await state.set_state(AdminSubjectStates.add)
        await safe_answer(callback)
        await edit_or_send(callback, t("ad.ask_subject_name", lang), cancel_kb(lang))
        return

    if action in {"ren", "del", "dely"}:
        subject_id = parse_int(parts[3]) if len(parts) > 3 else None
        subject = await catalog.get_subject(session, subject_id) if subject_id else None
        if subject is None:
            await safe_answer(callback, t("ad.subject_not_found", lang), show_alert=True)
            return
        if action == "ren":
            await state.set_state(AdminSubjectStates.rename)
            await state.update_data(subject_id=subject.id)
            await safe_answer(callback)
            await edit_or_send(callback, t("ad.ask_subject_rename", lang), cancel_kb(lang))
            return
        if action == "del":
            await safe_answer(callback)
            await edit_or_send(
                callback,
                t("ad.confirm_delete_subject", lang, name=esc(subject.name)),
                admin_confirm_kb(f"ad:subj:dely:{subject.id}", f"ad:subj:{subject.id}", lang),
            )
            return
        try:
            await catalog.delete_subject(session, subject)
        except ValueError:
            await safe_answer(callback, t("ad.subject_has_tests", lang), show_alert=True)
            return
        await safe_answer(callback, t("ad.subject_deleted", lang))
        text, kb = await subjects_list_view(session, lang, 0)
        await edit_or_send(callback, text, kb)
        return

    if action.isdigit():
        subject = await catalog.get_subject(session, int(action))
        if subject is None:
            await safe_answer(callback, t("ad.subject_not_found", lang), show_alert=True)
            return
        text, kb = await subject_detail_view(session, subject, lang, settings)
        await safe_answer(callback)
        await edit_or_send(callback, text, kb)
        return

    await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)


@router.message(AdminSubjectStates.add, F.text)
async def admin_subject_add(message: Message, state: FSMContext, lang: str, session) -> None:
    try:
        subject = await catalog.create_subject(session, message.text or "")
    except ValueError as exc:
        key = "ad.subject_exists" if str(exc) == "exists" else "ad.subject_invalid"
        await message.answer(t(key, lang))
        return
    await state.clear()
    text, kb = await subjects_list_view(session, lang, 0)
    await message.answer(
        t("ad.subject_created", lang, name=esc(subject.name)) + "\n\n" + text,
        reply_markup=kb,
    )


@router.message(AdminSubjectStates.rename, F.text)
async def admin_subject_rename(
    message: Message, state: FSMContext, lang: str, session, settings: Settings
) -> None:
    data = await state.get_data()
    subject_id = parse_int(str(data.get("subject_id")))
    subject = await catalog.get_subject(session, subject_id) if subject_id else None
    if subject is None:
        await state.clear()
        await message.answer(t("ad.subject_not_found", lang))
        return
    try:
        renamed = await catalog.rename_subject(session, subject, message.text or "")
    except ValueError as exc:
        key = "ad.subject_exists" if str(exc) == "exists" else "ad.subject_invalid"
        await message.answer(t(key, lang))
        return
    await state.clear()
    text, kb = await subject_detail_view(session, renamed, lang, settings)
    await message.answer(t("ad.subject_renamed", lang) + "\n\n" + text, reply_markup=kb)
