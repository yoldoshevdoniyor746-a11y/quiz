from __future__ import annotations

from aiogram.types import ErrorEvent

from app.services import attempts as attempts_service
from app.services import catalog
from app.services import questions as questions_service
from app.services import users as users_service
from app.utils.i18n import t
from conftest import (
    ADMIN_TG,
    USER_TG,
    alerts,
    last_alert,
    last_buttons,
    last_text,
)


def add_error_capture(app) -> list[BaseException]:
    errors: list[BaseException] = []

    async def capture(event: ErrorEvent) -> bool:
        errors.append(event.exception)
        return True

    app.dp.errors.register(capture)
    return errors


async def register(harness, telegram_id: int, first: str, last: str) -> None:
    await harness.message(telegram_id, "/start")
    await harness.click(telegram_id, "rl:uz")
    await harness.message(telegram_id, first)
    calls = await harness.message(telegram_id, last)
    assert "m:test" in last_buttons(calls)


def assert_no_unknown(calls: list) -> None:
    unknown = t("common.unknown_callback", "uz")
    for text, _alert in alerts(calls):
        assert text != unknown, f"unexpected unknown-callback alert: {calls}"


async def test_empty_states_profile_and_settings(harness, app, seeded):
    errors = add_error_capture(app)
    await register(harness, 7001, "Bosh", "Foydalanuvchi")

    calls = await harness.click(7001, "m:results")
    assert last_text(calls) == t("results.empty", "uz")
    assert "m:test" in last_buttons(calls)

    calls = await harness.click(7001, "m:history")
    assert t("history.title", "uz") in last_text(calls)
    assert t("history.empty", "uz") in last_text(calls)
    calls = await harness.click(7001, "h:0")
    assert t("history.empty", "uz") in last_text(calls)

    calls = await harness.click(7001, "m:subjects")
    assert t("subjects.title", "uz") in last_text(calls)
    assert f"t:sub:{seeded.subject_id}:0" in last_buttons(calls)
    assert "m:menu" in last_buttons(calls)

    calls = await harness.click(7001, "m:test")
    assert t("tests.title", "uz") in last_text(calls)
    assert f"t:view:{seeded.test_id}:0:0" in last_buttons(calls)

    calls = await harness.click(7001, "m:rating")
    assert t("rating.subtitle_all", "uz", scope=10) in last_text(calls)
    assert t("rating.empty", "uz") in last_text(calls)
    for data in ("rt:all:100:0", "rt:week:10:0", "rt:week:100:0", "rt:best:0", "rt:subs:0"):
        calls = await harness.click(7001, data)
        assert last_text(calls)
        assert_no_unknown(calls)
    calls = await harness.click(7001, "rt:subs:1")
    assert t("rating.subjects_title", "uz") in last_text(calls)
    calls = await harness.click(7001, f"rt:sub:{seeded.subject_id}:10:0")
    assert t("rating.empty", "uz") in last_text(calls)
    assert_no_unknown(calls)

    calls = await harness.click(7001, "m:profile")
    assert t("profile.title", "uz") in last_text(calls)
    calls = await harness.click(7001, "prof:lang")
    assert last_text(calls) == t("profile.choose_lang", "uz")
    calls = await harness.click(7001, "pl:ru")
    assert t("profile.title", "ru") in last_text(calls)
    calls = await harness.click(7001, "prof:first")
    calls = await harness.click(7001, "x:cancel")
    assert t("menu.title", "ru").split("\n")[0] in last_text(calls)
    calls = await harness.message(7001, "/help")
    assert last_text(calls) == t("common.help_text", "ru")

    calls = await harness.click(7001, "m:settings")
    assert last_text(calls) == t("settings.title", "ru")
    calls = await harness.click(7001, "set:help")
    assert last_text(calls) == t("common.help_text", "ru")
    calls = await harness.click(7001, "x:cancel")
    assert t("menu.title", "ru").split("\n")[0] in last_text(calls)
    calls = await harness.click(7001, "m:settings")
    calls = await harness.click(7001, "set:lang")
    calls = await harness.click(7001, "lang:uz")
    assert last_text(calls) == t("settings.title", "uz")
    calls = await harness.click(7001, "lang:xx")
    assert last_alert(calls) == t("common.unknown_callback", "uz")
    calls = await harness.click(7001, "pl:xx")
    assert last_alert(calls) == t("common.unknown_callback", "uz")

    assert errors == []


