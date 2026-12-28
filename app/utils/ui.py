from __future__ import annotations

import logging
from typing import Any

from aiogram.exceptions import TelegramBadRequest
from aiogram.types import CallbackQuery, InlineKeyboardMarkup

logger = logging.getLogger(__name__)


async def edit_or_send(
    callback: CallbackQuery, text: str, reply_markup: InlineKeyboardMarkup | None = None
) -> Any:
    """Edit the callback message; fall back to a new message when editing fails."""
    message = callback.message
    if message is not None:
        try:
            return await message.edit_text(text=text, reply_markup=reply_markup)
        except TelegramBadRequest as exc:
            if "message is not modified" in str(exc):
                return None
            logger.debug("edit_text failed, sending new message: %s", exc)
            try:
                return await message.answer(text=text, reply_markup=reply_markup)
            except TelegramBadRequest:
                pass
    return await callback.bot.send_message(
        chat_id=callback.from_user.id, text=text, reply_markup=reply_markup
    )


async def safe_answer(callback: CallbackQuery, text: str | None = None, show_alert: bool = False) -> None:
    try:
        await callback.answer(text=text, show_alert=show_alert)
    except TelegramBadRequest:
        pass


def parse_int(value: str | None, default: int | None = None) -> int | None:
    if value is None:
        return default
    try:
        return int(value)
    except (TypeError, ValueError):
        return default


def split_callback(data: str | None, maxsplit: int = -1) -> list[str]:
    return (data or "").split(":", maxsplit)
