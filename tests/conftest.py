from __future__ import annotations

import datetime
from types import SimpleNamespace

import pytest
import pytest_asyncio
from aiogram import Bot, Dispatcher
from aiogram.client.default import DefaultBotProperties
from aiogram.client.session.base import BaseSession
from aiogram.fsm.storage.memory import MemoryStorage
from aiogram.types import Update

from app.cache import MemoryCache
from app.config.settings import Settings
from app.database.session import create_all, create_engine, create_session_factory
from app.middlewares import DbSessionMiddleware, ThrottlingMiddleware, UserMiddleware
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
from app.services import catalog, questions as questions_service, users as users_service
from main import setup_routers

TOP_LEVEL_ROUTERS = (
    common.router,
    registration.router,
    admin_router,
    tests.router,
    rating.router,
    profile.router,
    settings_handlers.router,
    fallback.router,
)

BOT_TOKEN = "123456:AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA"
ADMIN_TG = 9001
USER_TG = 1001
BOT_TG = 777


class FakeSession(BaseSession):
    def __init__(self) -> None:
        super().__init__()
        self.calls: list = []

    async def make_request(self, bot, method, timeout=None):
        self.calls.append(method)
        name = method.__class__.__name__
        if name in {"AnswerCallbackQuery", "SetMyCommands", "DeleteWebhook", "GetMe"}:
            return True
        return None

    async def stream_content(self, *args, **kwargs):
        if False:  # pragma: no cover - empty async generator
            yield b""

    async def close(self) -> None:
        pass


class Harness:
    def __init__(self, dp: Dispatcher, bot: Bot) -> None:
        self.dp = dp
        self.bot = bot
        self._counter = 0
        self._now = int(datetime.datetime.now(datetime.timezone.utc).timestamp())

    def _next_id(self) -> int:
        self._counter += 1
        self._counter += 100
        return self._counter

    def _user(self, uid: int, first_name: str = "Ali", username: str | None = None) -> dict:
        payload = {
            "id": uid,
            "is_bot": False,
            "first_name": first_name,
            "language_code": "uz",
        }
        if username:
            payload["username"] = username
        return payload

    async def _feed(self, payload: dict) -> list:
        update_id = self._next_id()
        payload = {"update_id": update_id, **payload}
        update = Update.model_validate(payload, context={"bot": self.bot})
        before = len(self.bot.session.calls)
        await self.dp.feed_update(self.bot, update)
        return self.bot.session.calls[before:]

    async def message(
        self,
        uid: int,
        text: str,
        *,
        first_name: str = "Ali",
        username: str | None = None,
    ) -> list:
        message_id = self._next_id()
        return await self._feed(
            {
                "message": {
                    "message_id": message_id,
                    "date": self._now,
                    "chat": {"id": uid, "type": "private"},
                    "from": self._user(uid, first_name, username),
                    "text": text,
                }
            }
        )

    async def document(
        self,
        uid: int,
        *,
        file_name: str = "questions.csv",
        file_size: int | None = None,
        file_id: str = "file-1",
    ) -> list:
        message_id = self._next_id()
        document = {
            "file_id": file_id,
            "file_unique_id": f"uniq-{message_id}",
            "file_name": file_name,
        }
        if file_size is not None:
            document["file_size"] = file_size
        return await self._feed(
            {
                "message": {
                    "message_id": message_id,
                    "date": self._now,
                    "chat": {"id": uid, "type": "private"},
                    "from": self._user(uid, "Admin"),
                    "document": document,
                }
            }
        )

    async def click(self, uid: int, data: str) -> list:
        message_id = self._next_id()
        return await self._feed(
            {
                "callback_query": {
                    "id": f"cb-{message_id}",
                    "from": self._user(uid),
                    "chat_instance": "test-chat-instance",
                    "data": data,
                    "message": {
                        "message_id": message_id,
                        "date": self._now,
                        "chat": {"id": uid, "type": "private"},
                        "from": {"id": BOT_TG, "is_bot": True, "first_name": "TestBot"},
                        "text": "previous message",
                    },
                }
            }
        )


