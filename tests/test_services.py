from __future__ import annotations

import csv
import io
from datetime import timedelta, timezone

import pytest
from openpyxl import Workbook, load_workbook

from app.services import attempts as attempts_service
from app.services import catalog
from app.services import import_export
from app.services import questions as questions_service
from app.services import ratings as ratings_service
from app.services import results as results_service
from app.services import stats as stats_service
from app.services import users as users_service
from app.services.questions import QuestionValidationError
from app.utils.time import utcnow


async def _create_attempt(app, user_id: int, test_id: int, now=None):
    async with app.session_factory() as db:
        user = await users_service.get_by_id(db, user_id)
    return await attempts_service.start_attempt(app.session_factory, app.cache, user, test_id, now=now)


async def _finish_attempt_correctly(app, user_id: int, attempt_id: int):
    async with app.session_factory() as db:
        attempt = await attempts_service.get_attempt(db, user_id, attempt_id)
        for item in attempts_service.ordered_items(attempt):
            for key in item.correct_keys:
                outcome = await attempts_service.answer_option(db, user_id, attempt_id, item.id, key)
                assert outcome.status == "ok"
        outcome = await attempts_service.finish_attempt(db, user_id, attempt_id)
        assert outcome.status == "ok"
        return outcome.attempt


async def test_catalog_subject_category_crud(session):
    subject = await catalog.create_subject(session, "  Fizika  ")
    assert subject.name == "Fizika"
    with pytest.raises(ValueError, match="exists"):
        await catalog.create_subject(session, "fizika")
    renamed = await catalog.rename_subject(session, subject, "Fizika yangi")
    assert renamed.name == "Fizika yangi"

    category = await catalog.create_category(session, "Mexanika")
    with pytest.raises(ValueError, match="exists"):
        await catalog.create_category(session, "MEXANIKA")
    await catalog.rename_category(session, category, "Mexanika 2")
    assert category.name == "Mexanika 2"

    test = await catalog.create_test(
        session,
        title="Kinematika",
        subject_id=subject.id,
        category_id=category.id,
        time_limit_seconds=300,
        created_by=None,
    )
    with pytest.raises(ValueError, match="has_tests"):
        await catalog.delete_subject(session, subject)
    with pytest.raises(ValueError, match="has_tests"):
        await catalog.delete_category(session, category)

    await catalog.delete_test(session, test)
    await catalog.delete_subject(session, subject)
    await catalog.delete_category(session, category)
    assert await catalog.get_subject(session, subject.id) is None
    assert await catalog.get_category(session, category.id) is None


async def test_catalog_test_validation_statuses_and_availability(session, seeded):
    with pytest.raises(ValueError, match="invalid_title"):
        await catalog.create_test(
            session,
            title="x",
            subject_id=seeded.subject_id,
            category_id=seeded.category_id,
            time_limit_seconds=60,
            created_by=None,
        )
    with pytest.raises(ValueError, match="invalid_time"):
        await catalog.create_test(
            session,
            title="Valid title",
            subject_id=seeded.subject_id,
            category_id=seeded.category_id,
            time_limit_seconds=10,
            created_by=None,
        )
    start = utcnow() + timedelta(hours=1)
    with pytest.raises(ValueError, match="invalid_window"):
        await catalog.create_test(
            session,
            title="Valid title",
            subject_id=seeded.subject_id,
            category_id=seeded.category_id,
            time_limit_seconds=60,
            created_by=None,
            available_from=start,
            available_until=start - timedelta(minutes=1),
        )
    with pytest.raises(LookupError, match="subject_not_found"):
        await catalog.create_test(
            session,
            title="Valid title",
            subject_id=99999,
            category_id=seeded.category_id,
            time_limit_seconds=60,
            created_by=None,
        )
    assert catalog.validate_time_limit(1) == 60
    assert catalog.validate_time_limit(600) == 36000
    for bad in (0, 601, -5):
        with pytest.raises(ValueError):
            catalog.validate_time_limit(bad)

    loaded = await catalog.get_test(session, seeded.test_id, with_questions=True)
    assert loaded is not None
    assert loaded.subject.name == "Matematika"
    assert loaded.category.name == "Algebra"
    assert len(loaded.questions) == 2

    now = utcnow()
    assert catalog.test_status(loaded, now) == catalog.TEST_ACTIVE
    scheduled = await catalog.create_test(
        session,
        title="Scheduled test",
        subject_id=seeded.subject_id,
        category_id=seeded.category_id,
        time_limit_seconds=300,
        created_by=None,
        available_from=now + timedelta(days=1),
        available_until=now + timedelta(days=2),
    )
    ended = await catalog.create_test(
        session,
        title="Ended test",
        subject_id=seeded.subject_id,
        category_id=seeded.category_id,
        time_limit_seconds=300,
        created_by=None,
        available_until=now - timedelta(days=1),
    )
    inactive = await catalog.create_test(
        session,
        title="Inactive test",
        subject_id=seeded.subject_id,
        category_id=seeded.category_id,
        time_limit_seconds=300,
        created_by=None,
        is_active=False,
    )
    empty = await catalog.create_test(
        session,
        title="Empty test",
        subject_id=seeded.subject_id,
        category_id=seeded.category_id,
        time_limit_seconds=300,
        created_by=None,
    )
    assert catalog.test_status(scheduled, now) == catalog.TEST_SCHEDULED
    assert catalog.test_status(ended, now) == catalog.TEST_ENDED
    assert catalog.test_status(inactive, now) == catalog.TEST_INACTIVE

    cards, total = await catalog.list_available_tests(session, page=0, per_page=10, now=now)
    assert total == 1
    assert cards[0].test.id == seeded.test_id
    assert cards[0].questions_count == 2

    all_cards, all_total = await catalog.list_tests_admin(session, page=0, per_page=10)
    assert all_total == 5
    assert {card.test.id for card in all_cards} >= {seeded.test_id, empty.id}

    with_questions = await catalog.get_test(session, seeded.test_id)
    await catalog.update_test_fields(session, with_questions, available_from=start)
    assert catalog.test_status(with_questions, now) == catalog.TEST_SCHEDULED
    await catalog.toggle_test_active(session, with_questions)
    assert with_questions.is_active is False


