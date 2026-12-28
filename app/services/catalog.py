from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, delete, exists, func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database.models import Attempt, Category, Question, Subject, Test
from app.utils.time import ensure_aware, utcnow

TEST_ACTIVE = "active"
TEST_INACTIVE = "inactive"
TEST_SCHEDULED = "scheduled"
TEST_ENDED = "ended"


def _clean_name(name: str) -> str:
    cleaned = " ".join(name.split())
    if not (2 <= len(cleaned) <= 100):
        raise ValueError("invalid_name")
    return cleaned


def test_status(test: Test, now: datetime | None = None) -> str:
    now = ensure_aware(now) or utcnow()
    if not test.is_active:
        return TEST_INACTIVE
    if test.available_from is not None and now < ensure_aware(test.available_from):
        return TEST_SCHEDULED
    if test.available_until is not None and now > ensure_aware(test.available_until):
        return TEST_ENDED
    return TEST_ACTIVE


def availability_conditions(now: datetime) -> list:
    return [
        Test.is_active.is_(True),
        or_(Test.available_from.is_(None), Test.available_from <= now),
        or_(Test.available_until.is_(None), Test.available_until >= now),
        exists(select(Question.id).where(Question.test_id == Test.id)),
    ]


def validate_test_window(
    available_from: datetime | None, available_until: datetime | None
) -> None:
    start = ensure_aware(available_from)
    end = ensure_aware(available_until)
    if start is not None and end is not None and end <= start:
        raise ValueError("invalid_window")


def validate_time_limit(minutes: int) -> int:
    if not isinstance(minutes, int) or not (1 <= minutes <= 600):
        raise ValueError("invalid_time")
    return minutes * 60


@dataclass
class SubjectCard:
    subject: Subject
    tests_count: int


@dataclass
class TestCard:
    test: Test
    questions_count: int
    attempts_count: int = 0


async def get_subject(session: AsyncSession, subject_id: int) -> Subject | None:
    return await session.get(Subject, subject_id)


async def list_subjects(session: AsyncSession) -> list[Subject]:
    result = await session.execute(select(Subject).order_by(Subject.name.asc()))
    return list(result.scalars().all())


async def list_subjects_with_counts(
    session: AsyncSession, *, available_only: bool = False, now: datetime | None = None
) -> list[SubjectCard]:
    now = ensure_aware(now) or utcnow()
    if available_only:
        join_condition = and_(Test.subject_id == Subject.id, *availability_conditions(now))
        stmt = (
            select(Subject, func.count(Test.id))
            .outerjoin(Test, join_condition)
            .group_by(Subject.id)
            .order_by(Subject.name.asc())
        )
    else:
        stmt = (
            select(Subject, func.count(Test.id))
            .outerjoin(Test, Test.subject_id == Subject.id)
            .group_by(Subject.id)
            .order_by(Subject.name.asc())
        )
    rows = (await session.execute(stmt)).all()
    return [SubjectCard(subject=row[0], tests_count=int(row[1])) for row in rows]


async def create_subject(session: AsyncSession, name: str) -> Subject:
    cleaned = _clean_name(name)
    if await _named_exists(session, Subject, cleaned):
        raise ValueError("exists")
    subject = Subject(name=cleaned)
    session.add(subject)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ValueError("exists") from exc
    return subject


async def rename_subject(session: AsyncSession, subject: Subject, name: str) -> Subject:
    cleaned = _clean_name(name)
    if await _named_exists(session, Subject, cleaned, exclude_id=subject.id):
        raise ValueError("exists")
    subject.name = cleaned
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ValueError("exists") from exc
    return subject


async def delete_subject(session: AsyncSession, subject: Subject) -> None:
    count = int(
        (await session.execute(select(func.count(Test.id)).where(Test.subject_id == subject.id))).scalar_one()
    )
    if count:
        raise ValueError("has_tests")
    await session.delete(subject)
    await session.commit()


async def get_category(session: AsyncSession, category_id: int) -> Category | None:
    return await session.get(Category, category_id)


async def list_categories(session: AsyncSession) -> list[Category]:
    result = await session.execute(select(Category).order_by(Category.name.asc()))
    return list(result.scalars().all())


