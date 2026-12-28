from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import (
    Attempt,
    Category,
    Question,
    Subject,
    Test,
    User,
)
from app.services.results import FINISHED_STATUSES
from zoneinfo import ZoneInfo

from app.utils.time import (
    ensure_aware,
    local_day_start_utc,
    local_week_start_utc,
    utcnow,
)


@dataclass
class AdminOverview:
    total_users: int = 0
    active_users: int = 0
    blocked_users: int = 0
    new_users_today: int = 0
    new_users_week: int = 0
    finished_attempts: int = 0
    attempts_today: int = 0
    attempts_week: int = 0
    avg_percentage: float = 0.0
    subjects: int = 0
    categories: int = 0
    tests: int = 0
    questions: int = 0
    popular_subjects: list[tuple[str, int, float]] = field(default_factory=list)


async def admin_overview(
    session: AsyncSession, tz: ZoneInfo, now: datetime | None = None
) -> AdminOverview:
    now = ensure_aware(now) or utcnow()
    day_start = local_day_start_utc(tz, now)
    week_start = local_week_start_utc(tz, now)
    active_since = now - timedelta(days=7)

    overview = AdminOverview()

    overview.total_users = int((await session.execute(select(func.count(User.id)))).scalar_one())
    overview.active_users = int(
        (
            await session.execute(
                select(func.count(User.id)).where(User.last_seen_at >= active_since)
            )
        ).scalar_one()
    )
    overview.blocked_users = int(
        (
            await session.execute(
                select(func.count(User.id)).where(User.is_blocked.is_(True))
            )
        ).scalar_one()
    )
    overview.new_users_today = int(
        (
            await session.execute(
                select(func.count(User.id)).where(User.created_at >= day_start)
            )
        ).scalar_one()
    )
    overview.new_users_week = int(
        (
            await session.execute(
                select(func.count(User.id)).where(User.created_at >= week_start)
            )
        ).scalar_one()
    )

    finished_condition = Attempt.status.in_(FINISHED_STATUSES)
    row = (
        await session.execute(
            select(
                func.count(Attempt.id),
                func.coalesce(func.avg(Attempt.percentage), 0.0),
            ).where(finished_condition)
        )
    ).one()
    overview.finished_attempts = int(row[0] or 0)
    overview.avg_percentage = round(float(row[1] or 0.0), 1)
    overview.attempts_today = int(
        (
            await session.execute(
                select(func.count(Attempt.id)).where(
                    finished_condition, Attempt.finished_at >= day_start
                )
            )
        ).scalar_one()
    )
    overview.attempts_week = int(
        (
            await session.execute(
                select(func.count(Attempt.id)).where(
                    finished_condition, Attempt.finished_at >= week_start
                )
            )
        ).scalar_one()
    )

    overview.subjects = int((await session.execute(select(func.count(Subject.id)))).scalar_one())
    overview.categories = int((await session.execute(select(func.count(Category.id)))).scalar_one())
    overview.tests = int((await session.execute(select(func.count(Test.id)))).scalar_one())
    overview.questions = int((await session.execute(select(func.count(Question.id)))).scalar_one())

    popular_rows = (
        await session.execute(
            select(
                Subject.name,
                func.count(Attempt.id),
                func.coalesce(func.avg(Attempt.percentage), 0.0),
            )
            .join(Attempt, Attempt.subject_id == Subject.id)
            .where(finished_condition)
            .group_by(Subject.id, Subject.name)
            .order_by(func.count(Attempt.id).desc(), Subject.name.asc())
            .limit(5)
        )
    ).all()
    overview.popular_subjects = [
        (str(r[0]), int(r[1]), round(float(r[2] or 0.0), 1)) for r in popular_rows
    ]
    return overview


async def panel_counts(session: AsyncSession) -> tuple[int, int, int, int]:
    """Return (users, tests, questions, finished_attempts)."""
    users = int((await session.execute(select(func.count(User.id)))).scalar_one())
    tests = int((await session.execute(select(func.count(Test.id)))).scalar_one())
    questions = int((await session.execute(select(func.count(Question.id)))).scalar_one())
    attempts = int(
        (
            await session.execute(
                select(func.count(Attempt.id)).where(Attempt.status.in_(FINISHED_STATUSES))
            )
        ).scalar_one()
    )
    return users, tests, questions, attempts
