from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery

from app.config.settings import Settings
from app.database.models import User
from app.keyboards.common import back_to_menu_kb, clamp_page
from app.keyboards.rating import rating_subjects_kb, rating_view_kb
from app.middlewares.state import ClearStateMiddleware
from app.services import catalog
from app.services import ratings as ratings_service
from app.utils.i18n import t
from app.utils.render import fmt_pct
from app.utils.text import esc
from app.utils.time import format_date, format_datetime, local_week_start_utc
from app.utils.ui import edit_or_send, parse_int, safe_answer, split_callback

router = Router(name="rating")
router.callback_query.middleware(ClearStateMiddleware())
PER_PAGE = 10
SUBJECTS_PER_PAGE = 8


async def _not_registered(callback: CallbackQuery, lang: str) -> None:
    await safe_answer(callback, t("common.not_registered", lang), show_alert=True)


def _scope(value: str | None) -> int:
    return 100 if value == "100" else 10


def _max_page(scope: int) -> int:
    return max(0, (scope - 1) // PER_PAGE)


def _rating_lines(rows, offset: int, user_id: int, lang: str) -> list[str]:
    lines: list[str] = []
    for index, row in enumerate(rows):
        rank = offset + index + 1
        you = t("rating.you", lang) if row.user_id == user_id else ""
        lines.append(
            t(
                "rating.line",
                lang,
                rank=rank,
                name=esc(row.name),
                score=row.total_score,
                attempts=row.attempts_count,
                avg=fmt_pct(row.avg_percentage),
                you=you,
            )
        )
    return lines


async def _show_overall(
    callback: CallbackQuery,
    session,
    user: User,
    lang: str,
    settings: Settings,
    kind: str,
    scope: int,
    page: int,
) -> None:
    page = max(0, min(page, _max_page(scope)))
    since = local_week_start_utc(settings.tz) if kind == "week" else None
    rows, has_more = await ratings_service.overall_rating_page(
        session, limit=PER_PAGE, offset=page * PER_PAGE, since=since
    )
    if not rows and page > 0:
        page = 0
        rows, has_more = await ratings_service.overall_rating_page(
            session, limit=PER_PAGE, offset=0, since=since
        )
    has_next = bool(has_more) and (page + 1) * PER_PAGE < scope
    parts = [t(f"rating.subtitle_{kind}", lang, scope=scope)]
    if kind == "week" and since is not None:
        parts.append(t("rating.week_period", lang, start=format_date(since, settings.tz)))
    parts.append("")
    lines = _rating_lines(rows, page * PER_PAGE, user.id, lang)
    parts.extend(lines if lines else [t("rating.empty", lang)])
    kb = rating_view_kb(
        kind, scope, page, None, lang, has_prev=page > 0, has_next=has_next
    )
    await edit_or_send(callback, "\n".join(parts), kb)


async def _show_subject(
    callback: CallbackQuery,
    session,
    user: User,
    lang: str,
    subject_id: int,
    scope: int,
    page: int,
) -> bool:
    subject = await catalog.get_subject(session, subject_id)
    if subject is None:
        await safe_answer(callback, t("ad.subject_not_found", lang), show_alert=True)
        return False
    page = max(0, min(page, _max_page(scope)))
    rows, has_more = await ratings_service.subject_rating_page(
        session, subject_id, limit=PER_PAGE, offset=page * PER_PAGE
    )
    if not rows and page > 0:
        page = 0
        rows, has_more = await ratings_service.subject_rating_page(
            session, subject_id, limit=PER_PAGE, offset=0
        )
    has_next = bool(has_more) and (page + 1) * PER_PAGE < scope
    parts = [t("rating.subtitle_subject", lang, subject=esc(subject.name), scope=scope), ""]
    lines = _rating_lines(rows, page * PER_PAGE, user.id, lang)
    parts.extend(lines if lines else [t("rating.empty", lang)])
    kb = rating_view_kb(
        "sub", scope, page, subject_id, lang, has_prev=page > 0, has_next=has_next
    )
    await edit_or_send(callback, "\n".join(parts), kb)
    return True


async def _show_best(
    callback: CallbackQuery,
    session,
    lang: str,
    settings: Settings,
    page: int,
) -> None:
    page = max(0, page)
    rows, has_more = await ratings_service.best_attempts_page(
        session, limit=PER_PAGE, offset=page * PER_PAGE
    )
    if not rows and page > 0:
        page = 0
        rows, has_more = await ratings_service.best_attempts_page(
            session, limit=PER_PAGE, offset=0
        )
    parts = [t("rating.subtitle_best", lang), ""]
    if rows:
        for index, row in enumerate(rows):
            parts.append(
                t(
                    "rating.best_line",
                    lang,
                    rank=page * PER_PAGE + index + 1,
                    name=esc(row.name),
                    title=esc(row.test_title),
                    percentage=fmt_pct(row.percentage),
                    score=row.score,
                    max_score=row.max_score,
                    date=format_datetime(row.finished_at, settings.tz),
                )
            )
    else:
        parts.append(t("rating.best_empty", lang))
    kb = rating_view_kb(
        "best", PER_PAGE, page, None, lang, has_prev=page > 0, has_next=has_more
    )
    await edit_or_send(callback, "\n".join(parts), kb)


async def _show_rating_subjects(
    callback: CallbackQuery, session, lang: str, page: int
) -> None:
    rated_ids = await ratings_service.rated_subject_ids(session)
    cards = [
        card
        for card in await catalog.list_subjects_with_counts(session)
        if card.subject.id in rated_ids
    ]
    total = len(cards)
    page, pages = clamp_page(max(0, page), total, SUBJECTS_PER_PAGE)
    if total == 0:
        await edit_or_send(
            callback,
            t("rating.subjects_title", lang) + "\n\n" + t("rating.subjects_empty", lang),
            back_to_menu_kb(lang),
        )
        return
    start = page * SUBJECTS_PER_PAGE
    chunk = cards[start : start + SUBJECTS_PER_PAGE]
    text = t("rating.subjects_title", lang) + "\n\n" + t(
        "common.page", lang, page=page + 1, pages=pages
    )
    await edit_or_send(
        callback, text, rating_subjects_kb(chunk, page, total, SUBJECTS_PER_PAGE, lang)
    )


@router.callback_query(F.data == "m:rating")
async def menu_rating(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
    state: FSMContext,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    await state.clear()
    await safe_answer(callback)
    await _show_overall(callback, session, user, lang, settings, "all", 10, 0)


@router.callback_query(F.data.startswith("rt:all:"))
@router.callback_query(F.data.startswith("rt:week:"))
async def overall_rating(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    parts = split_callback(callback.data or "")
    kind = parts[1] if len(parts) > 1 else "all"
    scope = _scope(parts[2] if len(parts) > 2 else None)
    page = parse_int(parts[3], 0) if len(parts) > 3 else 0
    await safe_answer(callback)
    await _show_overall(callback, session, user, lang, settings, kind, scope, page or 0)


@router.callback_query(F.data.startswith("rt:sub:"))
async def subject_rating(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    parts = split_callback(callback.data or "")
    subject_id = parse_int(parts[2]) if len(parts) > 2 else None
    if subject_id is None:
        await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
        return
    scope = _scope(parts[3] if len(parts) > 3 else None)
    page = parse_int(parts[4], 0) if len(parts) > 4 else 0
    ok = await _show_subject(
        callback, session, user, lang, subject_id, scope, page or 0
    )
    if ok:
        await safe_answer(callback)


@router.callback_query(F.data.startswith("rt:best:"))
async def best_rating(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
    settings: Settings,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    parts = split_callback(callback.data or "")
    page = parse_int(parts[2], 0) if len(parts) > 2 else 0
    await safe_answer(callback)
    await _show_best(callback, session, lang, settings, page or 0)


@router.callback_query(F.data.startswith("rt:subs:"))
async def rating_subjects(
    callback: CallbackQuery,
    user: User | None,
    lang: str,
    session,
) -> None:
    if user is None:
        await _not_registered(callback, lang)
        return
    parts = split_callback(callback.data or "")
    page = parse_int(parts[2], 0) if len(parts) > 2 else 0
    await safe_answer(callback)
    await _show_rating_subjects(callback, session, lang, page or 0)
