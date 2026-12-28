from __future__ import annotations

import asyncio
import contextlib
import io
from datetime import timedelta
from types import SimpleNamespace

from aiogram.types import ErrorEvent, Update
from sqlalchemy import select

from app.cache import MemoryCache
from app.database.models import Category, Question, Subject
from app.database.models import Test as TestModel
from app.database.models import User
from app.middlewares import ThrottlingMiddleware
from app.services import attempts as attempts_service
from app.services import catalog
from app.services import questions as questions_service
from app.services import users as users_service
from app.utils.i18n import t
from app.utils.time import utcnow
from conftest import (
    ADMIN_TG,
    USER_TG,
    alerts,
    last_alert,
    last_buttons,
    last_text,
    outgoing_texts,
)
from main import build_error_handler, build_infra, expiry_worker, set_bot_commands


def assert_short_callbacks(calls: list) -> None:
    for call in calls:
        markup = getattr(call, "reply_markup", None)
        rows = getattr(markup, "inline_keyboard", None) or []
        for row in rows:
            for button in row:
                data = button.callback_data
                if data:
                    assert len(data.encode("utf-8")) <= 64, data


async def _db_user(app, user_id: int) -> User:
    async with app.session_factory() as db:
        user = await users_service.get_by_id(db, user_id)
        assert user is not None
        return user


async def _db_user_by_tg(app, telegram_id: int) -> User:
    async with app.session_factory() as db:
        user = await users_service.get_by_telegram_id(db, telegram_id)
        assert user is not None
        return user


async def _create_finished_attempt(app, user_id: int, test_id: int):
    async with app.session_factory() as db:
        user = await users_service.get_by_id(db, user_id)
    outcome = await attempts_service.start_attempt(app.session_factory, app.cache, user, test_id)
    assert outcome.status == "started"
    attempt_id = outcome.attempt.id
    async with app.session_factory() as db:
        attempt = await attempts_service.get_attempt(db, user_id, attempt_id)
        for item in attempts_service.ordered_items(attempt):
            for key in item.correct_keys:
                answer = await attempts_service.answer_option(db, user_id, attempt_id, item.id, key)
                assert answer.status == "ok"
        finished = await attempts_service.finish_attempt(db, user_id, attempt_id)
        assert finished.status == "ok"
        return finished.attempt


async def test_registration_menu_and_guards(harness, app, seeded):
    calls = await harness.message(5000, "/start")
    assert last_text(calls) == t("reg.welcome", "uz")
    assert {"rl:uz", "rl:ru", "rl:en"} <= set(last_buttons(calls))

    calls = await harness.click(5000, "rl:en")
    assert t("reg.ask_first_name", "en") in last_text(calls)
    calls = await harness.message(5000, "123")
    assert last_text(calls) == t("reg.invalid_name", "en")
    calls = await harness.message(5000, " John ")
    assert t("reg.ask_last_name", "en") in last_text(calls)
    calls = await harness.message(5000, "Doe")
    created = await _db_user_by_tg(app, 5000)
    assert created.full_name == "John Doe"
    assert created.language == "en"
    assert (
        t("reg.done", "en", name=created.full_name, public_id=created.public_id)
        == last_text(calls)
    )
    assert "m:test" in last_buttons(calls)
    assert "m:admin" not in last_buttons(calls)
    assert_short_callbacks(calls)

    calls = await harness.message(5000, "/start")
    assert t("menu.title", "en").split("\n")[0] in last_text(calls)
    assert "m:admin" not in last_buttons(calls)

    calls = await harness.click(5000, "m:admin")
    assert last_alert(calls) == t("common.no_permission", "en")
    assert alerts(calls)[-1][1] is True

    calls = await harness.message(5000, "/admin")
    assert last_text(calls) == t("common.no_permission", "en")

    calls = await harness.message(5000, "/help")
    assert last_text(calls) == t("common.help_text", "en")

    calls = await harness.message(5000, "not a command")
    assert t("menu.title", "en").split("\n")[0] in last_text(calls)
    calls = await harness.click(5000, "zz:unknown")
    assert last_alert(calls) == t("common.unknown_callback", "en")
    assert alerts(calls)[-1][1] is False

    calls = await harness.message(5001, "/start")
    assert last_text(calls) == t("reg.welcome", "uz")
    calls = await harness.message(5001, "/cancel")
    assert last_text(calls) == t("common.cancelled", "uz")
    calls = await harness.message(5001, "salom")
    assert last_text(calls) == t("common.not_registered", "uz")
    calls = await harness.click(5001, "m:test")
    assert last_alert(calls) == t("common.not_registered", "uz")