def outgoing_texts(calls: list) -> list[str]:
    result = []
    for call in calls:
        name = call.__class__.__name__
        if name in {"SendMessage", "EditMessageText"}:
            result.append(call.text or "")
        elif name == "SendDocument":
            result.append(call.caption or "")
    return result


def last_text(calls: list) -> str:
    texts = outgoing_texts(calls)
    return texts[-1] if texts else ""


def last_buttons(calls: list) -> list[str]:
    for call in reversed(calls):
        markup = getattr(call, "reply_markup", None)
        if markup is not None:
            rows = getattr(markup, "inline_keyboard", None)
            if rows is not None:
                return [button.callback_data for row in rows for button in row]
    return []


def alerts(calls: list) -> list[tuple[str | None, bool]]:
    return [
        (call.text, bool(call.show_alert))
        for call in calls
        if call.__class__.__name__ == "AnswerCallbackQuery"
    ]


def last_alert(calls: list) -> str | None:
    found = alerts(calls)
    return found[-1][0] if found else None


@pytest.fixture
def settings(tmp_path) -> Settings:
    db_file = (tmp_path / "test.sqlite3").as_posix()
    return Settings(
        _env_file=None,
        bot_token=BOT_TOKEN,
        admin_ids=str(ADMIN_TG),
        database_url=f"sqlite+aiosqlite:///{db_file}",
        redis_url="",
        default_language="uz",
        timezone="Asia/Tashkent",
        throttle_limit=100000,
        throttle_window=60,
        expiry_poll_interval=60,
        auto_create_tables=False,
    )


@pytest_asyncio.fixture
async def app(settings):
    engine = create_engine(settings)
    await create_all(engine)
    session_factory = create_session_factory(engine)
    cache = MemoryCache()
    storage = MemoryStorage()
    bot = Bot(token=settings.bot_token, default=DefaultBotProperties(), session=FakeSession())
    dp = Dispatcher(
        storage=storage,
        settings=settings,
        session_factory=session_factory,
        cache=cache,
    )
    dp.update.outer_middleware(DbSessionMiddleware())
    dp.update.outer_middleware(UserMiddleware())
    dp.update.outer_middleware(ThrottlingMiddleware())
    for router in TOP_LEVEL_ROUTERS:
        router._parent_router = None
    setup_routers(dp)
    env = SimpleNamespace(
        settings=settings,
        engine=engine,
        session_factory=session_factory,
        cache=cache,
        storage=storage,
        bot=bot,
        dp=dp,
    )
    try:
        yield env
    finally:
        await bot.session.close()
        await engine.dispose()


@pytest_asyncio.fixture
async def session(app):
    async with app.session_factory() as db:
        yield db


@pytest_asyncio.fixture
async def harness(app):
    return Harness(app.dp, app.bot)


@pytest_asyncio.fixture
async def seeded(app):
    async with app.session_factory() as db:
        user = await users_service.create_user(
            db,
            telegram_id=USER_TG,
            username="ali",
            first_name="Ali",
            last_name="Valiyev",
            language="uz",
        )
        admin = await users_service.create_user(
            db,
            telegram_id=ADMIN_TG,
            username="admin",
            first_name="Admin",
            last_name="Root",
            language="uz",
        )
        subject = await catalog.create_subject(db, "Matematika")
        category = await catalog.create_category(db, "Algebra")
        test = await catalog.create_test(
            db,
            title="Algebra test 1",
            subject_id=subject.id,
            category_id=category.id,
            time_limit_seconds=600,
            created_by=admin.id,
        )
        q1 = await questions_service.add_question(
            db,
            test_id=test.id,
            text="2 + 2 = ?",
            options=["3", "4", "5", "6"],
            correct_keys=["B"],
            multiple=False,
            explanation="4",
        )
        q2 = await questions_service.add_question(
            db,
            test_id=test.id,
            text="Tub sonlarni tanlang",
            options=["2", "3", "4", "6"],
            correct_keys=["A", "B"],
            multiple=True,
            explanation=None,
        )
        return SimpleNamespace(
            user_id=user.id,
            admin_id=admin.id,
            subject_id=subject.id,
            category_id=category.id,
            test_id=test.id,
            q1_id=q1.id,
            q2_id=q2.id,
        )
