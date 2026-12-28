from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database.models import (
    ATTEMPT_IN_PROGRESS,
    Attempt,
)
FINISHED_STATUSES = ("completed", "timed_out")


@dataclass
class UserStats:
    total: int
    avg_percentage: float
    best_percentage: float
    strongest: list[tuple[str, float, int]]


async def list_user_results(
    session: AsyncSession, user_id: int, page: int, per_page: int = 5
) -> tuple[list[Attempt], int]:
    conditions = (Attempt.user_id == user_id, Attempt.status != ATTEMPT_IN_PROGRESS)
    total = int(
        (await session.execute(select(func.count(Attempt.id)).where(*conditions))).scalar_one()
    )
    stmt = (
        select(Attempt)
        .where(*conditions)
        .order_by(Attempt.finished_at.desc(), Attempt.id.desc())
        .offset(page * per_page)
        .limit(per_page)
    )
    attempts = list((await session.execute(stmt)).scalars().all())
    return attempts, total


async def count_user_results(session: AsyncSession, user_id: int) -> int:
    return int(
        (
            await session.execute(
                select(func.count(Attempt.id)).where(
                    Attempt.user_id == user_id, Attempt.status != ATTEMPT_IN_PROGRESS
                )
            )
        ).scalar_one()
    )


async def get_user_attempt(
    session: AsyncSession,
    user_id: int,
    attempt_id: int,
    *,
    with_items: bool = False,
) -> Attempt | None:
    stmt = select(Attempt).where(Attempt.id == attempt_id, Attempt.user_id == user_id)
    if with_items:
        stmt = stmt.options(selectinload(Attempt.items))
    return (await session.execute(stmt)).scalar_one_or_none()


async def user_stats(session: AsyncSession, user_id: int) -> UserStats:
    row = (
        await session.execute(
            select(
                func.count(Attempt.id),
                func.coalesce(func.avg(Attempt.percentage), 0.0),
                func.coalesce(func.max(Attempt.percentage), 0.0),
            ).where(Attempt.user_id == user_id, Attempt.status.in_(FINISHED_STATUSES))
        )
    ).one()
    total = int(row[0] or 0)
    avg_percentage = round(float(row[1] or 0.0), 2)
    best_percentage = round(float(row[2] or 0.0), 2)

    strongest_rows = (
        await session.execute(
            select(
                Attempt.subject_name,
                func.avg(Attempt.percentage),
                func.count(Attempt.id),
            )
            .where(
                Attempt.user_id == user_id,
                Attempt.status.in_(FINISHED_STATUSES),
                Attempt.subject_name.is_not(None),
                Attempt.subject_name != "",
            )
            .group_by(Attempt.subject_name)
            .order_by(func.avg(Attempt.percentage).desc(), func.count(Attempt.id).desc())
            .limit(3)
        )
    ).all()
    strongest = [(str(r[0]), round(float(r[1] or 0.0), 2), int(r[2])) for r in strongest_rows]
    return UserStats(
        total=total,
        avg_percentage=avg_percentage,
        best_percentage=best_percentage,
        strongest=strongest,
    )


async def recent_results(session: AsyncSession, user_id: int, limit: int = 3) -> list[Attempt]:
    stmt = (
        select(Attempt)
        .where(Attempt.user_id == user_id, Attempt.status != ATTEMPT_IN_PROGRESS)
        .order_by(Attempt.finished_at.desc(), Attempt.id.desc())
        .limit(limit)
    )
    return list((await session.execute(stmt)).scalars().all())


__all__ = [
    "FINISHED_STATUSES",
    "UserStats",
    "count_user_results",
    "get_user_attempt",
    "list_user_results",
    "recent_results",
    "user_stats",
]
