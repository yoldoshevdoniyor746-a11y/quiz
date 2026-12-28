from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from app.database.models import User
from app.keyboards.profile import help_kb, settings_kb, settings_lang_kb
from app.middlewares.state import ClearStateMiddleware
from app.services import users as users_service
from app.utils.i18n import LANGUAGES, normalize_lang, t
from app.utils.ui import edit_or_send, safe_answer, split_callback

router = Router(name="settings")
router.callback_query.middleware(ClearStateMiddleware())


@router.callback_query(F.data == "m:settings")
async def menu_settings(
    callback: CallbackQuery, state: FSMContext, user: User | None, lang: str
) -> None:
    if user is None:
        await safe_answer(callback, t("common.not_registered", lang), show_alert=True)
        return
    await state.clear()
    await safe_answer(callback)
    await edit_or_send(callback, t("settings.title", lang), settings_kb(lang))


@router.callback_query(F.data == "set:lang")
async def ask_settings_lang(callback: CallbackQuery, user: User | None, lang: str) -> None:
    if user is None:
        await safe_answer(callback, t("common.not_registered", lang), show_alert=True)
        return
    await safe_answer(callback)
    await edit_or_send(
        callback, t("settings.choose_lang", lang), settings_lang_kb(lang, lang)
    )


@router.callback_query(F.data.startswith("lang:"))
async def change_settings_lang(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
) -> None:
    if user is None:
        await safe_answer(callback, t("common.not_registered", lang), show_alert=True)
        return
    parts = split_callback(callback.data or "")
    code = parts[1] if len(parts) > 1 else ""
    if code not in LANGUAGES:
        await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
        return
    new_lang = normalize_lang(code)
    await users_service.update_profile(session, user, language=new_lang)
    await safe_answer(callback, t("lang.changed", new_lang))
    await edit_or_send(callback, t("settings.title", new_lang), settings_kb(new_lang))


@router.callback_query(F.data == "set:help")
async def settings_help(callback: CallbackQuery, user: User | None, lang: str) -> None:
    if user is None:
        await safe_answer(callback, t("common.not_registered", lang), show_alert=True)
        return
    await safe_answer(callback)
    await edit_or_send(callback, t("common.help_text", lang), help_kb(lang))