async def test_questions_crud_and_validation(session, seeded):
    payload = questions_service.validate_question_payload(
        text="  Savol  ",
        options=["A1", "B1", "C1", "D1"],
        correct_keys=["B", "A"],
        multiple=True,
        explanation="  izoh  ",
    )
    assert payload.text == "Savol"
    assert payload.correct_keys == ["A", "B"]
    assert payload.explanation == "izoh"

    bad_cases = [
        {"text": "x", "options": ["1", "2", "3", "4"], "correct_keys": ["A"], "multiple": False},
        {
            "text": "Question",
            "options": ["1", "2", "3"],
            "correct_keys": ["A"],
            "multiple": False,
        },
        {
            "text": "Question",
            "options": ["1", "1", "3", "4"],
            "correct_keys": ["A"],
            "multiple": False,
        },
        {
            "text": "Question",
            "options": ["1", "2", "3", "4"],
            "correct_keys": ["A", "B"],
            "multiple": False,
        },
        {
            "text": "Question",
            "options": ["1", "2", "3", "4"],
            "correct_keys": [],
            "multiple": True,
        },
        {
            "text": "Question",
            "options": ["1", "2", "3", "4"],
            "correct_keys": ["A"],
            "multiple": False,
            "explanation": "x" * 600,
        },
    ]
    for case in bad_cases:
        case.setdefault("explanation", None)
        with pytest.raises(QuestionValidationError):
            questions_service.validate_question_payload(**case)

    q3 = await questions_service.add_question(
        session,
        test_id=seeded.test_id,
        text="Uchinchi savol",
        options=["1", "2", "3", "4"],
        correct_keys=["C"],
        multiple=False,
    )
    assert q3.position == 2
    listed = await questions_service.list_questions(session, seeded.test_id)
    assert [q.text for q in listed] == ["2 + 2 = ?", "Tub sonlarni tanlang", "Uchinchi savol"]

    await questions_service.delete_question(session, listed[1])
    remaining = await questions_service.list_questions(session, seeded.test_id)
    assert [q.position for q in remaining] == [0, 1]
    assert [q.text for q in remaining] == ["2 + 2 = ?", "Uchinchi savol"]

    q1 = remaining[0]
    with pytest.raises(QuestionValidationError):
        await questions_service.update_question_option(session, q1, "B", "3")
    await questions_service.update_question_option(session, q1, "B", "4 (to'rt)")
    assert [option.text for option in q1.options][1] == "4 (to'rt)"
    await questions_service.update_question_text(session, q1, "2 + 2 nechchi?")
    await questions_service.update_question_explanation(session, q1, "Yangi izoh")
    assert q1.explanation == "Yangi izoh"
    await questions_service.update_question_explanation(session, q1, "   ")
    assert q1.explanation is None

    with pytest.raises(QuestionValidationError):
        await questions_service.set_question_correct(session, q1, ["A", "B"], multiple=False)
    assert q1.multiple is False
    await questions_service.set_question_correct(session, q1, ["A", "C"], multiple=True)
    assert q1.multiple is True
    assert [option.is_correct for option in q1.options] == [True, False, True, False]