async def list_categories_with_counts(
    session: AsyncSession, *, available_only: bool = False, now: datetime | None = None
) -> list[SubjectCard]:
    now = ensure_aware(now) or utcnow()
    if available_only:
        join_condition = and_(Test.category_id == Category.id, *availability_conditions(now))
    else:
        join_condition = Test.category_id == Category.id
    stmt = (
        select(Category, func.count(Test.id))
        .outerjoin(Test, join_condition)
        .group_by(Category.id)
        .order_by(Category.name.asc())
    )
    rows = (await session.execute(stmt)).all()
    return [SubjectCard(subject=row[0], tests_count=int(row[1])) for row in rows]


async def create_category(session: AsyncSession, name: str) -> Category:
    cleaned = _clean_name(name)
    if await _named_exists(session, Category, cleaned):
        raise ValueError("exists")
    category = Category(name=cleaned)
    session.add(category)
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ValueError("exists") from exc
    return category


async def rename_category(session: AsyncSession, category: Category, name: str) -> Category:
    cleaned = _clean_name(name)
    if await _named_exists(session, Category, cleaned, exclude_id=category.id):
        raise ValueError("exists")
    category.name = cleaned
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ValueError("exists") from exc
    return category


async def delete_category(session: AsyncSession, category: Category) -> None:
    count = int(
        (
            await session.execute(select(func.count(Test.id)).where(Test.category_id == category.id))
        ).scalar_one()
    )
    if count:
        raise ValueError("has_tests")
    await session.delete(category)
    await session.commit()


async def _named_exists(session: AsyncSession, model, name: str, exclude_id: int | None = None) -> bool:
    stmt = select(model.id).where(func.lower(model.name) == name.lower())
    if exclude_id is not None:
        stmt = stmt.where(model.id != exclude_id)
    return (await session.execute(stmt.limit(1))).scalar_one_or_none() is not None


def _count_questions_subquery():
    return (
        select(func.count(Question.id))
        .where(Question.test_id == Test.id)
        .scalar_subquery()
    )


async def get_test(session: AsyncSession, test_id: int, *, with_questions: bool = False) -> Test | None:
    stmt = select(Test).where(Test.id == test_id).options(
        selectinload(Test.subject),
        selectinload(Test.category),
    )
    if with_questions:
        stmt = stmt.options(selectinload(Test.questions).selectinload(Question.options))
    return (await session.execute(stmt)).scalar_one_or_none()


async def count_questions(session: AsyncSession, test_id: int) -> int:
    return int(
        (
            await session.execute(select(func.count(Question.id)).where(Question.test_id == test_id))
        ).scalar_one()
    )


async def create_test(
    session: AsyncSession,
    *,
    title: str,
    subject_id: int,
    category_id: int,
    time_limit_seconds: int,
    created_by: int | None,
    description: str | None = None,
    available_from: datetime | None = None,
    available_until: datetime | None = None,
    is_active: bool = True,
) -> Test:
    cleaned_title = " ".join(title.split())
    if not (2 <= len(cleaned_title) <= 150):
        raise ValueError("invalid_title")
    if not (60 <= time_limit_seconds <= 86400):
        raise ValueError("invalid_time")
    validate_test_window(available_from, available_until)
    subject = await session.get(Subject, subject_id)
    category = await session.get(Category, category_id)
    if subject is None:
        raise LookupError("subject_not_found")
    if category is None:
        raise LookupError("category_not_found")
    test = Test(
        title=cleaned_title,
        description=description,
        subject_id=subject_id,
        category_id=category_id,
        time_limit_seconds=time_limit_seconds,
        created_by=created_by,
        available_from=ensure_aware(available_from),
        available_until=ensure_aware(available_until),
        is_active=is_active,
    )
    session.add(test)
    await session.commit()
    await session.refresh(test, attribute_names=["subject", "category"])
    return test


