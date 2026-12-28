from __future__ import annotations

import asyncio
import contextlib
import logging

from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.fsm.storage.redis import RedisStorage
from aiogram.types import BotCommand, BotCommandScopeAllPrivateChats, ErrorEvent
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.cache import BaseCache, MemoryCache, RedisCache
from app.config.settings import Settings, get_settings
from app.database.session import create_all, create_engine, create_session_factory
from app.handlers import (
    common,
    fallback,
    profile,
    rating,
    registration,
    settings as settings_handlers,
    tests,
)
from app.handlers.admin import router as admin_router
from app.keyboards.tests import result_kb
from app.middlewares import DbSessionMiddleware, ThrottlingMiddleware, UserMiddleware
from app.services import attempts as attempts_service
from app.utils.i18n import LANGUAGES, normalize_lang, t
from app.utils.logging import setup_logging
from app.utils.render import render_result_summary
from app.utils.time import utcnow

logger = logging.getLogger(__name__)


async def build_infra(settings: Settings) -> tuple[BaseCache, MemoryStorage | RedisStorage, Redis | None]:
    redis_url = settings.redis_url_clean
    if redis_url:
        client = Redis.from_url(redis_url, decode_responses=True)
        try:
            await client.ping()
            logger.info("Redis connected: %s", redis_url)
            return RedisCache(client), RedisStorage(redis=client), client
        except Exception:  # noqa: BLE001 - fall back to in-memory cache
            logger.warning("Redis is not available, using in-memory cache and FSM storage")
            with contextlib.suppress(Exception):
                await client.aclose()
    return MemoryCache(), MemoryStorage(), None


def setup_routers(dp: Dispatcher) -> None:
    dp.include_router(common.router)
    dp.include_router(registration.router)
    dp.include_router(admin_router)
    dp.include_router(tests.router)
    dp.include_router(rating.router)
    dp.include_router(profile.router)
    dp.include_router(settings_handlers.router)
    dp.include_router(fallback.router)


async def set_bot_commands(bot: Bot) -> None:
    for lang in LANGUAGES:
        commands = [
            BotCommand(command="start", description=t("common.cmd_start", lang)),
            BotCommand(command="menu", description=t("common.cmd_menu", lang)),
            BotCommand(command="help", description=t("common.cmd_help", lang)),
            BotCommand(command="cancel", description=t("common.cmd_cancel", lang)),
        ]
        try:
            await bot.set_my_commands(
                commands, scope=BotCommandScopeAllPrivateChats(language_code=lang)
            )
        except TelegramAPIError:
            logger.warning("Failed to set bot commands for language %s", lang, exc_info=True)


async def expiry_worker(
    bot: Bot,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
) -> None:
    interval = max(1.0, float(settings.expiry_poll_interval))
    while True:
        try:
            notices = await attempts_service.finalize_expired_attempts(
                session_factory, now=utcnow(), limit=50
            )
            for notice in notices:
                lang = normalize_lang(notice.language)
                try:
                    await bot.send_message(
                        notice.telegram_id,
                        t("flow.time_up_alert", lang)
                        + "\n\n"
                        + render_result_summary(notice.attempt, lang, settings.tz),
                        reply_markup=result_kb(notice.attempt.id, lang),
                    )
                except TelegramAPIError:
                    logger.warning(
                        "Failed to notify user %s about expired attempt %s",
                        notice.telegram_id,
                        notice.attempt.id,
                        exc_info=True,
                    )
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - keep the worker alive
            logger.exception("Expiry worker iteration failed")
        await asyncio.sleep(interval)


def build_error_handler(settings: Settings):
    async def handle_error(event: ErrorEvent) -> bool:
        logger.error("Unhandled error while processing update", exc_info=event.exception)
        lang = settings.default_lang
        try:
            update = event.update
            if update.callback_query is not None:
                await update.callback_query.answer(
                    t("common.error_generic", lang), show_alert=True
                )
            elif update.message is not None:
                await update.message.answer(t("common.error_generic", lang))
        except Exception:  # noqa: BLE001 - error handler must never raise
            logger.debug("Could not notify user about error", exc_info=True)
        return True

    return handle_error


async def main() -> None:
    settings = get_settings()
    setup_logging(settings.log_level)
    if not settings.bot_token:
        logger.error("BOT_TOKEN is not configured. Fill it in .env and restart.")
        raise SystemExit(1)

    cache, storage, redis_client = await build_infra(settings)
    engine = create_engine(settings)
    if settings.auto_create_tables:
        logger.warning("AUTO_CREATE_TABLES is enabled: running metadata.create_all()")
        await create_all(engine)
    session_factory = create_session_factory(engine)

    bot = Bot(
        token=settings.bot_token,
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher(
        storage=storage,
        settings=settings,
        session_factory=session_factory,
        cache=cache,
    )
    dp.update.outer_middleware(DbSessionMiddleware())
    dp.update.outer_middleware(UserMiddleware())
    dp.update.outer_middleware(ThrottlingMiddleware())
    setup_routers(dp)
    dp.errors.register(build_error_handler(settings))

    worker = asyncio.create_task(expiry_worker(bot, session_factory, settings))
    try:
        await set_bot_commands(bot)
        with contextlib.suppress(TelegramAPIError):
            await bot.delete_webhook(drop_pending_updates=True)
        logger.info("PRO TEST BOT started, polling...")
        await dp.start_polling(bot, allowed_updates=dp.resolve_used_update_types())
    finally:
        worker.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await worker
        with contextlib.suppress(Exception):
            await dp.storage.close()
        with contextlib.suppress(Exception):
            await cache.close()
        if redis_client is not None:
            with contextlib.suppress(Exception):
                await redis_client.aclose()
        await bot.session.close()
        await engine.dispose()
        logger.info("PRO TEST BOT stopped")


if __name__ == "__main__":
    asyncio.run(main())