async def test_attempt_lifecycle_and_scoring(app, session, seeded):
    outcome = await _create_attempt(app, seeded.user_id, seeded.test_id)
    assert outcome.status == "started"
    attempt = outcome.attempt
    assert attempt is not None
    assert attempt.status == "in_progress"
    assert attempt.total_questions == 2
    assert len(attempt.items) == 2
    for item in attempt.items:
        assert len(item.options) == 4
        assert item.correct_keys
        assert item.selected == []

    again = await _create_attempt(app, seeded.user_id, seeded.test_id)
    assert again.status == "already_active"
    assert again.attempt.id == attempt.id

    resume = await attempts_service.resume_attempt(session, seeded.user_id)
    assert resume.status == "ok"
    assert resume.item is not None
    assert resume.item.id == attempt.items[0].id

    single = next(item for item in attempt.items if not item.multiple)
    multi = next(item for item in attempt.items if item.multiple)
    wrong_keys = [key for key in ("A", "B", "C", "D") if key not in single.correct_keys]
    bad_option = await attempts_service.answer_option(
        session, seeded.user_id, attempt.id, single.id, "Z"
    )
    assert bad_option.status == "invalid_option"
    bad_item = await attempts_service.answer_option(
        session, seeded.user_id, attempt.id, 999999, single.correct_keys[0]
    )
    assert bad_item.status == "invalid_item"

    answer = await attempts_service.answer_option(
        session, seeded.user_id, attempt.id, single.id, wrong_keys[0]
    )
    assert answer.status == "ok"
    assert answer.item.selected == [wrong_keys[0]]

    for key in multi.correct_keys:
        answer = await attempts_service.answer_option(
            session, seeded.user_id, attempt.id, multi.id, key
        )
        assert answer.status == "ok"
    assert answer.item.selected == sorted(multi.correct_keys)

    moved = await attempts_service.move_attempt(session, seeded.user_id, attempt.id, 1)
    assert moved.status == "ok"
    assert moved.attempt.current_index == 1
    moved = await attempts_service.move_attempt(session, seeded.user_id, attempt.id, 5)
    assert moved.attempt.current_index == 1
    moved = await attempts_service.move_attempt(session, seeded.user_id, attempt.id, -5)
    assert moved.attempt.current_index == 0

    finished = await attempts_service.finish_attempt(session, seeded.user_id, attempt.id)
    assert finished.status == "ok"
    result = finished.attempt
    assert result.status == "completed"
    assert result.answered_count == 2
    assert result.correct_count == 1
    assert result.wrong_count == 1
    assert result.unanswered_count == 0
    assert result.score == 1
    assert result.max_score == 2
    assert result.percentage == 50.0
    assert result.duration_seconds is not None

    after_finish = await attempts_service.answer_option(
        session, seeded.user_id, attempt.id, single.id, single.correct_keys[0]
    )
    assert after_finish.status == "finished"
    again_finish = await attempts_service.finish_attempt(session, seeded.user_id, attempt.id)
    assert again_finish.status == "finished"

    stats = await results_service.user_stats(session, seeded.user_id)
    assert stats.total == 1
    assert stats.avg_percentage == 50.0
    assert stats.best_percentage == 50.0
    assert stats.strongest and stats.strongest[0][0] == "Matematika"

    results, total = await results_service.list_user_results(session, seeded.user_id, 0)
    assert total == 1
    assert results[0].id == attempt.id
    loaded = await results_service.get_user_attempt(
        session, seeded.user_id, attempt.id, with_items=True
    )
    assert len(loaded.items) == 2
    assert await results_service.get_user_attempt(session, seeded.admin_id, attempt.id) is None
    recent = await results_service.recent_results(session, seeded.user_id)
    assert len(recent) == 1


