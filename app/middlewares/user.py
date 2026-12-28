from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramAPIError
from aiogram.types import TelegramObject, Update

from app.services import users as users_service
from app.utils.i18n import normalize_lang, t

logger = logging.getLogger(__name__)


class UserMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        settings = data["settings"]
        session = data["session"]
        data["user"] = None
        data["lang"] = settings.default_lang

        tg_user = data.get("event_from_user")
        if tg_user is None or tg_user.is_bot:
            return await handler(event, data)

        user = await users_service.get_by_telegram_id(session, tg_user.id)
        if user is not None:
            data["user"] = user
            data["lang"] = normalize_lang(user.language)

            username = tg_user.username[:64] if tg_user.username else None
            if user.username != username:
                user.username = username
                await session.commit()
            try:
                await users_service.touch_last_seen(session, user)
            except Exception:  # pragma: no cover - last seen must never break updates
                await session.rollback()
                logger.exception("Failed to update last_seen_at")
                user = await users_service.get_by_telegram_id(session, tg_user.id)
                data["user"] = user
                if user is None:
                    return await handler(event, data)

            if user.is_blocked:
                lang = data["lang"]
                update = event if isinstance(event, Update) else None
                bot = data.get("bot")
                try:
                    if update is not None and update.callback_query is not None and bot is not None:
                        await bot.answer_callback_query(
                            update.callback_query.id,
                            text=t("common.blocked", lang),
                            show_alert=True,
                        )
                    elif update is not None and update.message is not None and bot is not None:
                        await bot.send_message(update.message.chat.id, t("common.blocked", lang))
                except TelegramAPIError:
                    pass
                return None
        return await handler(event, data)
