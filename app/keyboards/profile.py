from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup

from app.keyboards.common import back_to_menu_kb, btn, language_kb, markup
from app.utils.i18n import t


def profile_kb(lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [
                btn(t("profile.btn_edit_first", lang), "prof:first"),
                btn(t("profile.btn_edit_last", lang), "prof:last"),
            ],
            [btn(t("profile.btn_lang", lang), "prof:lang")],
            [btn(t("common.btn_menu", lang), "m:menu")],
        ]
    )


def profile_lang_kb(lang: str, current: str) -> InlineKeyboardMarkup:
    return language_kb("pl", lang, active_code=current, back_data="m:profile")


def profile_edit_kb(lang: str) -> InlineKeyboardMarkup:
    from app.keyboards.common import cancel_kb

    return cancel_kb(lang)


def settings_kb(lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [btn(t("settings.btn_lang", lang), "set:lang")],
            [btn(t("settings.btn_help", lang), "set:help")],
            [btn(t("common.btn_menu", lang), "m:menu")],
        ]
    )


def settings_lang_kb(lang: str, current: str) -> InlineKeyboardMarkup:
    return language_kb("lang", lang, active_code=current, back_data="m:settings")


def help_kb(lang: str) -> InlineKeyboardMarkup:
    return markup(
        [
            [
                btn(t("settings.btn_back", lang), "m:settings"),
                btn(t("common.btn_menu", lang), "m:menu"),
            ]
        ]
    )


def simple_menu_kb(lang: str) -> InlineKeyboardMarkup:
    return back_to_menu_kb(lang)
