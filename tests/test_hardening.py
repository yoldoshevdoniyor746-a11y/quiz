from __future__ import annotations

import csv
import io

from openpyxl import load_workbook
from sqlalchemy import select

from app.database.models import Question
from app.keyboards.rating import rating_view_kb
from app.services import attempts as attempts_service
from app.services import import_export
from app.services import questions as questions_service
from app.services import users as users_service
from app.utils.i18n import t
from conftest import ADMIN_TG, USER_TG, last_alert, last_buttons, last_text


async def _finish_attempt(app, user_id: int, test_id: int):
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


async def test_export_sanitizes_spreadsheet_formulas(app, seeded):
    await _finish_attempt(app, seeded.user_id, seeded.test_id)
    async with app.session_factory() as db:
        loaded, total = await import_export.fetch_export_attempts(db)
        assert total == 1
        loaded[0].test_title = '=HYPERLINK("http://example.invalid")'
        loaded[0].subject_name = "+SUM(1,1)"
        loaded[0].category_name = "@cmd"
        user = await users_service.get_by_id(db, seeded.user_id)
        user.first_name = "-2+2"
        await db.commit()
        loaded, total = await import_export.fetch_export_attempts(db)
        xlsx_data = import_export.build_results_xlsx(loaded, app.settings.tz)
        csv_data = import_export.build_results_csv(loaded, app.settings.tz)

    workbook = load_workbook(io.BytesIO(xlsx_data), data_only=False)
    try:
        sheet = workbook.active
        headers = [cell.value for cell in sheet[1]]
        cells = {headers[index]: sheet.cell(row=2, column=index + 1) for index in range(len(headers))}
        assert cells["test_title"].value == '=HYPERLINK("http://example.invalid")'
        assert cells["test_title"].data_type == "s"
        assert cells["first_name"].value == "-2+2"
        assert cells["first_name"].data_type == "s"
        assert cells["subject"].value == "+SUM(1,1)"
        assert cells["category"].value == "@cmd"
    finally:
        workbook.close()

    rows = list(csv.reader(io.StringIO(csv_data.decode("utf-8-sig"))))
    headers = rows[0]
    row = dict(zip(headers, rows[1]))
    assert row["test_title"] == '\'=HYPERLINK("http://example.invalid")'
    assert row["first_name"] == "'-2+2"
    assert row["subject"] == "'+SUM(1,1)"
    assert row["category"] == "'@cmd"


async def test_search_users_variants_and_like_escaping(app, seeded):
    async with app.session_factory() as db:
        alisher = await users_service.create_user(
            db,
            telegram_id=3003,
            username="ali_bek",
            first_name="Alisher",
            last_name="Karimov",
            language="ru",
        )
        percent = await users_service.create_user(
            db,
            telegram_id=3004,
            username="percent_user",
            first_name="100%",
            last_name="Match",
            language="en",
        )
        literal = await users_service.create_user(
            db,
            telegram_id=3005,
            username="underscore",
            first_name="a_b",
            last_name="Literal",
            language="uz",
        )
        by_id, total = await users_service.search_users(db, f"#{seeded.user_id}")
        assert total == 1 and [user.id for user in by_id] == [seeded.user_id]

        by_username, total = await users_service.search_users(db, "@ali_bek")
        assert total == 1 and by_username[0].id == alisher.id

        by_telegram, total = await users_service.search_users(db, "3004")
        assert total == 1 and by_telegram[0].id == percent.id

        by_percent, total = await users_service.search_users(db, "100%")
        assert total == 1 and [user.id for user in by_percent] == [percent.id]

        by_underscore, total = await users_service.search_users(db, "a_b")
        assert total == 1 and [user.id for user in by_underscore] == [literal.id]

        by_full_name, total = await users_service.search_users(db, "Ali Valiyev")
        assert total == 1 and [user.id for user in by_full_name] == [seeded.user_id]

        assert await users_service.search_users(db, "9" * 30) == ([], 0)
        assert await users_service.search_users(db, "#" + "9" * 10) == ([], 0)

        everyone, total = await users_service.search_users(db, "   ")
        assert total == 5 and len(everyone) == 5


