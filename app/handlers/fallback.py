from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config.settings import Settings
from app.database.models import User
from app.keyboards.common import main_menu_kb
from app.services import attempts as attempts_service
from app.utils.i18n import normalize_lang, t
from app.utils.render import render_main_menu
from app.utils.ui import safe_answer

router = Router(name="fallback")


@router.callback_query(F.data == "m:admin")
async def admin_button_guard(callback: CallbackQuery, user: User | None, lang: str) -> None:
    if user is None:
        await safe_answer(callback, t("common.not_registered", lang), show_alert=True)
        return
    await safe_answer(callback, t("common.no_permission", lang), show_alert=True)


@router.message(Command("admin"))
async def admin_command_guard(message: Message, user: User | None, lang: str) -> None:
    if user is None:
        await message.answer(t("common.not_registered", lang))
        return
    await message.answer(t("common.no_permission", lang))


@router.callback_query()
async def stale_callback(callback: CallbackQuery, lang: str) -> None:
    await safe_answer(callback, t("common.unknown_callback", lang), show_alert=False)


@router.message(StateFilter(None))
async def fallback_message(
    message: Message,
    state: FSMContext,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    if user is None:
        await message.answer(t("common.not_registered", lang))
        return
    active = await attempts_service.get_active_attempt(session, user.id)
    await message.answer(
        render_main_menu(user, lang, active=active),
        reply_markup=main_menu_kb(
            lang, settings.is_admin(user.telegram_id), has_active=active is not None
        ),
    )


@router.message()
async def state_input_fallback(
    message: Message, state: FSMContext, user: User | None, lang: str
) -> None:
    if await state.get_state() is None:
        return
    hint_lang = lang
    if user is None:
        data = await state.get_data()
        stored = data.get("language") or data.get("initial_lang")
        if stored:
            hint_lang = normalize_lang(stored)
    await message.answer(t("common.state_input_hint", hint_lang))
