from __future__ import annotations

from typing import Any

from aiogram import F, Router
from aiogram.filters import Command, StateFilter
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config.settings import Settings
from app.database.models import User
from app.keyboards.common import cancel_kb, language_kb, main_menu_kb
from app.keyboards.profile import help_kb
from app.services import attempts as attempts_service
from app.states import RegistrationStates
from app.utils.i18n import t
from app.utils.render import render_main_menu
from app.utils.ui import edit_or_send, safe_answer

router = Router(name="common")


@router.message(Command("cancel"))
async def cmd_cancel(
    message: Message,
    state: FSMContext,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    await state.clear()
    await message.answer(t("common.cancelled", lang))
    if user is not None:
        active = await attempts_service.get_active_attempt(session, user.id)
        await message.answer(
            render_main_menu(user, lang, active=active),
            reply_markup=main_menu_kb(
                lang,
                settings.is_admin(user.telegram_id),
                has_active=active is not None,
            ),
        )


@router.message(Command("menu"))
async def cmd_menu(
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
    await state.clear()
    active = await attempts_service.get_active_attempt(session, user.id)
    await message.answer(
        render_main_menu(user, lang, active=active),
        reply_markup=main_menu_kb(
            lang,
            settings.is_admin(user.telegram_id),
            has_active=active is not None,
        ),
    )


@router.message(Command("help"))
async def cmd_help(message: Message, user: User | None, lang: str) -> None:
    if user is None:
        await message.answer(t("common.help_text", lang))
        return
    await message.answer(t("common.help_text", lang), reply_markup=help_kb(lang))


@router.callback_query(F.data == "x:cancel")
async def cancel_callback(
    callback: CallbackQuery,
    state: FSMContext,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    await state.clear()
    await safe_answer(callback, t("common.cancelled", lang))
    if user is not None:
        active = await attempts_service.get_active_attempt(session, user.id)
        await edit_or_send(
            callback,
            render_main_menu(user, lang, active=active),
            main_menu_kb(
                lang,
                settings.is_admin(user.telegram_id),
                has_active=active is not None,
            ),
        )
        return
    await state.set_state(RegistrationStates.language)
    await edit_or_send(callback, t("reg.welcome", lang), language_kb("rl", lang))


@router.callback_query(F.data == "m:menu")
async def menu_callback(
    callback: CallbackQuery,
    state: FSMContext,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    if user is None:
        await safe_answer(callback, t("common.not_registered", lang), show_alert=True)
        return
    await state.clear()
    active = await attempts_service.get_active_attempt(session, user.id)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        render_main_menu(user, lang, active=active),
        main_menu_kb(
            lang,
            settings.is_admin(user.telegram_id),
            has_active=active is not None,
        ),
    )