async def test_user_test_flow(harness, app, seeded):
    all_calls = []
    calls = await harness.click(USER_TG, "m:menu")
    assert t("menu.title", "uz").split("\n")[0] in last_text(calls)
    assert "m:admin" not in last_buttons(calls)
    all_calls.extend(calls)

    calls = await harness.click(USER_TG, "m:test")
    assert t("tests.title", "uz") in last_text(calls)
    assert f"t:view:{seeded.test_id}:0:0" in last_buttons(calls)
    all_calls.extend(calls)

    calls = await harness.click(USER_TG, f"t:view:{seeded.test_id}:0:0")
    assert "Algebra test 1" in last_text(calls)
    assert f"t:start:{seeded.test_id}" in last_buttons(calls)
    all_calls.extend(calls)

    calls = await harness.click(USER_TG, f"t:start:{seeded.test_id}")
    async with app.session_factory() as db:
        attempt = await attempts_service.get_active_attempt(db, seeded.user_id)
        assert attempt is not None
        attempt_id = attempt.id
        ordered = attempts_service.ordered_items(attempt)
        items = [(item.id, list(item.correct_keys)) for item in ordered]
        question_texts = [item.question_text for item in ordered]
    assert question_texts[0] in last_text(calls)
    all_calls.extend(calls)
    assert_short_callbacks(calls)

    for item_id, keys in items:
        for key in keys:
            calls = await harness.click(USER_TG, f"a:{attempt_id}:{item_id}:{key}")
            all_calls.extend(calls)
            assert_short_callbacks(calls)
            assert last_alert(calls) in {t("flow.saved_toast", "uz"), None}

    calls = await harness.click(USER_TG, f"f:{attempt_id}")
    assert t("flow.confirm_finish", "uz", title="Algebra test 1", answered=2, unanswered=0) == last_text(calls)
    assert f"fy:{attempt_id}" in last_buttons(calls)
    all_calls.extend(calls)

    calls = await harness.click(USER_TG, f"fy:{attempt_id}")
    assert t("result.title", "uz") in last_text(calls)
    assert t("result.test", "uz", title="Algebra test 1") in last_text(calls)
    assert t("result.percent", "uz", percentage="100") in last_text(calls)
    assert f"ra:{attempt_id}:0" in last_buttons(calls)
    assert last_alert(calls) == t("flow.finished_toast", "uz")
    all_calls.extend(calls)
    assert_short_callbacks(calls)

    calls = await harness.click(USER_TG, f"ra:{attempt_id}:0")
    assert t("flow.analysis_header", "uz", number=1, total=2) in last_text(calls)
    assert f"ra:{attempt_id}:1" in last_buttons(calls)
    all_calls.extend(calls)
    calls = await harness.click(USER_TG, f"ra:{attempt_id}:1")
    assert t("flow.analysis_header", "uz", number=2, total=2) in last_text(calls)
    assert f"r:{attempt_id}" in last_buttons(calls)
    all_calls.extend(calls)
    calls = await harness.click(USER_TG, f"r:{attempt_id}")
    assert t("result.title", "uz") in last_text(calls)
    all_calls.extend(calls)

    calls = await harness.click(USER_TG, "h:0")
    assert t("history.title", "uz") in last_text(calls)
    assert f"r:{attempt_id}" in last_buttons(calls)
    all_calls.extend(calls)

    calls = await harness.click(USER_TG, "m:results")
    assert t("results.title", "uz") in last_text(calls)
    assert f"r:{attempt_id}" in last_buttons(calls)
    all_calls.extend(calls)
    assert_short_callbacks(all_calls)

    async with app.session_factory() as db:
        loaded = await attempts_service.get_attempt(db, seeded.user_id, attempt_id)
        assert loaded.status == "completed"
        assert loaded.percentage == 100.0

    # Active attempt can be resumed from the main menu and navigated.
    calls = await harness.click(USER_TG, f"t:view:{seeded.test_id}:0:0")
    calls = await harness.click(USER_TG, f"t:start:{seeded.test_id}")
    async with app.session_factory() as db:
        active = await attempts_service.get_active_attempt(db, seeded.user_id)
        assert active is not None
        active_id = active.id
        active_texts = [item.question_text for item in attempts_service.ordered_items(active)]
    calls = await harness.click(USER_TG, "m:menu")
    assert "att:open" in last_buttons(calls)
    calls = await harness.click(USER_TG, "att:open")
    assert active_texts[0] in last_text(calls)
    assert f"a:{active_id}:" in " ".join(last_buttons(calls))
    calls = await harness.click(USER_TG, f"n:{active_id}:1")
    assert active_texts[1] in last_text(calls)
    calls = await harness.click(USER_TG, f"n:{active_id}:-1")
    assert active_texts[0] in last_text(calls)