async def test_subject_and_test_list_navigation(harness, app, seeded):
    errors = add_error_capture(app)
    async with app.session_factory() as db:
        for index in range(9):
            test = await catalog.create_test(
                db,
                title=f"Qo'shimcha test {index}",
                subject_id=seeded.subject_id,
                category_id=seeded.category_id,
                time_limit_seconds=300,
                created_by=seeded.admin_id,
            )
            await questions_service.add_question(
                db,
                test_id=test.id,
                text=f"Savol {index}",
                options=["1", "2", "3", "4"],
                correct_keys=["A"],
                multiple=False,
            )

    calls = await harness.click(USER_TG, "m:subjects")
    assert f"t:sub:{seeded.subject_id}:0" in last_buttons(calls)
    calls = await harness.click(USER_TG, f"t:sub:{seeded.subject_id}:0")
    assert t("subjects.tests_title", "uz", name="Matematika") in last_text(calls)
    assert len([b for b in last_buttons(calls) if b.startswith("t:view:")]) == 8
    assert f"t:sub:{seeded.subject_id}:1" in last_buttons(calls)
    assert "slist:0" in last_buttons(calls)
    calls = await harness.click(USER_TG, f"t:sub:{seeded.subject_id}:1")
    assert len([b for b in last_buttons(calls) if b.startswith("t:view:")]) == 2
    view_button = next(b for b in last_buttons(calls) if b.startswith("t:view:"))
    assert view_button.endswith(f":1:{seeded.subject_id}")
    calls = await harness.click(USER_TG, view_button)
    assert "t:start:" in " ".join(last_buttons(calls))
    back_button = next(b for b in last_buttons(calls) if b.startswith("t:sub:"))
    assert back_button == f"t:sub:{seeded.subject_id}:1"
    calls = await harness.click(USER_TG, back_button)
    assert len([b for b in last_buttons(calls) if b.startswith("t:view:")]) == 2
    calls = await harness.click(USER_TG, "slist:0")
    assert f"t:sub:{seeded.subject_id}:0" in last_buttons(calls)

    calls = await harness.click(USER_TG, "m:test")
    assert "t:list:1" in last_buttons(calls)
    assert len([b for b in last_buttons(calls) if b.startswith("t:view:")]) == 8
    calls = await harness.click(USER_TG, "t:list:1")
    assert len([b for b in last_buttons(calls) if b.startswith("t:view:")]) == 2
    view_button = next(b for b in last_buttons(calls) if b.startswith("t:view:"))
    calls = await harness.click(USER_TG, view_button)
    assert "t:list:1" in last_buttons(calls)
    calls = await harness.click(USER_TG, "t:view:99999:0:0")
    assert last_alert(calls) == t("tests.not_found", "uz")
    calls = await harness.click(USER_TG, "t:start:99999")
    assert alerts(calls)

    assert errors == []
    assert_no_unknown(calls)


