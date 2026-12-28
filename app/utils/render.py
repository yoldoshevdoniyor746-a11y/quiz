from __future__ import annotations

from aiogram.types import InlineKeyboardMarkup

from app.database.models import Attempt, AttemptItem, Question, Test, User
from app.keyboards.tests import question_kb
from app.services import attempts as attempts_service
from app.services import catalog
from app.services.import_export import ParseIssue
from app.utils.i18n import t
from app.utils.text import esc, truncate
from app.utils.time import (
    format_datetime,
    format_countdown,
    split_duration,
    utcnow,
)


def fmt_pct(value: float | None) -> str:
    number = round(float(value or 0.0), 2)
    if abs(number - round(number)) < 1e-9:
        return str(int(round(number)))
    return f"{number:.2f}".rstrip("0").rstrip(".")


def fmt_duration(seconds: int | None, lang: str) -> str:
    minutes, secs = split_duration(seconds)
    return t("result.duration", lang, m=minutes, s=secs)


def progress_bar(current: int, total: int, width: int = 10) -> str:
    total = max(1, total)
    filled = max(1, min(width, round((current / total) * width)))
    return "▰" * filled + "▱" * (width - filled)


def render_main_menu(
    user: User,
    lang: str,
    is_admin: bool = False,
    active: Attempt | None = None,
    now=None,
) -> str:
    text = t("menu.title", lang, name=esc(user.first_name), public_id=user.public_id)
    if active is not None:
        remaining = attempts_service.remaining_seconds(active, now)
        text += "\n\n" + t(
            "menu.active_notice",
            lang,
            title=esc(active.test_title),
            time=format_countdown(remaining),
        )
    return text


def render_question(attempt: Attempt, item: AttemptItem, lang: str, now=None) -> tuple[str, InlineKeyboardMarkup]:
    total = max(1, attempt.total_questions)
    number = item.position + 1
    remaining = attempts_service.remaining_seconds(attempt, now)
    percent = round(number / total * 100)
    header = t(
        "flow.header",
        lang,
        title=esc(attempt.test_title),
        number=number,
        total=total,
        time=format_countdown(remaining),
        bar=progress_bar(number, total),
        percent=percent,
    )
    hint = t("flow.hint_multi" if item.multiple else "flow.hint_single", lang)
    text = f"{header}\n\n{esc(item.question_text)}\n\n{hint}\n{t('flow.hint_edit', lang)}"
    return text, question_kb(attempt, item, lang)


def render_active_attempt(attempt: Attempt, lang: str, now=None) -> str:
    remaining = attempts_service.remaining_seconds(attempt, now)
    current = min(max(1, attempt.current_index + 1), max(1, attempt.total_questions))
    text = t("tests.active_title", lang) + "\n\n" + t(
        "tests.active_body",
        lang,
        title=esc(attempt.test_title),
        current=current,
        total=attempt.total_questions,
        time=format_countdown(remaining),
    )
    return text


def render_test_detail(
    test: Test,
    questions_count: int,
    attempts_count: int,
    lang: str,
    tz,
    now=None,
) -> tuple[str, bool, str | None]:
    now = now or utcnow()
    status = catalog.test_status(test, now)
    subject_name = test.subject.name if test.subject is not None else t("ad.no_value", lang)
    category_name = test.category.name if test.category is not None else t("ad.no_value", lang)
    text = t("tests.detail_title", lang, title=esc(test.title))
    text += "\n\n" + t(
        "tests.detail_info",
        lang,
        subject=esc(subject_name),
        category=esc(category_name),
        questions=questions_count,
        minutes=test.time_limit_seconds // 60,
        attempts=attempts_count,
    )
    if test.description:
        text += t("tests.detail_desc", lang, description=esc(test.description))

    reason: str | None = None
    can_start = False
    if status == catalog.TEST_ACTIVE:
        if questions_count <= 0:
            reason = t("tests.no_questions", lang)
        else:
            can_start = True
    elif status == catalog.TEST_SCHEDULED:
        reason = t("tests.status_scheduled", lang, date=format_datetime(test.available_from, tz))
    elif status == catalog.TEST_ENDED:
        reason = t("tests.status_ended", lang, date=format_datetime(test.available_until, tz))
    else:
        reason = t("tests.status_inactive", lang)
    if reason:
        text += "\n\n" + reason
    return text, can_start, reason