async def test_profile_settings_rating(harness, app, seeded):
    calls = await harness.click(USER_TG, "m:profile")
    assert t("profile.title", "uz") in last_text(calls)
    calls = await harness.click(USER_TG, "prof:first")
    assert last_text(calls) == t("profile.ask_first", "uz")
    calls = await harness.message(USER_TG, "x")
    assert last_text(calls) == t("profile.invalid_name", "uz")
    calls = await harness.message(USER_TG, "  Aziz  ")
    assert t("profile.updated", "uz") in outgoing_texts(calls)
    assert (await _db_user(app, seeded.user_id)).first_name == "Aziz"

    calls = await harness.click(USER_TG, "prof:last")
    calls = await harness.message(USER_TG, "Karimov")
    assert (await _db_user(app, seeded.user_id)).last_name == "Karimov"

    calls = await harness.click(USER_TG, "m:settings")
    assert last_text(calls) == t("settings.title", "uz")
    calls = await harness.click(USER_TG, "set:lang")
    assert last_text(calls) == t("settings.choose_lang", "uz")
    calls = await harness.click(USER_TG, "lang:en")
    assert (await _db_user(app, seeded.user_id)).language == "en"
    assert last_text(calls) == t("settings.title", "en")

    calls = await harness.message(USER_TG, "/menu")
    assert t("menu.title", "en").split("\n")[0] in last_text(calls)
    calls = await harness.message(USER_TG, "/help")
    assert last_text(calls) == t("common.help_text", "en")

    calls = await harness.click(USER_TG, "m:rating")
    assert last_text(calls)
    assert "rt:all:10:0" in last_buttons(calls)
    assert_short_callbacks(calls)
    for data in ("rt:all:10:0", "rt:week:100:0", "rt:best:0", "rt:subs:0"):
        calls = await harness.click(USER_TG, data)
        assert last_text(calls)
        assert_short_callbacks(calls)
    calls = await harness.click(USER_TG, f"rt:sub:{seeded.subject_id}:10:0")
    assert last_text(calls)
    assert_short_callbacks(calls)


async def test_blocked_user_is_ignored(harness, app, seeded):
    async with app.session_factory() as db:
        user = await users_service.get_by_id(db, seeded.user_id)
        await users_service.set_blocked(db, user, True)

    calls = await harness.message(USER_TG, "/start")
    assert last_text(calls) == t("common.blocked", "uz")
    calls = await harness.click(USER_TG, "m:menu")
    assert last_alert(calls) == t("common.blocked", "uz")