async def test_admin_navigation_every_section(harness, app, seeded):
    errors = add_error_capture(app)
    async with app.session_factory() as db:
        for index in range(9):
            await catalog.create_subject(db, f"Fan {index}")
            await catalog.create_category(db, f"Kategoriya {index}")
        for index in range(9):
            test = await catalog.create_test(
                db,
                title=f"Admin test {index}",
                subject_id=seeded.subject_id,
                category_id=seeded.category_id,
                time_limit_seconds=300,
                created_by=seeded.admin_id,
            )
            await questions_service.add_question(
                db,
                test_id=test.id,
                text=f"Admin savol {index}",
                options=["A1", "B1", "C1", "D1"],
                correct_keys=["A"],
                multiple=False,
            )

    calls = await harness.click(ADMIN_TG, "m:admin")
    assert last_text(calls) == t(
        "ad.panel_title", "uz", users=2, tests=10, questions=11, attempts=0
    )
    assert {"ad:stats", "ad:users:0", "ad:subs:0", "ad:cats:0", "ad:tests:0", "ad:qs:0"} <= set(
        last_buttons(calls)
    )

    calls = await harness.click(ADMIN_TG, "ad:qs:0")
    assert t("ad.tests_title", "uz", total=10) in last_text(calls)
    calls = await harness.click(ADMIN_TG, "ad:tests:1")
    assert len([b for b in last_buttons(calls) if b.startswith("ad:test:") and b != "ad:test:add"]) == 2
    calls = await harness.click(ADMIN_TG, "ad:subs:1")
    assert "ad:subj:add" in last_buttons(calls)
    assert len([b for b in last_buttons(calls) if b.startswith("ad:subj:") and ":add" not in b]) == 2
    calls = await harness.click(ADMIN_TG, "ad:cats:1")
    assert "ad:cat:add" in last_buttons(calls)
    assert len([b for b in last_buttons(calls) if b.startswith("ad:cat:") and ":add" not in b]) == 2
    calls = await harness.click(ADMIN_TG, "ad:import:1")
    assert t("ad.import_title", "uz") in last_text(calls)

    calls = await harness.click(ADMIN_TG, "ad:test:add")
    calls = await harness.message(ADMIN_TG, "Pagination test")
    assert "tc:subjpage:1" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, "tc:subjpage:1")
    subject_button = next(b for b in last_buttons(calls) if b.startswith("tc:subj:"))
    calls = await harness.click(ADMIN_TG, subject_button)
    assert "tc:catpage:1" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, "tc:catpage:1")
    category_button = next(b for b in last_buttons(calls) if b.startswith("tc:cat:"))
    calls = await harness.click(ADMIN_TG, category_button)
    await harness.message(ADMIN_TG, "5")
    calls = await harness.click(ADMIN_TG, "tc:skipfrom")
    calls = await harness.click(ADMIN_TG, "tc:skipto")
    assert t("ad.test_created", "uz", title="Pagination test") in last_text(calls)
    test_button = next(b for b in last_buttons(calls) if b.startswith("ad:qadd:"))
    test_id = int(test_button.split(":")[2])
    assert f"ad:testqs:{test_id}:0" in last_buttons(calls)

    calls = await harness.click(ADMIN_TG, f"ad:testqs:{test_id}:0")
    assert t("ad.questions_title", "uz", test="Pagination test", total=0) in last_text(calls)
    assert t("ad.questions_empty", "uz") in last_text(calls)

    calls = await harness.click(ADMIN_TG, f"ad:te:subj:{test_id}")
    assert "te:subjpage:1" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, "te:subjpage:1")
    subject_button = next(b for b in last_buttons(calls) if b.startswith("te:subj:"))
    calls = await harness.click(ADMIN_TG, subject_button)
    calls = await harness.click(ADMIN_TG, f"ad:te:cat:{test_id}")
    assert "te:catpage:1" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, "te:catpage:1")
    category_button = next(b for b in last_buttons(calls) if b.startswith("te:cat:"))
    calls = await harness.click(ADMIN_TG, category_button)

    calls = await harness.click(ADMIN_TG, f"ad:qadd:{test_id}")
    await harness.message(ADMIN_TG, "Toggle test savoli")
    for option in ("A1", "B1", "C1", "D1"):
        await harness.message(ADMIN_TG, option)
    calls = await harness.click(ADMIN_TG, "qc:type:single")
    calls = await harness.click(ADMIN_TG, "qc:opt:A")
    calls = await harness.click(ADMIN_TG, "qc:toggle")
    calls = await harness.click(ADMIN_TG, "qc:opt:B")
    calls = await harness.click(ADMIN_TG, "qc:confirm")
    assert last_text(calls) == t("ad.q_expl_prompt", "uz")
    calls = await harness.click(ADMIN_TG, "qc:skipexpl")
    assert t("ad.question_created", "uz") in last_text(calls)
    question_button = next(b for b in last_buttons(calls) if b.startswith("ad:q:"))
    question_id = int(question_button.split(":")[2])
    async with app.session_factory() as db:
        loaded = await questions_service.load_question(db, question_id)
        assert loaded.multiple is True
        assert [option.is_correct for option in loaded.options] == [True, True, False, False]

    calls = await harness.click(ADMIN_TG, "ad:export")
    assert last_text(calls) == t("ad.export_title", "uz")
    calls = await harness.click(ADMIN_TG, "ad:panel")
    assert last_text(calls) == t(
        "ad.panel_title", "uz", users=2, tests=11, questions=12, attempts=0
    )

    calls = await harness.click(ADMIN_TG, "ad:users:0")
    assert t("ad.users_title", "uz", total=2) in last_text(calls)
    calls = await harness.click(ADMIN_TG, f"ad:user:{seeded.user_id}:0")
    assert "Ali Valiyev" in last_text(calls)
    calls = await harness.click(ADMIN_TG, "ad:usearch")
    assert last_text(calls) == t("ad.user_search_prompt", "uz")
    calls = await harness.message(ADMIN_TG, "Ali")
    assert "Topildi: <b>1</b>" in last_text(calls)
    assert f"ad:user:{seeded.user_id}:0" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, "ad:usearch")
    calls = await harness.message(ADMIN_TG, "Admin Root")
    assert "Topildi: <b>1</b>" in last_text(calls)
    assert f"ad:user:{seeded.admin_id}:0" in last_buttons(calls)
    calls = await harness.click(ADMIN_TG, "ad:usearch")
    calls = await harness.message(ADMIN_TG, "x" * 101)
    assert last_text(calls) == t("ad.user_search_invalid", "uz")
    calls = await harness.click(ADMIN_TG, "x:cancel")
    assert t("menu.title", "uz").split("\n")[0] in last_text(calls)

    calls = await harness.click(ADMIN_TG, "ad:subj:add")
    calls = await harness.click(ADMIN_TG, "x:cancel")
    assert t("menu.title", "uz").split("\n")[0] in last_text(calls)

    calls = await harness.click(ADMIN_TG, "ad:stats")
    assert t("ad.stats_title", "uz") in last_text(calls)

    assert errors == []
    assert_no_unknown(calls)


