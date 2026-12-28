from __future__ import annotations

import logging
from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramAPIError
from aiogram.types import TelegramObject, Update

from app.utils.i18n import t

logger = logging.getLogger(__name__)


class ThrottlingMiddleware(BaseMiddleware):
    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        settings = data["settings"]
        cache = data.get("cache")
        tg_user = data.get("event_from_user")
        limit = settings.throttle_limit
        if cache is None or tg_user is None or limit <= 0 or tg_user.is_bot:
            return await handler(event, data)

        try:
            count = await cache.incr(f"throttle:{tg_user.id}", settings.throttle_window)
        except Exception:  # pragma: no cover - cache outage should not block users
            logger.exception("Throttling cache failure")
            return await handler(event, data)

        if count > limit:
            update = event if isinstance(event, Update) else None
            bot = data.get("bot")
            lang = data.get("lang") or settings.default_lang
            if update is not None and update.callback_query is not None and bot is not None:
                try:
                    await bot.answer_callback_query(
                        update.callback_query.id,
                        text=t("common.rate_limited", lang),
                        show_alert=False,
                    )
                except TelegramAPIError:
                    pass
            return None
        return await handler(event, data)