async def test_admin_subjects_categories_users(harness, app, seeded):
    calls = await harness.message(ADMIN_TG, "/admin")
    assert t(
        "ad.panel_title", "uz", users=2, tests=1, questions=2, attempts=0
    ) == last_text(calls)
    assert {"ad:stats", "ad:users:0", "ad:subs:0", "ad:cats:0", "ad:tests:0", "ad:qs:0"} <= set(last_buttons(calls))
    assert_short_callbacks(calls)
    panel_calls = await harness.click(ADMIN_TG, "m:admin")
    assert last_text(panel_calls) == last_text(calls)
    panel_calls = await harness.click(ADMIN_TG, "ad:panel")
    assert last_text(panel_calls) == last_text(calls)

    calls = await harness.click(ADMIN_TG, "ad:stats")
    assert t("ad.stats_title", "uz") in last_text(calls)

    calls = await harness.click(ADMIN_TG, "ad:subs:0")
    assert t("ad.subjects_title", "uz", total=1) in last_text(calls)
    assert "ad:subj:add" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, "ad:subj:add")
    assert last_text(calls) == t("ad.ask_subject_name", "uz")
    calls = await harness.message(ADMIN_TG, "  Fizika  ")
    assert t("ad.subject_created", "uz", name="Fizika") in last_text(calls)
    async with app.session_factory() as db:
        subject = await db.scalar(select(Subject).where(Subject.name == "Fizika"))
    assert subject is not None
    subject_id = subject.id

    calls = await harness.click(ADMIN_TG, f"ad:subj:{subject_id}")
    assert "Fizika" in last_text(calls)
    assert f"ad:subj:ren:{subject_id}" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, f"ad:subj:ren:{subject_id}")
    calls = await harness.message(ADMIN_TG, "Fizika 2")
    assert t("ad.subject_renamed", "uz") in last_text(calls)
    assert "Fizika 2" in last_text(calls)
    async with app.session_factory() as db:
        assert (await catalog.get_subject(db, subject_id)).name == "Fizika 2"

    calls = await harness.click(ADMIN_TG, "ad:subj:add")
    calls = await harness.message(ADMIN_TG, "matematika")
    assert last_text(calls) == t("ad.subject_exists", "uz")

    calls = await harness.click(ADMIN_TG, f"ad:subj:del:{seeded.subject_id}")
    assert f"ad:subj:dely:{seeded.subject_id}" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, f"ad:subj:dely:{seeded.subject_id}")
    assert last_alert(calls) == t("ad.subject_has_tests", "uz")

    calls = await harness.click(ADMIN_TG, f"ad:subj:del:{subject_id}")
    calls = await harness.click(ADMIN_TG, f"ad:subj:dely:{subject_id}")
    assert last_alert(calls) == t("ad.subject_deleted", "uz")
    async with app.session_factory() as db:
        assert await catalog.get_subject(db, subject_id) is None
    calls = await harness.click(ADMIN_TG, "ad:subj:99999")
    assert last_alert(calls) == t("ad.subject_not_found", "uz")

    calls = await harness.click(ADMIN_TG, "ad:cats:0")
    assert "ad:cat:add" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, "ad:cat:add")
    assert last_text(calls) == t("ad.ask_category_name", "uz")
    calls = await harness.message(ADMIN_TG, "Geometriya")
    assert t("ad.category_created", "uz", name="Geometriya") in last_text(calls)
    async with app.session_factory() as db:
        category = await db.scalar(select(Category).where(Category.name == "Geometriya"))
    assert category is not None
    category_id = category.id
    calls = await harness.click(ADMIN_TG, f"ad:cat:{category_id}")
    assert "Geometriya" in last_text(calls)
    calls = await harness.click(ADMIN_TG, f"ad:cat:ren:{category_id}")
    calls = await harness.message(ADMIN_TG, "Geometriya 2")
    assert t("ad.category_renamed", "uz") in last_text(calls)
    calls = await harness.click(ADMIN_TG, "ad:cat:add")
    calls = await harness.message(ADMIN_TG, "algebra")
    assert last_text(calls) == t("ad.category_exists", "uz")
    calls = await harness.click(ADMIN_TG, f"ad:cat:dely:{seeded.category_id}")
    assert last_alert(calls) == t("ad.category_has_tests", "uz")
    calls = await harness.click(ADMIN_TG, f"ad:cat:del:{category_id}")
    calls = await harness.click(ADMIN_TG, f"ad:cat:dely:{category_id}")
    assert last_alert(calls) == t("ad.category_deleted", "uz")
    async with app.session_factory() as db:
        assert await catalog.get_category(db, category_id) is None
    calls = await harness.click(ADMIN_TG, "ad:cat:99999")
    assert last_alert(calls) == t("ad.category_not_found", "uz")

    calls = await harness.click(ADMIN_TG, "ad:users:0")
    assert t("ad.users_title", "uz", total=2) in last_text(calls)
    assert f"ad:user:{seeded.user_id}:0" in last_buttons(calls)
    assert_short_callbacks(calls)
    calls = await harness.click(ADMIN_TG, f"ad:user:{seeded.user_id}:0")
    assert "Ali Valiyev" in last_text(calls)
    assert f"ad:ublk:{seeded.user_id}:0" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, f"ad:ublk:{seeded.user_id}:0")
    assert last_alert(calls) == t("ad.user_blocked", "uz")
    assert (await _db_user(app, seeded.user_id)).is_blocked is True
    calls = await harness.click(ADMIN_TG, f"ad:ublk:{seeded.user_id}:0")
    assert last_alert(calls) == t("ad.user_unblocked", "uz")
    assert (await _db_user(app, seeded.user_id)).is_blocked is False
    calls = await harness.click(ADMIN_TG, f"ad:ublk:{seeded.admin_id}:0")
    assert last_alert(calls) == t("ad.cannot_block_admin", "uz")
    assert (await _db_user(app, seeded.admin_id)).is_blocked is False
    calls = await harness.click(ADMIN_TG, "ad:user:99999:0")
    assert last_alert(calls) == t("ad.user_not_found", "uz")
    calls = await harness.click(ADMIN_TG, "ad:user:notanid:0")
    assert last_alert(calls) == t("ad.user_not_found", "uz")