def render_result_summary(attempt: Attempt, lang: str, tz) -> str:
    title_key = "result.title_timeout" if attempt.status == "timed_out" else "result.title"
    lines = [
        t(title_key, lang),
        "",
        t("result.test", lang, title=esc(attempt.test_title)),
        t("result.score", lang, score=attempt.score, max_score=attempt.max_score),
        t("result.percent", lang, percentage=fmt_pct(attempt.percentage)),
        t("result.correct", lang, count=attempt.correct_count),
        t("result.wrong", lang, count=attempt.wrong_count),
        t("result.unanswered", lang, count=attempt.unanswered_count),
        t("result.time_spent", lang, duration=fmt_duration(attempt.duration_seconds, lang)),
        t("result.date", lang, date=format_datetime(attempt.finished_at, tz)),
    ]
    return "\n".join(lines)


def fmt_selected_keys(keys: list[str]) -> str:
    keys = sorted(set(keys or []))
    return ", ".join(keys) if keys else "—"


def render_analysis_item(attempt: Attempt, item: AttemptItem, index: int, lang: str) -> str:
    items = attempts_service.ordered_items(attempt)
    total = max(1, len(items))
    index = max(0, min(index, total - 1))
    item = items[index]
    selected = set(item.selected or [])
    correct = set(item.correct_keys or [])
    lines = [
        t("flow.analysis_header", lang, number=index + 1, total=total),
        "",
        esc(item.question_text),
        "",
    ]
    for option in item.options or []:
        key = str(option.get("key"))
        text = str(option.get("text", ""))
        mark = "  ✅" if key in correct else ""
        if key in selected:
            mark = ("  ✅" if key in correct else "  ❌") + t("flow.selected_suffix", lang)
        lines.append(f"{key}) {esc(text)}{mark}")

    lines.append("")
    your = fmt_selected_keys(list(selected)) if selected else t("flow.no_answer", lang)
    right = fmt_selected_keys(list(correct))
    lines.append(t("flow.your_answer", lang, answer=esc(your)))
    lines.append(t("flow.correct_answer", lang, answer=esc(right)))
    if not selected:
        status = t("flow.status_unanswered", lang)
    elif selected == correct:
        status = t("flow.status_correct", lang)
    else:
        status = t("flow.status_wrong", lang)
    lines.append(t("flow.q_status", lang, status=status))
    if item.explanation:
        lines.append(t("flow.explanation", lang, text=esc(item.explanation)))
    return "\n".join(lines)


def question_options_text(options: list[str], correct_keys: list[str] | None = None, lang: str = "uz") -> str:
    lines = []
    for index, text in enumerate(options):
        key = chr(ord("A") + index)
        line = t("ad.option_line", lang, key=key, text=esc(text))
        if correct_keys and key in correct_keys:
            line += " ✅"
        lines.append(line)
    return "\n".join(lines)


def question_preview(text: str, options: list[str], lang: str, correct_keys: list[str] | None = None) -> str:
    opts = question_options_text(options, correct_keys, lang)
    return f"<i>{esc(text)}</i>\n\n{opts}"


def render_admin_question(question: Question, lang: str) -> str:
    correct_keys = [chr(ord("A") + option.position) for option in question.options if option.is_correct]
    options_text = question_options_text([option.text for option in question.options], correct_keys, lang)
    qtype = t("ad.qtype_multiple" if question.multiple else "ad.qtype_single", lang)
    explanation = esc(question.explanation) if question.explanation else "—"
    return t(
        "ad.question_detail",
        lang,
        num=question.position + 1,
        text=esc(question.text),
        options=options_text,
        correct=", ".join(correct_keys),
        explanation=explanation,
        qtype=qtype,
    )


def issue_to_text(issue: ParseIssue, lang: str) -> str:
    msg = t(f"ad.import_err.{issue.code}", lang)
    if issue.detail:
        msg = f"{msg} ({issue.detail})"
    msg = esc(msg)
    if issue.line is not None:
        return "• " + t("ad.import_line_error", lang, line=issue.line, error=msg)
    return f"• {msg}"


def render_issues(issues: list[ParseIssue], lang: str, limit: int = 10) -> str:
    parts = [issue_to_text(issue, lang) for issue in issues[:limit]]
    if len(issues) > limit:
        parts.append("…")
    return "\n".join(parts)


__all__ = [
    "fmt_duration",
    "fmt_pct",
    "fmt_selected_keys",
    "issue_to_text",
    "progress_bar",
    "question_options_text",
    "question_preview",
    "render_active_attempt",
    "render_admin_question",
    "render_analysis_item",
    "render_issues",
    "render_main_menu",
    "render_question",
    "render_result_summary",
    "render_test_detail",
    "truncate",
]
