from __future__ import annotations

import csv
import io
import logging
from dataclasses import dataclass, field
from datetime import datetime

from openpyxl import Workbook, load_workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database.models import Attempt
from app.services.questions import (
    MAX_EXPLANATION_LEN,
    MAX_OPTION_LEN,
    MAX_QUESTION_LEN,
    QuestionPayload,
    validate_question_payload,
)
from app.utils.text import clean_multiline, clean_single_line, normalize_correct_letters
from app.utils.time import ensure_aware, format_datetime
from zoneinfo import ZoneInfo

logger = logging.getLogger(__name__)

MAX_IMPORT_FILE_BYTES = 2 * 1024 * 1024
MAX_IMPORT_ROWS = 500
MAX_EXPORT_ROWS = 20000

REQUIRED_COLUMNS = ("question", "option_a", "option_b", "option_c", "option_d", "correct")
OPTIONAL_COLUMNS = ("explanation",)
ALL_COLUMNS = REQUIRED_COLUMNS + OPTIONAL_COLUMNS


@dataclass
class ParseIssue:
    code: str
    line: int | None = None
    detail: str = ""


@dataclass
class ParsedQuestion:
    line: int
    text: str
    options: list[str]
    correct_keys: list[str]
    multiple: bool
    explanation: str | None

    def to_payload(self) -> QuestionPayload:
        return QuestionPayload(
            text=self.text,
            options=self.options,
            correct_keys=self.correct_keys,
            multiple=self.multiple,
            explanation=self.explanation,
        )


@dataclass
class ParseResult:
    rows: list[ParsedQuestion] = field(default_factory=list)
    errors: list[ParseIssue] = field(default_factory=list)


def _normalize_header(value: object) -> str:
    return str(value or "").strip().lower().replace(" ", "_").replace("-", "_")


def _cell_to_str(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, float):
        if value.is_integer():
            return str(int(value))
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    return str(value)


def _read_csv_rows(data: bytes) -> list[list[object]]:
    last_error: Exception | None = None
    for encoding in ("utf-8-sig", "cp1251"):
        try:
            text = data.decode(encoding)
            break
        except UnicodeDecodeError as exc:
            last_error = exc
    else:
        raise ValueError("encoding") from last_error
    if not text.strip():
        return []
    delimiter = ","
    first_line = text.splitlines()[0]
    if first_line.count(";") > first_line.count(","):
        delimiter = ";"
    elif "\t" in first_line and first_line.count("\t") > first_line.count(","):
        delimiter = "\t"
    reader = csv.reader(io.StringIO(text), delimiter=delimiter)
    return [[cell for cell in row] for row in reader]


def _read_xlsx_rows(data: bytes) -> list[list[object]]:
    workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    try:
        sheet = workbook.active
        if sheet is None:
            return []
        rows: list[list[object]] = []
        for row in sheet.iter_rows(values_only=True):
            rows.append(list(row))
        return rows
    finally:
        workbook.close()


def _is_empty_row(row: list[object]) -> bool:
    return all(_cell_to_str(cell).strip() == "" for cell in row)


def parse_questions_file(data: bytes, filename: str) -> ParseResult:
    result = ParseResult()
    if len(data) > MAX_IMPORT_FILE_BYTES:
        result.errors.append(ParseIssue("too_large"))
        return result

    lower_name = (filename or "").lower().strip()
    if lower_name.endswith(".csv"):
        kind = "csv"
    elif lower_name.endswith(".xlsx") or lower_name.endswith(".xlsm"):
        kind = "xlsx"
    else:
        result.errors.append(ParseIssue("unsupported_type"))
        return result

    try:
        rows = _read_csv_rows(data) if kind == "csv" else _read_xlsx_rows(data)
    except Exception as exc:  # noqa: BLE001 - any parser failure is reported to the admin
        logger.info("Import file could not be read: %s", exc)
        detail = "invalid_encoding" if str(exc) == "encoding" else exc.__class__.__name__
        result.errors.append(ParseIssue("unreadable", detail=detail))
        return result

    non_empty = [(index + 1, row) for index, row in enumerate(rows) if not _is_empty_row(row)]
    if not non_empty:
        result.errors.append(ParseIssue("empty_file"))
        return result

    header_line, header_row = non_empty[0]
    header_map: dict[str, int] = {}
    for index, cell in enumerate(header_row):
        name = _normalize_header(cell)
        if name and name not in header_map:
            header_map[name] = index
    missing = [column for column in REQUIRED_COLUMNS if column not in header_map]
    if missing:
        result.errors.append(ParseIssue("missing_columns", line=header_line, detail=", ".join(missing)))
        return result

    data_rows = non_empty[1:]
    if len(data_rows) > MAX_IMPORT_ROWS:
        result.errors.append(ParseIssue("too_many_rows", detail=str(MAX_IMPORT_ROWS)))
        return result

    for line, row in data_rows:
        def cell(column: str) -> str:
            index = header_map.get(column)
            if index is None or index >= len(row):
                return ""
            return _cell_to_str(row[index])

        try:
            question_text = clean_multiline(cell("question"), 3, MAX_QUESTION_LEN)
            if question_text is None:
                raise ValueError("question")

            options: list[str] = []
            seen: set[str] = set()
            for column in ("option_a", "option_b", "option_c", "option_d"):
                option_text = clean_single_line(cell(column), 1, MAX_OPTION_LEN)
                if option_text is None:
                    raise ValueError("option")
                folded = option_text.casefold()
                if folded in seen:
                    raise ValueError("option")
                seen.add(folded)
                options.append(option_text)

            try:
                correct_keys = normalize_correct_letters(cell("correct"))
            except ValueError as exc:
                raise ValueError("correct") from exc
            correct_keys = sorted(set(correct_keys), key=lambda key: "ABCD".index(key))
            multiple = len(correct_keys) > 1

            explanation_raw = cell("explanation")
            explanation: str | None = None
            if explanation_raw.strip():
                explanation = clean_multiline(explanation_raw, 1, MAX_EXPLANATION_LEN)
                if explanation is None:
                    raise ValueError("explanation")

            validated = validate_question_payload(
                text=question_text,
                options=options,
                correct_keys=correct_keys,
                multiple=multiple,
                explanation=explanation,
            )
            result.rows.append(
                ParsedQuestion(
                    line=line,
                    text=validated.text,
                    options=validated.options,
                    correct_keys=validated.correct_keys,
                    multiple=validated.multiple,
                    explanation=validated.explanation,
                )
            )
        except ValueError as exc:
            code = str(exc) if str(exc) in {"question", "option", "correct", "explanation"} else "question"
            result.errors.append(ParseIssue(code, line=line))
    return result