async def test_rating_pagination_with_many_users(harness, app, seeded):
    errors = add_error_capture(app)
    async with app.session_factory() as db:
        for index in range(12):
            await users_service.create_user(
                db,
                telegram_id=8000 + index,
                username=f"user{index}",
                first_name=f"User{index:02d}",
                last_name="Test",
                language="uz",
            )

    for index in range(12):
        async with app.session_factory() as db:
            user = await users_service.get_by_telegram_id(db, 8000 + index)
        outcome = await attempts_service.start_attempt(
            app.session_factory, app.cache, user, seeded.test_id
        )
        assert outcome.status == "started"
        attempt_id = outcome.attempt.id
        async with app.session_factory() as db:
            attempt = await attempts_service.get_attempt(db, user.id, attempt_id)
            for item in attempts_service.ordered_items(attempt):
                for key in item.correct_keys:
                    answer = await attempts_service.answer_option(db, user.id, attempt_id, item.id, key)
                    assert answer.status == "ok"
            finished = await attempts_service.finish_attempt(db, user.id, attempt_id)
            assert finished.status == "ok"

    calls = await harness.click(USER_TG, "m:rating")
    assert "rt:all:100:1" not in last_buttons(calls)
    calls = await harness.click(USER_TG, "rt:all:100:0")
    assert "rt:all:100:1" in last_buttons(calls)
    calls = await harness.click(USER_TG, "rt:all:100:1")
    assert "11." in last_text(calls)
    assert "12." in last_text(calls)
    assert "rt:all:100:0" in last_buttons(calls)
    assert "rt:all:100:2" not in last_buttons(calls)

    calls = await harness.click(USER_TG, "rt:best:0")
    assert "rt:best:1" in last_buttons(calls)
    calls = await harness.click(USER_TG, "rt:best:1")
    assert last_text(calls)
    calls = await harness.click(USER_TG, "rt:best:2")
    assert last_text(calls)

    calls = await harness.click(USER_TG, "rt:week:100:0")
    assert "rt:week:100:1" in last_buttons(calls)
    calls = await harness.click(USER_TG, "rt:week:100:1")
    assert "11." in last_text(calls)

    calls = await harness.click(USER_TG, "rt:subs:0")
    assert f"rt:sub:{seeded.subject_id}:10:0" in last_buttons(calls)
    calls = await harness.click(USER_TG, f"rt:sub:{seeded.subject_id}:100:0")
    assert f"rt:sub:{seeded.subject_id}:100:1" in last_buttons(calls)
    calls = await harness.click(USER_TG, f"rt:sub:{seeded.subject_id}:100:1")
    assert "11." in last_text(calls)
    assert "12." in last_text(calls)

    assert errors == []
    assert_no_unknown(calls)
