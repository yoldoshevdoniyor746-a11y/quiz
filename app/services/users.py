from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.database.models import User
from app.utils.time import ensure_aware, utcnow

TOUCH_INTERVAL_SECONDS = 30


async def get_by_telegram_id(session: AsyncSession, telegram_id: int) -> User | None:
    result = await session.execute(select(User).where(User.telegram_id == telegram_id))
    return result.scalar_one_or_none()


async def get_by_id(session: AsyncSession, user_id: int) -> User | None:
    return await session.get(User, user_id)


async def create_user(
    session: AsyncSession,
    *,
    telegram_id: int,
    username: str | None,
    first_name: str,
    last_name: str,
    language: str,
) -> User:
    existing = await get_by_telegram_id(session, telegram_id)
    if existing is not None:
        return existing
    now = utcnow()
    user = User(
        telegram_id=telegram_id,
        username=username,
        first_name=first_name,
        last_name=last_name,
        language=language,
        created_at=now,
        updated_at=now,
        last_seen_at=now,
    )
    session.add(user)
    try:
        await session.commit()
    except IntegrityError:
        await session.rollback()
        existing = await get_by_telegram_id(session, telegram_id)
        if existing is not None:
            return existing
        raise
    return user


async def update_profile(
    session: AsyncSession,
    user: User,
    *,
    first_name: str | None = None,
    last_name: str | None = None,
    language: str | None = None,
) -> User:
    if first_name is not None:
        user.first_name = first_name
    if last_name is not None:
        user.last_name = last_name
    if language is not None:
        user.language = language
    await session.commit()
    return user


async def touch_last_seen(session: AsyncSession, user: User, now: datetime | None = None) -> bool:
    now = ensure_aware(now) or utcnow()
    last_seen = ensure_aware(user.last_seen_at)
    if last_seen is not None and (now - last_seen).total_seconds() < TOUCH_INTERVAL_SECONDS:
        return False
    user.last_seen_at = now
    await session.commit()
    return True


async def set_blocked(session: AsyncSession, user: User, blocked: bool) -> User:
    user.is_blocked = blocked
    await session.commit()
    return user


async def list_users(session: AsyncSession, page: int, per_page: int = 8) -> tuple[list[User], int]:
    total = int((await session.execute(select(func.count(User.id)))).scalar_one())
    stmt = (
        select(User)
        .order_by(User.id.asc())
        .offset(page * per_page)
        .limit(per_page)
    )
    users = list((await session.execute(stmt)).scalars().all())
    return users, total


def _escape_like(value: str) -> str:
    return value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")


async def search_users(
    session: AsyncSession, query: str, *, limit: int = 8, offset: int = 0
) -> tuple[list[User], int]:
    cleaned = " ".join((query or "").split())
    if not cleaned:
        users = list(
            (await session.execute(select(User).order_by(User.id.asc()).offset(offset).limit(limit)))
            .scalars()
            .all()
        )
        total = int((await session.execute(select(func.count(User.id)))).scalar_one())
        return users, total

    conditions = []
    public_id = cleaned[1:] if cleaned.startswith("#") else ""
    if public_id.isdigit():
        if len(public_id) > 9:
            return [], 0
        conditions.append(User.id == int(public_id))
    elif cleaned.isdigit():
        if len(cleaned) > 18:
            return [], 0
        number = int(cleaned)
        condition = User.telegram_id == number
        if len(cleaned) <= 9:
            condition = or_(condition, User.id == number)
        conditions.append(condition)
    else:
        tokens = cleaned.lstrip("@").split()[:5]
        for token in tokens:
            pattern = f"%{_escape_like(token)}%"
            conditions.append(
                or_(
                    User.username.ilike(pattern, escape="\\"),
                    User.first_name.ilike(pattern, escape="\\"),
                    User.last_name.ilike(pattern, escape="\\"),
                )
            )

    if not conditions:
        return [], 0
    where_clause = conditions[0]
    for condition in conditions[1:]:
        where_clause = where_clause & condition
    total = int(
        (await session.execute(select(func.count(User.id)).where(where_clause))).scalar_one()
    )
    users = list(
        (
            await session.execute(
                select(User)
                .where(where_clause)
                .order_by(User.id.asc())
                .offset(offset)
                .limit(limit)
            )
        )
        .scalars()
        .all()
    )
    return users, total