async def test_admin_test_and_question_flow(harness, app, seeded):
    calls = await harness.click(ADMIN_TG, "ad:tests:0")
    assert "ad:test:add" in last_buttons(calls)
    assert f"ad:test:{seeded.test_id}" in last_buttons(calls)

    calls = await harness.click(ADMIN_TG, "ad:test:add")
    assert last_text(calls) == t("ad.ask_test_title", "uz")
    calls = await harness.message(ADMIN_TG, "x")
    assert last_text(calls) == t("ad.test_title_invalid", "uz")
    calls = await harness.message(ADMIN_TG, "  Fizika testi  ")
    assert last_text(calls) == t("ad.choose_subject", "uz")
    assert f"tc:subj:{seeded.subject_id}" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, f"tc:subj:{seeded.subject_id}")
    assert last_text(calls) == t("ad.choose_category", "uz")
    assert f"tc:cat:{seeded.category_id}" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, f"tc:cat:{seeded.category_id}")
    assert last_text(calls) == t("ad.ask_test_time", "uz")
    calls = await harness.message(ADMIN_TG, "0")
    assert last_text(calls) == t("ad.invalid_time", "uz")
    calls = await harness.message(ADMIN_TG, "30")
    assert last_text(calls) == t("ad.ask_test_from", "uz")
    assert "tc:skipfrom" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, "tc:skipfrom")
    assert last_text(calls) == t("ad.ask_test_to", "uz")
    calls = await harness.click(ADMIN_TG, "tc:skipto")
    assert t("ad.test_created", "uz", title="Fizika testi") in last_text(calls)
    async with app.session_factory() as db:
        test = await db.scalar(select(TestModel).where(TestModel.title == "Fizika testi"))
    assert test is not None
    test_id = test.id
    assert test.subject_id == seeded.subject_id
    assert test.category_id == seeded.category_id
    assert test.time_limit_seconds == 1800
    assert test.created_by == seeded.admin_id
    assert test.available_from is None and test.available_until is None

    calls = await harness.click(ADMIN_TG, "tc:subj:99999")
    assert last_alert(calls) == t("common.unknown_callback", "uz")

    calls = await harness.click(ADMIN_TG, f"ad:qadd:{test_id}")
    assert last_text(calls) == t("ad.ask_q_text", "uz")
    calls = await harness.message(ADMIN_TG, "ab")
    assert last_text(calls) == t("ad.q_text_invalid", "uz")
    calls = await harness.message(ADMIN_TG, "Birinchi savol")
    assert t("ad.ask_q_option", "uz", text="Birinchi savol", key="A") == last_text(calls)
    calls = await harness.message(ADMIN_TG, "A1")
    calls = await harness.message(ADMIN_TG, "A1")
    assert last_text(calls) == t("ad.q_option_invalid", "uz")
    calls = await harness.message(ADMIN_TG, "B1")
    calls = await harness.message(ADMIN_TG, "C1")
    calls = await harness.message(ADMIN_TG, "D1")
    assert "Birinchi savol" in last_text(calls)
    assert {"qc:type:single", "qc:type:multi"} <= set(last_buttons(calls))
    calls = await harness.click(ADMIN_TG, "qc:type:single")
    assert {"qc:opt:A", "qc:opt:B", "qc:opt:C", "qc:opt:D", "qc:confirm"} <= set(last_buttons(calls))
    calls = await harness.click(ADMIN_TG, "qc:confirm")
    assert last_alert(calls) == t("ad.q_correct_empty", "uz")
    calls = await harness.click(ADMIN_TG, "qc:opt:B")
    calls = await harness.click(ADMIN_TG, "qc:confirm")
    assert last_text(calls) == t("ad.q_expl_prompt", "uz")
    assert "qc:skipexpl" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, "qc:skipexpl")
    assert t("ad.question_created", "uz") in last_text(calls)
    async with app.session_factory() as db:
        question = await db.scalar(select(Question).where(Question.text == "Birinchi savol"))
        assert question is not None
        loaded = await questions_service.load_question(db, question.id)
    qid = question.id
    assert [option.text for option in loaded.options] == ["A1", "B1", "C1", "D1"]
    assert [option.is_correct for option in loaded.options] == [False, True, False, False]
    assert loaded.multiple is False
    assert loaded.explanation is None
    assert f"ad:q:{qid}:0" in last_buttons(calls)

    calls = await harness.click(ADMIN_TG, f"ad:q:{qid}:0")
    assert "Birinchi savol" in last_text(calls)
    calls = await harness.click(ADMIN_TG, f"qe:text:{qid}:0")
    calls = await harness.message(ADMIN_TG, "Tahrirlangan savol")
    assert t("ad.question_updated", "uz") in last_text(calls)
    async with app.session_factory() as db:
        assert (await questions_service.load_question(db, qid)).text == "Tahrirlangan savol"

    calls = await harness.click(ADMIN_TG, f"qe:opt:{qid}:A:0")
    calls = await harness.message(ADMIN_TG, "A2")
    async with app.session_factory() as db:
        loaded = await questions_service.load_question(db, qid)
        assert [option.text for option in loaded.options][0] == "A2"

    calls = await harness.click(ADMIN_TG, f"qe:expl:{qid}:0")
    calls = await harness.message(ADMIN_TG, "Izoh matni")
    async with app.session_factory() as db:
        assert (await questions_service.load_question(db, qid)).explanation == "Izoh matni"
    calls = await harness.click(ADMIN_TG, f"qe:expl:{qid}:0")
    calls = await harness.message(ADMIN_TG, "-")
    async with app.session_factory() as db:
        assert (await questions_service.load_question(db, qid)).explanation is None

    calls = await harness.click(ADMIN_TG, f"qe:correct:{qid}:0")
    assert "qe:copt:A" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, "qe:ctoggle")
    calls = await harness.click(ADMIN_TG, "qe:copt:A")
    calls = await harness.click(ADMIN_TG, "qe:csave")
    assert last_alert(calls) == t("ad.question_updated", "uz")
    async with app.session_factory() as db:
        loaded = await questions_service.load_question(db, qid)
        assert loaded.multiple is True
        assert [option.is_correct for option in loaded.options] == [True, True, False, False]

    calls = await harness.click(ADMIN_TG, f"qe:del:{qid}:0")
    assert f"qe:dely:{qid}:0" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, f"qe:dely:{qid}:0")
    assert last_alert(calls) == t("ad.question_deleted", "uz")
    async with app.session_factory() as db:
        assert await db.scalar(select(Question).where(Question.id == qid)) is None
        assert (await questions_service.list_questions(db, test_id)) == []

    calls = await harness.click(ADMIN_TG, f"ad:te:title:{test_id}")
    assert last_text(calls) == t("ad.ask_test_title_edit", "uz")
    calls = await harness.message(ADMIN_TG, "Fizika yangi")
    assert t("ad.updated", "uz") in last_text(calls)
    calls = await harness.click(ADMIN_TG, f"ad:te:time:{test_id}")
    calls = await harness.message(ADMIN_TG, "45")
    async with app.session_factory() as db:
        test = await catalog.get_test(db, test_id)
        assert test.title == "Fizika yangi"
        assert test.time_limit_seconds == 2700

    calls = await harness.click(ADMIN_TG, f"ad:te:from:{test_id}")
    calls = await harness.message(ADMIN_TG, "2027-01-01 10:00")
    async with app.session_factory() as db:
        assert (await catalog.get_test(db, test_id)).available_from is not None
    calls = await harness.click(ADMIN_TG, f"ad:te:from:{test_id}")
    calls = await harness.click(ADMIN_TG, "te:skipfrom")
    async with app.session_factory() as db:
        assert (await catalog.get_test(db, test_id)).available_from is None

    calls = await harness.click(ADMIN_TG, f"ad:te:to:{test_id}")
    calls = await harness.click(ADMIN_TG, "te:skipto")
    async with app.session_factory() as db:
        assert (await catalog.get_test(db, test_id)).available_until is None

    calls = await harness.click(ADMIN_TG, f"ad:te:to:{test_id}")
    calls = await harness.message(ADMIN_TG, "not a date")
    assert last_text(calls) == t("ad.invalid_datetime", "uz")
    calls = await harness.message(ADMIN_TG, "2020-01-01")
    assert t("ad.updated", "uz") in last_text(calls)
    async with app.session_factory() as db:
        assert (await catalog.get_test(db, test_id)).available_until is not None
    calls = await harness.click(ADMIN_TG, f"ad:te:from:{test_id}")
    calls = await harness.message(ADMIN_TG, "2027-01-01 10:00")
    assert last_text(calls) == t("ad.invalid_window", "uz")
    calls = await harness.message(ADMIN_TG, "-")
    assert t("ad.updated", "uz") in last_text(calls)

    calls = await harness.click(ADMIN_TG, f"ad:te:subj:{test_id}")
    assert f"te:subj:{seeded.subject_id}" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, f"te:subj:{seeded.subject_id}")
    calls = await harness.click(ADMIN_TG, f"ad:te:cat:{test_id}")
    calls = await harness.click(ADMIN_TG, f"te:cat:{seeded.category_id}")

    calls = await harness.click(ADMIN_TG, f"ad:te:toggle:{test_id}")
    assert last_alert(calls) == t("ad.test_active_off", "uz")
    async with app.session_factory() as db:
        assert (await catalog.get_test(db, test_id)).is_active is False
    calls = await harness.click(ADMIN_TG, f"ad:te:toggle:{test_id}")
    assert last_alert(calls) == t("ad.test_active_on", "uz")
    async with app.session_factory() as db:
        assert (await catalog.get_test(db, test_id)).is_active is True

    calls = await harness.click(ADMIN_TG, f"ad:test:{test_id}")
    assert "Fizika yangi" in last_text(calls)
    assert_short_callbacks(calls)
    calls = await harness.click(ADMIN_TG, f"ad:te:del:{test_id}")
    assert f"ad:te:dely:{test_id}" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, f"ad:te:dely:{test_id}")
    assert last_alert(calls) == t("ad.test_deleted", "uz")
    async with app.session_factory() as db:
        assert await catalog.get_test(db, test_id) is None
    calls = await harness.click(ADMIN_TG, "ad:test:99999")
    assert last_alert(calls) == t("ad.test_not_found", "uz")
    calls = await harness.click(ADMIN_TG, "ad:q:99999:0")
    assert last_alert(calls) == t("ad.question_not_found", "uz")