async def fetch_export_attempts(
    session: AsyncSession, limit: int = MAX_EXPORT_ROWS
) -> tuple[list[Attempt], int]:
    finished = ("completed", "timed_out")
    total = int(
        (
            await session.execute(
                select(func.count(Attempt.id)).where(Attempt.status.in_(finished))
            )
        ).scalar_one()
    )
    stmt = (
        select(Attempt)
        .where(Attempt.status.in_(finished))
        .options(selectinload(Attempt.user))
        .order_by(Attempt.finished_at.desc(), Attempt.id.desc())
        .limit(limit)
    )
    attempts = list((await session.execute(stmt)).scalars().all())
    attempts.reverse()
    return attempts, total


EXPORT_HEADERS = [
    "attempt_id",
    "user_id",
    "user_public_id",
    "telegram_id",
    "first_name",
    "last_name",
    "username",
    "test_title",
    "subject",
    "category",
    "status",
    "score",
    "max_score",
    "percentage",
    "total_questions",
    "correct_count",
    "wrong_count",
    "unanswered_count",
    "duration_seconds",
    "started_at",
    "finished_at",
]


def _export_row(attempt: Attempt, tz: ZoneInfo) -> list[object]:
    user = attempt.user
    return [
        attempt.id,
        attempt.user_id,
        f"#{attempt.user_id:06d}",
        user.telegram_id if user is not None else "",
        user.first_name if user is not None else "",
        user.last_name if user is not None else "",
        (f"@{user.username}" if user is not None and user.username else ""),
        attempt.test_title,
        attempt.subject_name or "",
        attempt.category_name or "",
        attempt.status,
        attempt.score,
        attempt.max_score,
        attempt.percentage,
        attempt.total_questions,
        attempt.correct_count,
        attempt.wrong_count,
        attempt.unanswered_count,
        attempt.duration_seconds or 0,
        format_datetime(attempt.started_at, tz),
        format_datetime(attempt.finished_at, tz),
    ]


SPREADSHEET_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _csv_safe_cell(value: object) -> object:
    if isinstance(value, str) and value.startswith(SPREADSHEET_FORMULA_PREFIXES):
        return "'" + value
    return value


def _append_xlsx_row(sheet, values: list[object]) -> None:
    row = sheet.max_row + 1
    for column, value in enumerate(values, start=1):
        cell = sheet.cell(row=row, column=column)
        cell.value = value
        if isinstance(value, str) and value.startswith("="):
            cell.data_type = "s"


def build_results_xlsx(attempts: list[Attempt], tz: ZoneInfo) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Results"
    sheet.append(EXPORT_HEADERS)
    header_fill = PatternFill("solid", fgColor="2563EB")
    header_font = Font(bold=True, color="FFFFFF")
    for cell in sheet[1]:
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
    for attempt in attempts:
        _append_xlsx_row(sheet, _export_row(attempt, tz))
    sheet.freeze_panes = "A2"
    sheet.auto_filter.ref = f"A1:{get_column_letter(len(EXPORT_HEADERS))}{max(1, sheet.max_row)}"
    widths = {
        "attempt_id": 11,
        "user_public_id": 13,
        "telegram_id": 14,
        "first_name": 16,
        "last_name": 16,
        "username": 18,
        "test_title": 32,
        "subject": 18,
        "category": 18,
        "status": 12,
        "started_at": 18,
        "finished_at": 18,
    }
    for index, header in enumerate(EXPORT_HEADERS, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = widths.get(header, 14)
    buffer = io.BytesIO()
    workbook.save(buffer)
    workbook.close()
    return buffer.getvalue()


def build_results_csv(attempts: list[Attempt], tz: ZoneInfo) -> bytes:
    output = io.StringIO(newline="")
    writer = csv.writer(output)
    writer.writerow(EXPORT_HEADERS)
    for attempt in attempts:
        writer.writerow([_csv_safe_cell(value) for value in _export_row(attempt, tz)])
    return output.getvalue().encode("utf-8-sig")


__all__ = [
    "MAX_IMPORT_FILE_BYTES",
    "MAX_IMPORT_ROWS",
    "ParseIssue",
    "ParseResult",
    "ParsedQuestion",
    "validate_question_payload",
    "build_results_csv",
    "build_results_xlsx",
    "fetch_export_attempts",
    "parse_questions_file",
]