async def update_test_fields(session: AsyncSession, test: Test, **fields) -> Test:
    if "title" in fields:
        cleaned_title = " ".join(str(fields["title"]).split())
        if not (2 <= len(cleaned_title) <= 150):
            raise ValueError("invalid_title")
        fields["title"] = cleaned_title
    if "time_limit_seconds" in fields:
        value = fields["time_limit_seconds"]
        if not (60 <= value <= 86400):
            raise ValueError("invalid_time")
    if "available_from" in fields or "available_until" in fields:
        new_from = fields.get("available_from", test.available_from)
        new_until = fields.get("available_until", test.available_until)
        validate_test_window(new_from, new_until)
    for key, value in fields.items():
        if key in {"available_from", "available_until"}:
            value = ensure_aware(value)
        setattr(test, key, value)
    await session.commit()
    await session.refresh(test, attribute_names=["subject", "category"])
    return test


async def toggle_test_active(session: AsyncSession, test: Test) -> Test:
    test.is_active = not test.is_active
    await session.commit()
    return test


async def delete_test(session: AsyncSession, test: Test) -> None:
    await session.delete(test)
    await session.commit()


def _test_cards_stmt():
    return select(Test, _count_questions_subquery()).order_by(Test.id.desc())


async def list_available_tests(
    session: AsyncSession,
    *,
    page: int | None = None,
    per_page: int = 8,
    subject_id: int | None = None,
    now: datetime | None = None,
) -> tuple[list[TestCard], int]:
    now = ensure_aware(now) or utcnow()
    conditions = availability_conditions(now)
    if subject_id is not None:
        conditions.append(Test.subject_id == subject_id)
    total = int(
        (await session.execute(select(func.count(Test.id)).where(*conditions))).scalar_one()
    )
    stmt = _test_cards_stmt().where(*conditions)
    if page is not None:
        stmt = stmt.offset(page * per_page).limit(per_page)
    rows = (await session.execute(stmt)).all()
    return [TestCard(test=row[0], questions_count=int(row[1])) for row in rows], total


async def list_tests_admin(
    session: AsyncSession, page: int, per_page: int = 8
) -> tuple[list[TestCard], int]:
    total = int((await session.execute(select(func.count(Test.id)))).scalar_one())
    stmt = _test_cards_stmt().offset(page * per_page).limit(per_page)
    rows = (await session.execute(stmt)).all()
    return [TestCard(test=row[0], questions_count=int(row[1])) for row in rows], total


async def list_tests_for_import(
    session: AsyncSession, page: int, per_page: int = 8
) -> tuple[list[TestCard], int]:
    return await list_tests_admin(session, page, per_page)


async def count_attempts_for_test(session: AsyncSession, test_id: int) -> int:
    return int(
        (
            await session.execute(
                select(func.count(Attempt.id)).where(Attempt.test_id == test_id)
            )
        ).scalar_one()
    )


async def count_user_attempts_for_test(session: AsyncSession, user_id: int, test_id: int) -> int:
    return int(
        (
            await session.execute(
                select(func.count(Attempt.id)).where(
                    Attempt.user_id == user_id, Attempt.test_id == test_id
                )
            )
        ).scalar_one()
    )


async def count_tests_for_subject(session: AsyncSession, subject_id: int) -> int:
    return int(
        (
            await session.execute(select(func.count(Test.id)).where(Test.subject_id == subject_id))
        ).scalar_one()
    )


async def count_tests_for_category(session: AsyncSession, category_id: int) -> int:
    return int(
        (
            await session.execute(
                select(func.count(Test.id)).where(Test.category_id == category_id)
            )
        ).scalar_one()
    )


__all__ = [
    "Category",
    "Subject",
    "SubjectCard",
    "TEST_ACTIVE",
    "TEST_ENDED",
    "TEST_INACTIVE",
    "TEST_SCHEDULED",
    "TestCard",
    "availability_conditions",
    "count_attempts_for_test",
    "count_questions",
    "count_tests_for_category",
    "count_tests_for_subject",
    "count_user_attempts_for_test",
    "create_category",
    "create_subject",
    "create_test",
    "delete_category",
    "delete_subject",
    "delete_test",
    "get_category",
    "get_subject",
    "get_test",
    "list_available_tests",
    "list_categories",
    "list_categories_with_counts",
    "list_subjects",
    "list_subjects_with_counts",
    "list_tests_admin",
    "list_tests_for_import",
    "rename_category",
    "rename_subject",
    "test_status",
    "toggle_test_active",
    "update_test_fields",
    "validate_time_limit",
    "validate_test_window",
]
