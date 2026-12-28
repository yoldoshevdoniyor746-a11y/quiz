from __future__ import annotations

from aiogram.filters import BaseFilter
from aiogram.types import TelegramObject

from app.config.settings import Settings
from app.database.models import User


class AdminFilter(BaseFilter):
    """Server-side administrator check. Never trust callback data or UI state."""

    async def __call__(
        self,
        event: TelegramObject,
        settings: Settings,
        user: User | None = None,
    ) -> bool:
        return bool(user is not None and settings.is_admin(user.telegram_id))
