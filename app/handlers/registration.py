from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import CommandStart
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config.settings import Settings
from app.database.models import User
from app.keyboards.common import language_kb, main_menu_kb
from app.services import attempts as attempts_service
from app.services import users as users_service
from app.states import RegistrationStates
from app.utils.i18n import LANGUAGES, normalize_lang, t
from app.utils.render import render_main_menu
from app.utils.text import clean_name, esc
from app.utils.ui import edit_or_send, safe_answer

router = Router(name="registration")


def detect_lang(language_code: str | None, settings: Settings) -> str:
    code = (language_code or "").lower()
    if code.startswith("ru"):
        return "ru"
    if code.startswith("en"):
        return "en"
    if code.startswith("uz"):
        return "uz"
    return settings.default_lang


@router.message(CommandStart())
async def cmd_start(
    message: Message,
    state: FSMContext,
    user: User | None,
    settings: Settings,
    session,
) -> None:
    await state.clear()
    if user is not None:
        lang = normalize_lang(user.language)
        active = await attempts_service.get_active_attempt(session, user.id)
        await message.answer(
            render_main_menu(user, lang, active=active),
            reply_markup=main_menu_kb(lang, settings.is_admin(user.telegram_id), has_active=active is not None),
        )
        return
    lang = detect_lang(message.from_user.language_code if message.from_user else None, settings)
    await state.set_state(RegistrationStates.language)
    await state.update_data(initial_lang=lang)
    await message.answer(t("reg.welcome", lang), reply_markup=language_kb("rl", lang))


@router.callback_query(F.data.startswith("rl:"))
async def choose_registration_language(
    callback: CallbackQuery,
    state: FSMContext,
    user: User | None,
    settings: Settings,
    session,
) -> None:
    code = (callback.data or "").split(":", 1)[1] if callback.data else ""
    if code not in LANGUAGES:
        await safe_answer(callback, t("common.unknown_callback"))
        return
    if user is not None:
        lang = normalize_lang(user.language)
        active = await attempts_service.get_active_attempt(session, user.id)
        is_admin = settings.is_admin(user.telegram_id)
        await safe_answer(callback)
        await edit_or_send(
            callback,
            render_main_menu(user, lang, is_admin=is_admin, active=active),
            main_menu_kb(lang, is_admin, has_active=active is not None),
        )
        return
    await state.set_state(RegistrationStates.first_name)
    await state.update_data(language=code, first_name=None)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        t("reg.ask_first_name", code) + "\n\n" + t("common.cancel_hint", code),
    )


@router.message(RegistrationStates.first_name, F.text)
async def registration_first_name(
    message: Message, state: FSMContext, user: User | None, settings: Settings
) -> None:
    data = await state.get_data()
    lang = normalize_lang(data.get("language"))
    if user is not None:
        await state.clear()
        await message.answer(
            render_main_menu(user, lang),
            reply_markup=main_menu_kb(lang, settings.is_admin(user.telegram_id)),
        )
        return
    cleaned = clean_name(message.text or "")
    if cleaned is None:
        await message.answer(t("reg.invalid_name", lang))
        return
    await state.update_data(first_name=cleaned)
    await state.set_state(RegistrationStates.last_name)
    await message.answer(t("reg.ask_last_name", lang) + "\n\n" + t("common.cancel_hint", lang))


@router.message(RegistrationStates.last_name, F.text)
async def registration_last_name(
    message: Message,
    state: FSMContext,
    user: User | None,
    settings: Settings,
    session,
) -> None:
    data = await state.get_data()
    lang = normalize_lang(data.get("language"))
    if user is not None:
        await state.clear()
        await message.answer(
            render_main_menu(user, lang),
            reply_markup=main_menu_kb(lang, settings.is_admin(user.telegram_id)),
        )
        return
    cleaned = clean_name(message.text or "")
    if cleaned is None:
        await message.answer(t("reg.invalid_name", lang))
        return
    first_name = data.get("first_name")
    if not first_name:
        await state.set_state(RegistrationStates.first_name)
        await message.answer(t("reg.ask_first_name", lang) + "\n\n" + t("common.cancel_hint", lang))
        return
    tg_user = message.from_user
    if tg_user is None:
        return
    username = tg_user.username[:64] if tg_user.username else None
    created = await users_service.create_user(
        session,
        telegram_id=tg_user.id,
        username=username,
        first_name=first_name,
        last_name=cleaned,
        language=lang,
    )
    await state.clear()
    await message.answer(
        t("reg.done", lang, name=esc(created.full_name), public_id=created.public_id),
        reply_markup=main_menu_kb(lang, settings.is_admin(created.telegram_id)),
    )


@router.message(RegistrationStates.language)
async def registration_language_hint(message: Message, state: FSMContext) -> None:
    data = await state.get_data()
    lang = normalize_lang(data.get("initial_lang"))
    await message.answer(t("lang.choose", lang), reply_markup=language_kb("rl", lang))