async def test_admin_import_export(harness, app, seeded, monkeypatch):
    calls = await harness.click(ADMIN_TG, "ad:export")
    assert last_text(calls) == t("ad.export_title", "uz")
    calls = await harness.click(ADMIN_TG, "ad:exp:xlsx")
    assert last_alert(calls) == t("ad.export_empty", "uz")
    calls = await harness.click(ADMIN_TG, "ad:exp:bad")
    assert last_alert(calls) == t("common.unknown_callback", "uz")

    calls = await harness.click(ADMIN_TG, "ad:import:0")
    assert t("ad.import_title", "uz") in last_text(calls)
    assert f"ad:imp:{seeded.test_id}" in last_buttons(calls)
    assert_short_callbacks(calls)
    calls = await harness.click(ADMIN_TG, f"ad:imp:{seeded.test_id}")
    assert "Algebra test 1" in last_text(calls)
    calls = await harness.message(ADMIN_TG, "not a file")
    assert last_text(calls) == t("ad.import_send_file", "uz")

    csv_data = (
        "Question,Option_A,Option_B,Option_C,Option_D,Correct,Explanation\n"
        "Import savol,1,2,3,4,B,izoh\n"
        ",1,2,3,4,A,\n"
    ).encode("utf-8")

    async def fake_download(document, *args, **kwargs):
        return io.BytesIO(csv_data)

    monkeypatch.setattr(app.bot, "download", fake_download)
    calls = await harness.document(ADMIN_TG, file_name="questions.csv", file_size=len(csv_data))
    assert "Import oldindan ko'rinishi" in last_text(calls)
    assert "Yaroqli savollar: <b>1</b>" in last_text(calls)
    buttons = last_buttons(calls)
    confirm_buttons = [data for data in buttons if data.startswith("ad:impy:")]
    assert len(confirm_buttons) == 1
    async with app.session_factory() as db:
        before_count = len(await questions_service.list_questions(db, seeded.test_id))
    calls = await harness.click(ADMIN_TG, confirm_buttons[0])
    assert t("ad.import_done", "uz", count=1, title="Algebra test 1") in last_text(calls)
    async with app.session_factory() as db:
        questions = await questions_service.list_questions(db, seeded.test_id)
        assert len(questions) == before_count + 1
        imported = next(q for q in questions if q.text == "Import savol")
        assert [option.text for option in imported.options] == ["1", "2", "3", "4"]
        assert [option.is_correct for option in imported.options] == [False, True, False, False]
        assert imported.explanation == "izoh"
    calls = await harness.click(ADMIN_TG, confirm_buttons[0])
    assert last_alert(calls) == t("ad.import_expired", "uz")
    calls = await harness.click(ADMIN_TG, "ad:impy:missing")
    assert last_alert(calls) == t("ad.import_expired", "uz")

    calls = await harness.click(ADMIN_TG, f"ad:imp:{seeded.test_id}")
    invalid_csv = b"Question,Option_A,Option_B,Option_C,Option_D,Correct,Explanation\n,1,2,3,4,A,\n"

    async def fake_download_invalid(document, *args, **kwargs):
        return io.BytesIO(invalid_csv)

    monkeypatch.setattr(app.bot, "download", fake_download_invalid)
    calls = await harness.document(ADMIN_TG, file_name="invalid.csv", file_size=len(invalid_csv))
    assert "Faylda yaroqli savollar topilmadi" in last_text(calls)

    calls = await harness.click(ADMIN_TG, f"ad:imp:{seeded.test_id}")
    calls = await harness.document(ADMIN_TG, file_name="big.csv", file_size=10**9)
    assert t("ad.import_too_big", "uz") in last_text(calls)
    calls = await harness.message(ADMIN_TG, "/cancel")
    assert t("common.cancelled", "uz") in outgoing_texts(calls)

    await _create_finished_attempt(app, seeded.user_id, seeded.test_id)
    calls = await harness.click(ADMIN_TG, "ad:export")
    assert "ad:exp:xlsx" in last_buttons(calls)
    for kind in ("xlsx", "csv"):
        calls = await harness.click(ADMIN_TG, f"ad:exp:{kind}")
        assert last_alert(calls) == t("ad.export_done", "uz")
        documents = [call for call in calls if call.__class__.__name__ == "SendDocument"]
        assert len(documents) == 1
        assert documents[0].document.filename.endswith(f".{kind}")
        assert_short_callbacks(calls)