async def test_import_confirm_lock_and_single_consumption(harness, app, seeded):
    token = "locktok"
    payload_key = f"import:{token}"
    lock_key = f"lock:import:{token}"
    await app.cache.set_json(
        payload_key,
        {
            "test_id": seeded.test_id,
            "rows": [
                {
                    "text": "Lock bilan import savoli",
                    "options": ["1", "2", "3", "4"],
                    "correct_keys": ["A"],
                    "multiple": False,
                    "explanation": None,
                }
            ],
        },
        ttl=600,
    )
    held = await app.cache.acquire_lock(lock_key, ttl=60)
    assert held is not None

    calls = await harness.click(ADMIN_TG, f"ad:impy:{token}")
    assert last_alert(calls) == t("ad.import_in_progress", "uz")
    async with app.session_factory() as db:
        found = await db.scalar(
            select(Question).where(Question.text == "Lock bilan import savoli")
        )
        assert found is None

    await app.cache.release_lock(lock_key, held)
    calls = await harness.click(ADMIN_TG, f"ad:impy:{token}")
    assert last_text(calls) == t(
        "ad.import_done", "uz", count=1, title="Algebra test 1"
    )
    assert await app.cache.get(payload_key) is None
    async with app.session_factory() as db:
        found = await db.scalar(
            select(Question).where(Question.text == "Lock bilan import savoli")
        )
        assert found is not None


async def test_invalid_question_blocks_attempt_gracefully(harness, app, seeded):
    async with app.session_factory() as db:
        question = await db.scalar(
            select(Question).where(Question.test_id == seeded.test_id).order_by(Question.id)
        )
        loaded = await questions_service.load_question(db, question.id)
        for option in loaded.options:
            option.is_correct = False
        await db.commit()

    calls = await harness.click(USER_TG, f"t:start:{seeded.test_id}")
    assert last_alert(calls) == t("tests.invalid_questions_alert", "uz")
    async with app.session_factory() as db:
        active = await attempts_service.get_active_attempt(db, seeded.user_id)
        assert active is None


async def test_history_menu_and_stale_state_guards(harness, app, seeded):
    calls = await harness.click(USER_TG, "m:history")
    assert t("history.title", "uz") in last_text(calls)

    calls = await harness.click(ADMIN_TG, "ad:test:add")
    assert last_text(calls) == t("ad.ask_test_title", "uz")
    await harness.message(ADMIN_TG, "Yarim qolgan test")
    calls = await harness.click(ADMIN_TG, "ad:cats:0")
    assert "ad:cat:add" in last_buttons(calls)
    calls = await harness.message(ADMIN_TG, "Endi test yaratilmasin")
    assert t("menu.title", "uz").split("\n")[0] in last_text(calls)

    calls = await harness.click(USER_TG, "m:profile")
    assert t("profile.title", "uz") in last_text(calls)
    calls = await harness.click(USER_TG, "prof:first")
    assert last_text(calls) == t("profile.ask_first", "uz")
    calls = await harness.click(USER_TG, "prof:lang")
    assert last_text(calls) == t("profile.choose_lang", "uz")
    calls = await harness.message(USER_TG, "Should not rename")
    assert t("menu.title", "uz").split("\n")[0] in last_text(calls)
    async with app.session_factory() as db:
        user = await users_service.get_by_id(db, seeded.user_id)
        assert user.first_name == "Ali"

    calls = await harness.message(7199, "/start")
    assert t("reg.welcome", "uz") in last_text(calls)
    calls = await harness.click(7199, "rl:en")
    assert t("reg.ask_first_name", "en") in last_text(calls)
    calls = await harness.document(7199, file_name="cv.pdf")
    assert last_text(calls) == t("common.state_input_hint", "en")


def test_best_rating_pagination_uses_simple_callback():
    kb = rating_view_kb("best", 10, 0, None, "uz", has_prev=False, has_next=True)
    callbacks = [button.callback_data for row in kb.inline_keyboard for button in row]
    assert "rt:best:1" in callbacks
    assert "rt:best:10:1" not in callbacks

    kb = rating_view_kb("best", 10, 1, None, "uz", has_prev=True, has_next=False)
    callbacks = [button.callback_data for row in kb.inline_keyboard for button in row]
    assert "rt:best:0" in callbacks
    assert "rt:best:10:0" not in callbacks