async def test_full_score_and_expiry_worker(app, session, seeded):
    outcome = await _create_attempt(app, seeded.user_id, seeded.test_id)
    attempt_id = outcome.attempt.id
    finished = await _finish_attempt_correctly(app, seeded.user_id, attempt_id)
    assert finished.score == 2
    assert finished.percentage == 100.0

    async with app.session_factory() as db:
        admin = await users_service.get_by_telegram_id(db, 9001)
        user = await users_service.get_by_id(db, seeded.user_id)
        user.language = "ru"
        await db.commit()

    started_at = utcnow() - timedelta(minutes=20)
    expired = await _create_attempt(app, seeded.admin_id, seeded.test_id, now=started_at)
    assert expired.status == "started"
    expired_id = expired.attempt.id
    notices = await attempts_service.finalize_expired_attempts(
        app.session_factory, now=utcnow()
    )
    assert len(notices) == 1
    notice = notices[0]
    assert notice.telegram_id == 9001
    assert notice.language == "uz"
    assert notice.attempt.status == "timed_out"
    assert notice.attempt.id == expired_id
    assert notice.attempt.unanswered_count == 2
    assert notice.attempt.percentage == 0.0
    assert notice.attempt.duration_seconds == 600

    assert await attempts_service.finalize_expired_attempts(app.session_factory) == []
    async with app.session_factory() as db:
        active = await attempts_service.get_active_attempt(db, seeded.admin_id)
        assert active is None
        late = await attempts_service.answer_option(
            db, seeded.admin_id, expired_id, expired.attempt.items[0].id, "A"
        )
        assert late.status == "finished"


async def test_resume_expired_and_unavailable_reasons(app, session, seeded):
    started = await _create_attempt(app, seeded.user_id, seeded.test_id)
    future = utcnow() + timedelta(hours=2)
    resume = await attempts_service.resume_attempt(session, seeded.user_id, now=future)
    assert resume.status == "expired"
    assert resume.attempt.status == "timed_out"

    inactive = await catalog.create_test(
        session,
        title="Yopiq test",
        subject_id=seeded.subject_id,
        category_id=seeded.category_id,
        time_limit_seconds=300,
        created_by=None,
        is_active=False,
    )
    empty = await catalog.create_test(
        session,
        title="Savolsiz test",
        subject_id=seeded.subject_id,
        category_id=seeded.category_id,
        time_limit_seconds=300,
        created_by=None,
    )
    assert (await _create_attempt(app, seeded.user_id, inactive.id)).status == "unavailable"
    no_questions = await _create_attempt(app, seeded.user_id, empty.id)
    assert no_questions.status == "no_questions"
    assert (await _create_attempt(app, seeded.user_id, 999999)).status == "not_found"
    assert (await attempts_service.resume_attempt(session, seeded.user_id)).status == "none"


async def test_ratings_stats_and_export(session, seeded):
    user = await users_service.get_by_id(session, seeded.user_id)
    user2 = await users_service.create_user(
        session,
        telegram_id=2002,
        username="bek",
        first_name="Bek",
        last_name="Karimov",
        language="en",
    )
    assert user is not None

    first = await _finish_with_session(session, seeded.user_id, seeded.test_id)
    second = await _finish_with_session(session, user2.id, seeded.test_id)

    stats = await results_service.user_stats(session, seeded.user_id)
    assert stats.total == 1 and stats.best_percentage == 100.0

    rows, has_more = await ratings_service.overall_rating_page(session, limit=10)
    assert not has_more
    assert {row.user_id for row in rows} == {seeded.user_id, user2.id}
    assert rows[0].total_score == 2
    subject_rows, _ = await ratings_service.subject_rating_page(
        session, seeded.subject_id, limit=10
    )
    assert len(subject_rows) == 2
    best_rows, _ = await ratings_service.best_attempts_page(session, limit=10)
    assert len(best_rows) == 2
    assert best_rows[0].name in {"Ali Valiyev", "Bek Karimov"}

    await users_service.set_blocked(session, user2, True)
    rows, _ = await ratings_service.overall_rating_page(session, limit=10)
    assert [row.user_id for row in rows] == [seeded.user_id]
    best_rows, _ = await ratings_service.best_attempts_page(session, limit=10)
    assert all(row.user_id == seeded.user_id for row in best_rows)

    overview = await stats_service.admin_overview(session, timezone.utc)
    assert overview.total_users == 3
    assert overview.blocked_users == 1
    assert overview.finished_attempts == 2
    assert overview.subjects == 1
    assert overview.categories == 1
    assert overview.tests == 1
    assert overview.questions == 2
    assert overview.avg_percentage == 100.0
    assert overview.popular_subjects and overview.popular_subjects[0][1] == 2
    counts = await stats_service.panel_counts(session)
    assert counts[0] == 3 and counts[1] == 1 and counts[2] == 2 and counts[3] == 2

    attempts, total = await import_export.fetch_export_attempts(session)
    assert total == 2 and len(attempts) == 2
    users_page, users_total = await users_service.list_users(session, 0)
    assert users_total == 3 and len(users_page) == 3

    xlsx_data = import_export.build_results_xlsx(attempts, timezone.utc)
    workbook = load_workbook(io.BytesIO(xlsx_data), read_only=True, data_only=True)
    try:
        sheet = workbook.active
        rows = list(sheet.iter_rows(values_only=True))
        assert len(rows) == 3  # header + 2 attempts
        assert "test_title" in rows[0]
    finally:
        workbook.close()

    csv_data = import_export.build_results_csv(attempts, timezone.utc)
    parsed = list(csv.reader(io.StringIO(csv_data.decode("utf-8"))))
    assert len(parsed) == 3
    assert "test_title" in parsed[0]
    assert first.id != second.id


