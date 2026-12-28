from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import desc, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import Attempt, User
from app.services.results import FINISHED_STATUSES
from app.utils.time import ensure_aware


@dataclass
class RatingRow:
    user_id: int
    name: str
    total_score: int
    attempts_count: int
    avg_percentage: float
    best_percentage: float


@dataclass
class BestAttemptRow:
    attempt_id: int
    user_id: int
    name: str
    test_title: str
    percentage: float
    score: int
    max_score: int
    finished_at: datetime | None


async def _rating_page(
    session: AsyncSession,
    *,
    since: datetime | None,
    subject_id: int | None,
    limit: int,
    offset: int,
) -> tuple[list[RatingRow], bool]:
    total_score = func.coalesce(func.sum(Attempt.score), 0)
    attempts_count = func.count(Attempt.id)
    avg_percentage = func.coalesce(func.avg(Attempt.percentage), 0.0)
    best_percentage = func.coalesce(func.max(Attempt.percentage), 0.0)

    conditions = [Attempt.status.in_(FINISHED_STATUSES), User.is_blocked.is_(False)]
    if since is not None:
        conditions.append(Attempt.finished_at >= since)
    if subject_id is not None:
        conditions.append(Attempt.subject_id == subject_id)

    stmt = (
        select(
            User.id,
            User.first_name,
            User.last_name,
            total_score.label("total_score"),
            attempts_count.label("attempts_count"),
            avg_percentage.label("avg_percentage"),
            best_percentage.label("best_percentage"),
        )
        .join(Attempt, Attempt.user_id == User.id)
        .where(*conditions)
        .group_by(User.id)
        .order_by(
            desc("total_score"),
            desc("avg_percentage"),
            desc("attempts_count"),
            User.id.asc(),
        )
        .offset(offset)
        .limit(limit + 1)
    )
    rows = (await session.execute(stmt)).all()
    has_more = len(rows) > limit
    result: list[RatingRow] = []
    for row in rows[:limit]:
        result.append(
            RatingRow(
                user_id=int(row[0]),
                name=f"{row[1]} {row[2]}".strip(),
                total_score=int(row[3] or 0),
                attempts_count=int(row[4] or 0),
                avg_percentage=round(float(row[5] or 0.0), 1),
                best_percentage=round(float(row[6] or 0.0), 1),
            )
        )
    return result, has_more


async def overall_rating_page(
    session: AsyncSession,
    *,
    limit: int = 10,
    offset: int = 0,
    since: datetime | None = None,
) -> tuple[list[RatingRow], bool]:
    return await _rating_page(session, since=since, subject_id=None, limit=limit, offset=offset)


async def subject_rating_page(
    session: AsyncSession,
    subject_id: int,
    *,
    limit: int = 10,
    offset: int = 0,
    since: datetime | None = None,
) -> tuple[list[RatingRow], bool]:
    return await _rating_page(
        session, since=since, subject_id=subject_id, limit=limit, offset=offset
    )


async def rated_subject_ids(session: AsyncSession) -> set[int]:
    stmt = (
        select(Attempt.subject_id)
        .join(User, User.id == Attempt.user_id)
        .where(
            Attempt.subject_id.is_not(None),
            Attempt.status.in_(FINISHED_STATUSES),
            User.is_blocked.is_(False),
        )
        .distinct()
    )
    rows = (await session.execute(stmt)).scalars().all()
    return {int(subject_id) for subject_id in rows if subject_id is not None}


async def best_attempts_page(
    session: AsyncSession, *, limit: int = 10, offset: int = 0
) -> tuple[list[BestAttemptRow], bool]:
    stmt = (
        select(Attempt, User.id, User.first_name, User.last_name)
        .join(User, User.id == Attempt.user_id)
        .where(Attempt.status.in_(FINISHED_STATUSES), User.is_blocked.is_(False))
        .order_by(
            Attempt.percentage.desc(),
            Attempt.score.desc(),
            Attempt.duration_seconds.asc(),
            Attempt.finished_at.asc(),
            Attempt.id.asc(),
        )
        .offset(offset)
        .limit(limit + 1)
    )
    rows = (await session.execute(stmt)).all()
    has_more = len(rows) > limit
    result: list[BestAttemptRow] = []
    for attempt, user_id, first_name, last_name in rows[:limit]:
        result.append(
            BestAttemptRow(
                attempt_id=attempt.id,
                user_id=int(user_id),
                name=f"{first_name} {last_name}".strip(),
                test_title=attempt.test_title,
                percentage=round(float(attempt.percentage or 0.0), 1),
                score=int(attempt.score or 0),
                max_score=int(attempt.max_score or 0),
                finished_at=ensure_aware(attempt.finished_at),
            )
        )
    return result, has_more
