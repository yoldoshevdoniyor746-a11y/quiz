from __future__ import annotations

from aiogram import F, Router
from aiogram.filters import Command
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config.settings import Settings
from app.keyboards.admin import admin_back_panel_kb, admin_panel_kb
from app.services import stats as stats_service
from app.utils.i18n import t
from app.utils.render import fmt_pct
from app.utils.text import esc
from app.utils.time import format_datetime, utcnow
from app.utils.ui import edit_or_send, safe_answer

router = Router(name="admin_panel")


async def _panel_text(session, lang: str) -> str:
    users, tests, questions, attempts = await stats_service.panel_counts(session)
    return t(
        "ad.panel_title",
        lang,
        users=users,
        tests=tests,
        questions=questions,
        attempts=attempts,
    )


@router.message(Command("admin"))
async def admin_command(
    message: Message, state: FSMContext, lang: str, session
) -> None:
    await state.clear()
    text = await _panel_text(session, lang)
    await message.answer(text, reply_markup=admin_panel_kb(lang))


@router.callback_query(F.data == "m:admin")
@router.callback_query(F.data == "ad:panel")
async def admin_panel(
    callback: CallbackQuery, state: FSMContext, lang: str, session
) -> None:
    await state.clear()
    text = await _panel_text(session, lang)
    await safe_answer(callback)
    await edit_or_send(callback, text, admin_panel_kb(lang))


@router.callback_query(F.data == "ad:stats")
async def admin_stats(
    callback: CallbackQuery,
    state: FSMContext,
    lang: str,
    session,
    settings: Settings,
) -> None:
    await state.clear()
    overview = await stats_service.admin_overview(session, settings.tz)
    lines = [
        t("ad.stats_title", lang),
        "",
        t(
            "ad.stats_users",
            lang,
            total=overview.total_users,
            active=overview.active_users,
            blocked=overview.blocked_users,
        ),
        t(
            "ad.stats_new",
            lang,
            today=overview.new_users_today,
            week=overview.new_users_week,
        ),
        t(
            "ad.stats_attempts",
            lang,
            total=overview.finished_attempts,
            today=overview.attempts_today,
            week=overview.attempts_week,
        ),
        t("ad.stats_avg", lang, avg=fmt_pct(overview.avg_percentage)),
        t(
            "ad.stats_content",
            lang,
            subjects=overview.subjects,
            categories=overview.categories,
            tests=overview.tests,
            questions=overview.questions,
        ),
        "",
        t("ad.stats_popular_title", lang),
    ]
    if overview.popular_subjects:
        for name, attempts, avg in overview.popular_subjects:
            lines.append(
                t(
                    "ad.stats_popular_line",
                    lang,
                    name=esc(name),
                    attempts=attempts,
                    avg=fmt_pct(avg),
                )
            )
    else:
        lines.append(t("ad.stats_popular_empty", lang))
    lines.extend(
        ["", t("ad.stats_time", lang, date=format_datetime(utcnow(), settings.tz))]
    )
    await safe_answer(callback)
    await edit_or_send(callback, "\n".join(lines), admin_back_panel_kb(lang))
