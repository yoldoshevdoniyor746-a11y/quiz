from __future__ import annotations

import asyncio
import logging
import random
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import selectinload

from app.cache import BaseCache
from app.database.models import (
    ATTEMPT_COMPLETED,
    ATTEMPT_IN_PROGRESS,
    ATTEMPT_TIMED_OUT,
    Attempt,
    AttemptItem,
    Question,
    Test,
    User,
)
from app.services import catalog
from app.utils.time import ensure_aware, utcnow

logger = logging.getLogger(__name__)
_RNG = random.SystemRandom()


@dataclass
class StartOutcome:
    status: str
    attempt: Attempt | None = None
    reason: str | None = None


@dataclass
class ActionOutcome:
    status: str
    attempt: Attempt | None = None
    item: AttemptItem | None = None


@dataclass
class ExpiredNotice:
    telegram_id: int
    language: str
    attempt: Attempt = field(repr=False)


def remaining_seconds(attempt: Attempt, now: datetime | None = None) -> int:
    now = ensure_aware(now) or utcnow()
    return max(0, int((ensure_aware(attempt.expires_at) - now).total_seconds()))


def is_expired(attempt: Attempt, now: datetime | None = None) -> bool:
    now = ensure_aware(now) or utcnow()
    return ensure_aware(attempt.expires_at) <= now


def ordered_items(attempt: Attempt) -> list[AttemptItem]:
    return sorted(attempt.items, key=lambda item: item.position)


def item_at(attempt: Attempt, index: int) -> AttemptItem | None:
    items = ordered_items(attempt)
    if not items:
        return None
    index = max(0, min(len(items) - 1, index))
    return items[index]


def _items_loader():
    return selectinload(Attempt.items)


async def get_active_attempt(
    session: AsyncSession, user_id: int, *, for_update: bool = False
) -> Attempt | None:
    stmt = (
        select(Attempt)
        .where(Attempt.user_id == user_id, Attempt.status == ATTEMPT_IN_PROGRESS)
        .options(_items_loader())
        .order_by(Attempt.id.desc())
    )
    if for_update:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalars().first()


async def get_attempt(
    session: AsyncSession,
    user_id: int,
    attempt_id: int,
    *,
    for_update: bool = False,
) -> Attempt | None:
    stmt = (
        select(Attempt)
        .where(Attempt.id == attempt_id, Attempt.user_id == user_id)
        .options(_items_loader())
    )
    if for_update:
        stmt = stmt.with_for_update()
    return (await session.execute(stmt)).scalar_one_or_none()


def _build_attempt(user: User, test: Test, now: datetime) -> Attempt:
    questions: list[Question] = list(test.questions)
    _RNG.shuffle(questions)
    items: list[AttemptItem] = []
    for position, question in enumerate(questions):
        options = list(question.options)
        _RNG.shuffle(options)
        snapshot: list[dict] = []
        correct_keys: list[str] = []
        for index, option in enumerate(options):
            key = chr(ord("A") + index)
            snapshot.append(
                {
                    "key": key,
                    "text": option.text,
                    "is_correct": bool(option.is_correct),
                }
            )
            if option.is_correct:
                correct_keys.append(key)
        if not correct_keys:
            raise ValueError(f"question {question.id} has no correct options")
        items.append(
            AttemptItem(
                position=position,
                question_id=question.id,
                question_text=question.text,
                explanation=question.explanation,
                options=snapshot,
                correct_keys=correct_keys,
                selected=[],
                multiple=bool(question.multiple) or len(correct_keys) > 1,
                points=1,
            )
        )
    return Attempt(
        user_id=user.id,
        test_id=test.id,
        test_title=test.title,
        subject_id=test.subject_id,
        subject_name=test.subject.name if test.subject is not None else None,
        category_name=test.category.name if test.category is not None else None,
        status=ATTEMPT_IN_PROGRESS,
        started_at=now,
        expires_at=now + timedelta(seconds=test.time_limit_seconds),
        current_index=0,
        total_questions=len(items),
        max_score=len(items),
        items=items,
    )


async def _acquire_lock(cache: BaseCache, key: str, ttl: int = 15, tries: int = 10) -> str | None:
    for _ in range(tries):
        token = await cache.acquire_lock(key, ttl)
        if token:
            return token
        await asyncio.sleep(0.05)
    return None