async def test_expiry_worker_and_error_handler(harness, app, seeded, settings):
    async with app.session_factory() as db:
        user = await users_service.get_by_id(db, seeded.user_id)
    outcome = await attempts_service.start_attempt(
        app.session_factory, app.cache, user, seeded.test_id, now=utcnow() - timedelta(minutes=20)
    )
    assert outcome.status == "started"
    attempt_id = outcome.attempt.id

    before = len(app.bot.session.calls)
    worker = asyncio.create_task(expiry_worker(app.bot, app.session_factory, settings))
    try:
        for _ in range(100):
            if len(app.bot.session.calls) > before:
                break
            await asyncio.sleep(0.02)
    finally:
        worker.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await worker
    calls = app.bot.session.calls[before:]
    sent = [c for c in calls if c.__class__.__name__ == "SendMessage"]
    assert len(sent) == 1
    message = sent[0]
    assert message.chat_id == USER_TG
    assert message.text.startswith(t("flow.time_up_alert", "uz"))
    assert t("result.title_timeout", "uz") in message.text
    buttons = [b.callback_data for row in message.reply_markup.inline_keyboard for b in row]
    assert f"ra:{attempt_id}:0" in buttons
    async with app.session_factory() as db:
        attempt = await attempts_service.get_attempt(db, seeded.user_id, attempt_id)
        assert attempt.status == "timed_out"

    handler = build_error_handler(settings)
    now_ts = int(utcnow().timestamp())
    message_update = Update.model_validate(
        {
            "update_id": 90001,
            "message": {
                "message_id": 1,
                "date": now_ts,
                "chat": {"id": USER_TG, "type": "private"},
                "from": {"id": USER_TG, "is_bot": False, "first_name": "Ali"},
                "text": "boom",
            },
        },
        context={"bot": app.bot},
    )
    before = len(app.bot.session.calls)
    assert await handler(ErrorEvent(update=message_update, exception=RuntimeError("boom"))) is True
    calls = app.bot.session.calls[before:]
    assert outgoing_texts(calls)[-1] == t("common.error_generic", "uz")

    callback_update = Update.model_validate(
        {
            "update_id": 90002,
            "callback_query": {
                "id": "cb-error",
                "from": {"id": USER_TG, "is_bot": False, "first_name": "Ali"},
                "chat_instance": "ci",
                "data": "m:menu",
                "message": {
                    "message_id": 2,
                    "date": now_ts,
                    "chat": {"id": USER_TG, "type": "private"},
                    "from": {"id": 777, "is_bot": True, "first_name": "Bot"},
                    "text": "menu",
                },
            },
        },
        context={"bot": app.bot},
    )
    before = len(app.bot.session.calls)
    assert await handler(ErrorEvent(update=callback_update, exception=RuntimeError("boom"))) is True
    calls = app.bot.session.calls[before:]
    assert last_alert(calls) == t("common.error_generic", "uz")
    assert alerts(calls)[-1][1] is True

    empty_update = Update.model_validate({"update_id": 90003}, context={"bot": app.bot})
    assert await handler(ErrorEvent(update=empty_update, exception=RuntimeError("boom"))) is True

    cache, storage, redis_client = await build_infra(settings)
    assert isinstance(cache, MemoryCache)
    assert redis_client is None
    await cache.close()
    await storage.close()


async def test_bot_commands_and_throttling(app, settings):
    before = len(app.bot.session.calls)
    await set_bot_commands(app.bot)
    calls = app.bot.session.calls[before:]
    commands_calls = [call for call in calls if call.__class__.__name__ == "SetMyCommands"]
    assert len(commands_calls) == 3
    assert {call.scope.language_code for call in commands_calls} == {"uz", "ru", "en"}
    for call in commands_calls:
        assert [command.command for command in call.commands] == [
            "start",
            "menu",
            "help",
            "cancel",
        ]

    throttle_settings = SimpleNamespace(
        throttle_limit=2, throttle_window=10, default_lang="uz"
    )
    middleware = ThrottlingMiddleware()
    fresh_cache = MemoryCache()
    handled = []

    async def handler(event, data):
        handled.append(event)
        return "ok"

    data = {
        "settings": throttle_settings,
        "cache": fresh_cache,
        "event_from_user": SimpleNamespace(id=123, is_bot=False),
        "lang": "uz",
    }
    event = SimpleNamespace(callback_query=None)
    assert await middleware(handler, event, data) == "ok"
    assert await middleware(handler, event, data) == "ok"
    assert await middleware(handler, event, data) is None
    assert len(handled) == 2
    await fresh_cache.close()
