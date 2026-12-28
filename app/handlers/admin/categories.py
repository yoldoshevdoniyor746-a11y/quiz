from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config.settings import Settings
from app.keyboards.admin import (
    admin_categories_kb,
    admin_category_detail_kb,
    admin_confirm_kb,
)
from app.keyboards.common import cancel_kb, clamp_page
from app.services import catalog
from app.states import AdminCategoryStates
from app.utils.i18n import t
from app.utils.text import esc
from app.utils.time import format_datetime
from app.utils.ui import edit_or_send, parse_int, safe_answer, split_callback

router = Router(name="admin_categories")
PER_PAGE = 8


async def categories_list_view(session, lang: str, page: int) -> tuple[str, object]:
    cards = await catalog.list_categories_with_counts(session)
    total = len(cards)
    page, pages = clamp_page(max(0, page), total, PER_PAGE)
    text = t("ad.categories_title", lang, total=total)
    if total == 0:
        text += "\n\n" + t("ad.categories_empty", lang)
    else:
        text += "\n\n" + t("common.page", lang, page=page + 1, pages=pages)
    chunk = cards[page * PER_PAGE : (page + 1) * PER_PAGE]
    return text, admin_categories_kb(chunk, page, total, PER_PAGE, lang)


async def category_detail_view(session, category, lang: str, settings: Settings) -> tuple[str, object]:
    tests_count = await catalog.count_tests_for_category(session, category.id)
    text = t(
        "ad.category_detail",
        lang,
        name=esc(category.name),
        tests=tests_count,
        date=format_datetime(category.created_at, settings.tz),
    )
    return text, admin_category_detail_kb(category.id, lang)


@router.callback_query(F.data.startswith("ad:cats:"))
async def admin_categories_list(callback: CallbackQuery, lang: str, session) -> None:
    parts = split_callback(callback.data or "")
    page = parse_int(parts[2], 0) if len(parts) > 2 else 0
    text, kb = await categories_list_view(session, lang, page or 0)
    await safe_answer(callback)
    await edit_or_send(callback, text, kb)


@router.callback_query(F.data.startswith("ad:cat:"))
async def admin_category_actions(
    callback: CallbackQuery,
    state: FSMContext,
    lang: str,
    session,
    settings: Settings,
) -> None:
    parts = split_callback(callback.data or "")
    action = parts[2] if len(parts) > 2 else ""
    if action == "add":
        await state.set_state(AdminCategoryStates.add)
        await safe_answer(callback)
        await edit_or_send(callback, t("ad.ask_category_name", lang), cancel_kb(lang))
        return

    if action in {"ren", "del", "dely"}:
        category_id = parse_int(parts[3]) if len(parts) > 3 else None
        category = await catalog.get_category(session, category_id) if category_id else None
        if category is None:
            await safe_answer(callback, t("ad.category_not_found", lang), show_alert=True)
            return
        if action == "ren":
            await state.set_state(AdminCategoryStates.rename)
            await state.update_data(category_id=category.id)
            await safe_answer(callback)
            await edit_or_send(callback, t("ad.ask_category_rename", lang), cancel_kb(lang))
            return
        if action == "del":
            await safe_answer(callback)
            await edit_or_send(
                callback,
                t("ad.confirm_delete_category", lang, name=esc(category.name)),
                admin_confirm_kb(f"ad:cat:dely:{category.id}", f"ad:cat:{category.id}", lang),
            )
            return
        try:
            await catalog.delete_category(session, category)
        except ValueError:
            await safe_answer(callback, t("ad.category_has_tests", lang), show_alert=True)
            return
        await safe_answer(callback, t("ad.category_deleted", lang))
        text, kb = await categories_list_view(session, lang, 0)
        await edit_or_send(callback, text, kb)
        return

    if action.isdigit():
        category = await catalog.get_category(session, int(action))
        if category is None:
            await safe_answer(callback, t("ad.category_not_found", lang), show_alert=True)
            return
        text, kb = await category_detail_view(session, category, lang, settings)
        await safe_answer(callback)
        await edit_or_send(callback, text, kb)
        return

    await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)


@router.message(AdminCategoryStates.add, F.text)
async def admin_category_add(message: Message, state: FSMContext, lang: str, session) -> None:
    try:
        category = await catalog.create_category(session, message.text or "")
    except ValueError as exc:
        key = "ad.category_exists" if str(exc) == "exists" else "ad.category_invalid"
        await message.answer(t(key, lang))
        return
    await state.clear()
    text, kb = await categories_list_view(session, lang, 0)
    await message.answer(
        t("ad.category_created", lang, name=esc(category.name)) + "\n\n" + text,
        reply_markup=kb,
    )


@router.message(AdminCategoryStates.rename, F.text)
async def admin_category_rename(
    message: Message, state: FSMContext, lang: str, session, settings: Settings
) -> None:
    data = await state.get_data()
    category_id = parse_int(str(data.get("category_id")))
    category = await catalog.get_category(session, category_id) if category_id else None
    if category is None:
        await state.clear()
        await message.answer(t("ad.category_not_found", lang))
        return
    try:
        renamed = await catalog.rename_category(session, category, message.text or "")
    except ValueError as exc:
        key = "ad.category_exists" if str(exc) == "exists" else "ad.category_invalid"
        await message.answer(t(key, lang))
        return
    await state.clear()
    text, kb = await category_detail_view(session, renamed, lang, settings)
    await message.answer(t("ad.category_renamed", lang) + "\n\n" + text, reply_markup=kb)
