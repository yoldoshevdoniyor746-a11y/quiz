from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware
from aiogram.types import TelegramObject


class ClearStateMiddleware(BaseMiddleware):
    def __init__(self, *prefixes: str) -> None:
        self.prefixes = prefixes

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        state = data.get("state")
        callback_data = getattr(event, "data", None) or ""
        if state is not None and (not self.prefixes or callback_data.startswith(self.prefixes)):
            await state.clear()
        return await handler(event, data)