async def start_attempt(
    session_factory: async_sessionmaker[AsyncSession],
    cache: BaseCache,
    user: User,
    test_id: int,
    now: datetime | None = None,
) -> StartOutcome:
    now = ensure_aware(now) or utcnow()
    lock_key = f"lock:start:{user.id}"
    token = await _acquire_lock(cache, lock_key, ttl=15)
    if token is None:
        return StartOutcome("busy")
    try:
        async with session_factory() as session:
            existing = await get_active_attempt(session, user.id)
            if existing is not None:
                return StartOutcome("already_active", existing)

            test = await catalog.get_test(session, test_id, with_questions=True)
            if test is None:
                return StartOutcome("not_found")
            status = catalog.test_status(test, now)
            if status != catalog.TEST_ACTIVE:
                return StartOutcome("unavailable", reason=status)
            if not test.questions:
                return StartOutcome("no_questions")

            try:
                attempt = _build_attempt(user, test, now)
            except ValueError:
                return StartOutcome("invalid")
            session.add(attempt)
            try:
                await session.commit()
            except IntegrityError:
                await session.rollback()
                existing = await get_active_attempt(session, user.id)
                if existing is not None:
                    return StartOutcome("already_active", existing)
                raise
            return StartOutcome("started", attempt)
    finally:
        await cache.release_lock(lock_key, token)


def _finalize_in_session(session: AsyncSession, attempt: Attempt, *, timed_out: bool, now: datetime) -> None:
    if attempt.status != ATTEMPT_IN_PROGRESS:
        return
    now = ensure_aware(now) or utcnow()
    started = ensure_aware(attempt.started_at)
    expires = ensure_aware(attempt.expires_at)
    limit = max(0, int((expires - started).total_seconds()))
    if is_expired(attempt, now):
        timed_out = True

    correct_count = 0
    wrong_count = 0
    unanswered_count = 0
    score = 0
    max_score = 0

    for item in sorted(attempt.items, key=lambda i: i.position):
        points = item.points or 1
        max_score += points
        selected = list(item.selected or [])
        correct = set(item.correct_keys or [])
        if not selected:
            unanswered_count += 1
            item.is_correct = None
            continue
        if set(selected) == correct:
            correct_count += 1
            score += points
            item.is_correct = True
        else:
            wrong_count += 1
            item.is_correct = False

    attempt.answered_count = correct_count + wrong_count
    attempt.correct_count = correct_count
    attempt.wrong_count = wrong_count
    attempt.unanswered_count = unanswered_count
    attempt.score = score
    attempt.max_score = max_score
    attempt.percentage = round((score / max_score) * 100.0, 2) if max_score else 0.0
    attempt.status = ATTEMPT_TIMED_OUT if timed_out else ATTEMPT_COMPLETED
    attempt.finished_at = now
    if timed_out:
        elapsed = float(limit)
        if started <= now:
            elapsed = min(elapsed, (now - started).total_seconds())
        attempt.duration_seconds = max(0, int(round(elapsed)))
    else:
        attempt.duration_seconds = max(0, int(round((now - started).total_seconds())))


async def resume_attempt(
    session: AsyncSession, user_id: int, now: datetime | None = None
) -> ActionOutcome:
    now = ensure_aware(now) or utcnow()
    attempt = await get_active_attempt(session, user_id, for_update=True)
    if attempt is None:
        return ActionOutcome("none")
    if is_expired(attempt, now):
        _finalize_in_session(session, attempt, timed_out=True, now=now)
        await session.commit()
        return ActionOutcome("expired", attempt)
    item = item_at(attempt, attempt.current_index)
    if item is None:
        _finalize_in_session(session, attempt, timed_out=False, now=now)
        await session.commit()
        return ActionOutcome("expired", attempt)
    return ActionOutcome("ok", attempt, item)


async def peek_attempt(
    session: AsyncSession, user_id: int, attempt_id: int, now: datetime | None = None
) -> ActionOutcome:
    now = ensure_aware(now) or utcnow()
    attempt = await get_attempt(session, user_id, attempt_id, for_update=True)
    if attempt is None:
        return ActionOutcome("not_found")
    if attempt.status != ATTEMPT_IN_PROGRESS:
        return ActionOutcome("finished", attempt)
    if is_expired(attempt, now):
        _finalize_in_session(session, attempt, timed_out=True, now=now)
        await session.commit()
        return ActionOutcome("expired", attempt)
    return ActionOutcome("ok", attempt, item_at(attempt, attempt.current_index))


