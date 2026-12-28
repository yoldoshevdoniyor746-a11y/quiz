from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config.settings import Settings
from app.database.models import User
from app.keyboards.common import cancel_kb
from app.keyboards.profile import profile_kb, profile_lang_kb
from app.middlewares.state import ClearStateMiddleware
from app.services import results as results_service
from app.services import users as users_service
from app.services.results import UserStats
from app.states import ProfileStates
from app.utils.i18n import LANGUAGE_LABELS, LANGUAGES, normalize_lang, t
from app.utils.render import fmt_pct
from app.utils.text import clean_name, esc
from app.utils.time import format_date
from app.utils.ui import edit_or_send, safe_answer, split_callback

router = Router(name="profile")
router.callback_query.middleware(ClearStateMiddleware())


def profile_text(user: User, stats: UserStats, lang: str, tz) -> str:
    username = (
        f"@{esc(user.username)}" if user.username else t("profile.username_none", lang)
    )
    lines = [
        t("profile.title", lang),
        "",
        t("profile.id", lang, id=user.public_id),
        t("profile.name", lang, name=esc(user.full_name)),
        t("profile.username", lang, username=username),
        t("profile.language", lang, language=LANGUAGE_LABELS.get(lang, lang)),
        t("profile.joined", lang, date=format_date(user.created_at, tz)),
        "",
        t(
            "profile.stats",
            lang,
            count=stats.total,
            avg=fmt_pct(stats.avg_percentage),
            best=fmt_pct(stats.best_percentage),
        ),
    ]
    return "\n".join(lines)


async def _send_profile(message: Message, session, user: User, lang: str, settings: Settings) -> None:
    stats = await results_service.user_stats(session, user.id)
    await message.answer(profile_text(user, stats, lang, settings.tz), reply_markup=profile_kb(lang))


async def _edit_profile(
    callback: CallbackQuery, session, user: User, lang: str, settings: Settings
) -> None:
    stats = await results_service.user_stats(session, user.id)
    await edit_or_send(callback, profile_text(user, stats, lang, settings.tz), profile_kb(lang))


@router.callback_query(F.data == "m:profile")
async def menu_profile(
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
    await safe_answer(callback)
    await _edit_profile(callback, session, user, lang, settings)


@router.callback_query(F.data == "prof:first")
async def ask_first_name(
    callback: CallbackQuery,
    state: FSMContext,
    user: User | None,
    lang: str,
) -> None:
    if user is None:
        await safe_answer(callback, t("common.not_registered", lang), show_alert=True)
        return
    await state.set_state(ProfileStates.first_name)
    await safe_answer(callback)
    await edit_or_send(callback, t("profile.ask_first", lang), cancel_kb(lang))


@router.callback_query(F.data == "prof:last")
async def ask_last_name(
    callback: CallbackQuery,
    state: FSMContext,
    user: User | None,
    lang: str,
) -> None:
    if user is None:
        await safe_answer(callback, t("common.not_registered", lang), show_alert=True)
        return
    await state.set_state(ProfileStates.last_name)
    await safe_answer(callback)
    await edit_or_send(callback, t("profile.ask_last", lang), cancel_kb(lang))


@router.callback_query(F.data == "prof:lang")
async def ask_profile_lang(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
) -> None:
    if user is None:
        await safe_answer(callback, t("common.not_registered", lang), show_alert=True)
        return
    await safe_answer(callback)
    await edit_or_send(callback, t("profile.choose_lang", lang), profile_lang_kb(lang, lang))


@router.callback_query(F.data.startswith("pl:"))
async def change_profile_lang(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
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
    await _edit_profile(callback, session, user, new_lang, settings)


@router.message(ProfileStates.first_name, F.text)
async def update_first_name(
    message: Message,
    state: FSMContext,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    if user is None:
        await state.clear()
        return
    cleaned = clean_name(message.text or "")
    if cleaned is None:
        await message.answer(t("profile.invalid_name", lang))
        return
    await users_service.update_profile(session, user, first_name=cleaned)
    await state.clear()
    await message.answer(t("profile.updated", lang))
    await _send_profile(message, session, user, lang, settings)


@router.message(ProfileStates.last_name, F.text)
async def update_last_name(
    message: Message,
    state: FSMContext,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    if user is None:
        await state.clear()
        return
    cleaned = clean_name(message.text or "")
    if cleaned is None:
        await message.answer(t("profile.invalid_name", lang))
        return
    await users_service.update_profile(session, user, last_name=cleaned)
    await state.clear()
    await message.answer(t("profile.updated", lang))
    await _send_profile(message, session, user, lang, settings)
