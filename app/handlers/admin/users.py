from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config.settings import Settings
from app.database.models import User
from app.keyboards.admin import (
    admin_user_detail_kb,
    admin_user_search_prompt_kb,
    admin_user_search_results_kb,
    admin_users_kb,
)
from app.keyboards.common import clamp_page
from app.services import results as results_service
from app.services import users as users_service
from app.states import AdminUserStates
from app.utils.i18n import LANGUAGE_LABELS, t
from app.utils.render import fmt_pct
from app.utils.text import esc
from app.utils.time import format_datetime
from app.utils.ui import edit_or_send, parse_int, safe_answer, split_callback

router = Router(name="admin_users")
PER_PAGE = 8


async def _user_detail_view(session, target: User, lang: str, settings: Settings) -> tuple[str, object]:
    stats = await results_service.user_stats(session, target.id)
    username = f"@{esc(target.username)}" if target.username else t("ad.no_value", lang)
    text = t(
        "ad.user_detail",
        lang,
        name=esc(target.full_name),
        public_id=target.public_id,
        telegram_id=target.telegram_id,
        username=username,
        language=LANGUAGE_LABELS.get(target.language, target.language),
        joined=format_datetime(target.created_at, settings.tz),
        seen=format_datetime(target.last_seen_at, settings.tz),
        status=t("ad.user_blocked_status" if target.is_blocked else "ad.user_active_status", lang),
        attempts=stats.total,
        avg=fmt_pct(stats.avg_percentage),
        best=fmt_pct(stats.best_percentage),
    )
    return text, admin_user_detail_kb(target, 0, lang)


@router.callback_query(F.data.startswith("ad:users:"))
async def admin_users_list(
    callback: CallbackQuery, state: FSMContext, lang: str, session
) -> None:
    await state.clear()
    parts = split_callback(callback.data or "")
    page = parse_int(parts[2], 0) if len(parts) > 2 else 0
    page = max(0, page or 0)
    users_list, total = await users_service.list_users(session, page, PER_PAGE)
    page, pages = clamp_page(page, total, PER_PAGE)
    if total > 0 and not users_list and page > 0:
        page = pages - 1
        users_list, total = await users_service.list_users(session, page, PER_PAGE)
    text = t("ad.users_title", lang, total=total)
    if total == 0:
        text += "\n\n" + t("ad.users_empty", lang)
    else:
        text += "\n\n" + t("common.page", lang, page=page + 1, pages=pages)
    await safe_answer(callback)
    await edit_or_send(callback, text, admin_users_kb(users_list, page, total, PER_PAGE, lang))


@router.callback_query(F.data == "ad:usearch")
async def admin_user_search_entry(
    callback: CallbackQuery, state: FSMContext, lang: str
) -> None:
    await state.clear()
    await state.set_state(AdminUserStates.search)
    await safe_answer(callback)
    await edit_or_send(
        callback, t("ad.user_search_prompt", lang), admin_user_search_prompt_kb(lang)
    )


@router.callback_query(F.data.startswith("ad:user:"))
async def admin_user_detail(
    callback: CallbackQuery, state: FSMContext, lang: str, session, settings: Settings
) -> None:
    await state.clear()
    parts = split_callback(callback.data or "")
    user_id = parse_int(parts[2]) if len(parts) > 2 else None
    page = parse_int(parts[3], 0) if len(parts) > 3 else 0
    target = await users_service.get_by_id(session, user_id) if user_id else None
    if target is None:
        await safe_answer(callback, t("ad.user_not_found", lang), show_alert=True)
        return
    text, kb = await _user_detail_view(session, target, lang, settings)
    kb = admin_user_detail_kb(target, page or 0, lang)
    await safe_answer(callback)
    await edit_or_send(callback, text, kb)


@router.callback_query(F.data.startswith("ad:ublk:"))
async def admin_user_toggle_block(
    callback: CallbackQuery,
    lang: str,
    session,
    settings: Settings,
) -> None:
    parts = split_callback(callback.data or "")
    user_id = parse_int(parts[2]) if len(parts) > 2 else None
    page = parse_int(parts[3], 0) if len(parts) > 3 else 0
    target = await users_service.get_by_id(session, user_id) if user_id else None
    if target is None:
        await safe_answer(callback, t("ad.user_not_found", lang), show_alert=True)
        return
    if not target.is_blocked and settings.is_admin(target.telegram_id):
        await safe_answer(callback, t("ad.cannot_block_admin", lang), show_alert=True)
        return
    new_state = not target.is_blocked
    await users_service.set_blocked(session, target, new_state)
    await safe_answer(
        callback,
        t("ad.user_blocked" if new_state else "ad.user_unblocked", lang),
    )
    text, kb = await _user_detail_view(session, target, lang, settings)
    kb = admin_user_detail_kb(target, page or 0, lang)
    await edit_or_send(callback, text, kb)


@router.message(AdminUserStates.search, F.text)
async def admin_user_search(
    message: Message, state: FSMContext, lang: str, session
) -> None:
    query = " ".join((message.text or "").split())
    if not (1 <= len(query) <= 100):
        await message.answer(
            t("ad.user_search_invalid", lang), reply_markup=admin_user_search_prompt_kb(lang)
        )
        return
    users_list, total = await users_service.search_users(session, query, limit=PER_PAGE, offset=0)
    await state.clear()
    parts = [t("ad.user_search_title", lang, query=esc(query), total=total)]
    if users_list:
        parts.append(
            "\n".join(
                t(
                    "ad.user_search_line",
                    lang,
                    name=esc(found.full_name),
                    public_id=found.public_id,
                    telegram_id=found.telegram_id,
                    blocked=" 🚫" if found.is_blocked else "",
                )
                for found in users_list
            )
        )
    if total == 0:
        parts.append(t("ad.user_search_empty", lang))
    elif total > len(users_list):
        parts.append(t("ad.user_search_more", lang, shown=len(users_list)))
    await message.answer(
        "\n\n".join(parts), reply_markup=admin_user_search_results_kb(users_list, lang)
    )


@router.message(AdminUserStates.search)
async def admin_user_search_hint(message: Message, lang: str) -> None:
    await message.answer(
        t("ad.user_search_prompt", lang), reply_markup=admin_user_search_prompt_kb(lang)
    )