async def _finish_with_session(session, user_id: int, test_id: int):
    outcome = await attempts_service.start_attempt(
        _CurrentSessionFactory(session), _NoLockCache(), await users_service.get_by_id(session, user_id), test_id
    )
    assert outcome.status == "started", outcome.status
    attempt = outcome.attempt
    for item in attempts_service.ordered_items(attempt):
        await attempts_service.answer_option(session, user_id, attempt.id, item.id, item.correct_keys[0])
        # answer all remaining keys for multi-select items
        for key in item.correct_keys[1:]:
            await attempts_service.answer_option(session, user_id, attempt.id, item.id, key)
    finished = await attempts_service.finish_attempt(session, user_id, attempt.id)
    return finished.attempt


class _CurrentSessionFactory:
    def __init__(self, session):
        self._session = session

    def __call__(self):
        return _NullContext(self._session)


class _NullContext:
    def __init__(self, session):
        self._session = session

    async def __aenter__(self):
        return self._session

    async def __aexit__(self, *args):
        return False


class _NoLockCache:
    async def acquire_lock(self, key: str, ttl: int):
        return "token"

    async def release_lock(self, key: str, token: str):
        return True


async def test_import_parser_csv_and_errors():
    data = (
        "\ufeffQuestion;Option_A;Option_B;Option_C;Option_D;Correct;Explanation\n"
        '"2 + 2?";3;4;5;6;b;four\n'
        '"Pick odd";1;2;3;4;A,C;\n'
        "invalid;1;2;3;4;Z;\n"
        ";1;2;3;4;A;\n"
    ).encode("utf-8")
    result = import_export.parse_questions_file(data, "questions.csv")
    assert len(result.rows) == 2
    assert result.rows[0].text == "2 + 2?"
    assert result.rows[0].correct_keys == ["B"]
    assert result.rows[0].multiple is False
    assert result.rows[0].explanation == "four"
    assert result.rows[1].correct_keys == ["A", "C"]
    assert result.rows[1].multiple is True
    assert len(result.errors) == 2
    assert {issue.code for issue in result.errors} == {"correct", "question"}

    empty = import_export.parse_questions_file(b"  \n\n", "empty.csv")
    assert empty.errors[0].code == "empty_file"
    missing = import_export.parse_questions_file(b"question,option_a\nx,1\n", "missing.csv")
    assert missing.errors[0].code == "missing_columns"
    unsupported = import_export.parse_questions_file(b"abc", "questions.txt")
    assert unsupported.errors[0].code == "unsupported_type"
    too_large = import_export.parse_questions_file(
        b"x" * (import_export.MAX_IMPORT_FILE_BYTES + 1), "big.csv"
    )
    assert too_large.errors[0].code == "too_large"
    header = "question,option_a,option_b,option_c,option_d,correct,explanation\n"
    many = header + "".join("q,1,2,3,4,A,\n" for _ in range(import_export.MAX_IMPORT_ROWS + 1))
    too_many = import_export.parse_questions_file(many.encode("utf-8"), "many.csv")
    assert too_many.errors[0].code == "too_many_rows"
    broken = import_export.parse_questions_file(b"\xff\xfe\x00", "broken.csv")
    assert broken.errors


def test_import_parser_xlsx():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["Question", "Option_A", "Option_B", "Option_C", "Option_D", "Correct", "Explanation"])
    sheet.append(["Excel savol", "1", "2", "3", "4", "B,D", "izoh"])
    sheet.append(["Yomon", "", "2", "3", "4", "A", ""])
    buffer = io.BytesIO()
    workbook.save(buffer)

    result = import_export.parse_questions_file(buffer.getvalue(), "questions.xlsx")
    assert len(result.rows) == 1
    assert result.rows[0].correct_keys == ["B", "D"]
    assert result.rows[0].multiple is True
    assert len(result.errors) == 1
    assert result.errors[0].line == 3