async def answer_option(
    session: AsyncSession,
    user_id: int,
    attempt_id: int,
    item_id: int,
    option_key: str,
    now: datetime | None = None,
) -> ActionOutcome:
    now = ensure_aware(now) or utcnow()
    attempt = await get_attempt(session, user_id, attempt_id, for_update=True)
    if attempt is None:
        return ActionOutcome("not_found")
    if attempt.status != ATTEMPT_IN_PROGRESS:
        return ActionOutcome("finished", attempt)
    if is_expired(attempt, now):
        _finalize_in_session(session, attempt, timed_out=True, now=now)
        await session.commit()
        return ActionOutcome("expired", attempt)

    item = next((i for i in attempt.items if i.id == item_id), None)
    if item is None:
        return ActionOutcome("invalid_item", attempt)
    option_keys = {str(opt.get("key")) for opt in item.options or []}
    if option_key not in option_keys:
        return ActionOutcome("invalid_option", attempt)

    selected = list(item.selected or [])
    if item.multiple:
        if option_key in selected:
            selected.remove(option_key)
        else:
            selected.append(option_key)
        selected = sorted(set(selected))
    else:
        selected = [option_key]
    item.selected = selected
    item.answered_at = now if selected else None
    await session.commit()
    return ActionOutcome("ok", attempt, item)


async def move_attempt(
    session: AsyncSession,
    user_id: int,
    attempt_id: int,
    delta: int,
    now: datetime | None = None,
) -> ActionOutcome:
    now = ensure_aware(now) or utcnow()
    attempt = await get_attempt(session, user_id, attempt_id, for_update=True)
    if attempt is None:
        return ActionOutcome("not_found")
    if attempt.status != ATTEMPT_IN_PROGRESS:
        return ActionOutcome("finished", attempt)
    if is_expired(attempt, now):
        _finalize_in_session(session, attempt, timed_out=True, now=now)
        await session.commit()
        return ActionOutcome("expired", attempt)
    items = ordered_items(attempt)
    if not items:
        return ActionOutcome("invalid_item", attempt)
    new_index = max(0, min(len(items) - 1, attempt.current_index + delta))
    attempt.current_index = new_index
    await session.commit()
    return ActionOutcome("ok", attempt, items[new_index])


async def finish_attempt(
    session: AsyncSession,
    user_id: int,
    attempt_id: int,
    *,
    timed_out: bool = False,
    now: datetime | None = None,
) -> ActionOutcome:
    now = ensure_aware(now) or utcnow()
    attempt = await get_attempt(session, user_id, attempt_id, for_update=True)
    if attempt is None:
        return ActionOutcome("not_found")
    if attempt.status != ATTEMPT_IN_PROGRESS:
        return ActionOutcome("finished", attempt)
    _finalize_in_session(session, attempt, timed_out=timed_out, now=now)
    await session.commit()
    return ActionOutcome("ok", attempt)


async def finalize_expired_attempts(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    now: datetime | None = None,
    limit: int = 50,
) -> list[ExpiredNotice]:
    now = ensure_aware(now) or utcnow()
    async with session_factory() as session:
        ids = list(
            (
                await session.execute(
                    select(Attempt.id)
                    .where(Attempt.status == ATTEMPT_IN_PROGRESS, Attempt.expires_at <= now)
                    .order_by(Attempt.expires_at.asc())
                    .limit(limit)
                )
            )
            .scalars()
            .all()
        )

    notices: list[ExpiredNotice] = []
    for attempt_id in ids:
        try:
            async with session_factory() as session:
                attempt = (
                    await session.execute(
                        select(Attempt)
                        .where(Attempt.id == attempt_id)
                        .options(_items_loader())
                        .with_for_update()
                    )
                ).scalar_one_or_none()
                if attempt is None or attempt.status != ATTEMPT_IN_PROGRESS:
                    continue
                if not is_expired(attempt, now):
                    continue
                user = await session.get(User, attempt.user_id)
                _finalize_in_session(session, attempt, timed_out=True, now=now)
                await session.commit()
                if user is not None:
                    notices.append(
                        ExpiredNotice(
                            telegram_id=user.telegram_id,
                            language=user.language,
                            attempt=attempt,
                        )
                    )
        except Exception:
            logger.exception("Failed to finalize expired attempt %s", attempt_id)
    return notices
