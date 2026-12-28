from __future__ import annotations

from dataclasses import dataclass

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.database.models import AnswerOption, Question, Test
from app.utils.text import clean_multiline, clean_single_line, one_line

OPTION_KEYS = ("A", "B", "C", "D")
MAX_QUESTION_LEN = 800
MAX_OPTION_LEN = 200
MAX_EXPLANATION_LEN = 500


class QuestionValidationError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass
class QuestionPayload:
    text: str
    options: list[str]
    correct_keys: list[str]
    multiple: bool
    explanation: str | None


def key_to_index(key: str) -> int:
    if key not in OPTION_KEYS:
        raise QuestionValidationError("correct")
    return OPTION_KEYS.index(key)


def index_to_key(index: int) -> str:
    return OPTION_KEYS[index]


def validate_question_payload(
    *,
    text: str,
    options: list[str],
    correct_keys: list[str],
    multiple: bool,
    explanation: str | None,
) -> QuestionPayload:
    cleaned_text = clean_multiline(text, 3, MAX_QUESTION_LEN)
    if cleaned_text is None:
        raise QuestionValidationError("text")

    if len(options) != 4:
        raise QuestionValidationError("options")

    cleaned_options: list[str] = []
    seen: set[str] = set()
    for option in options:
        cleaned = clean_single_line(option, 1, MAX_OPTION_LEN)
        if cleaned is None:
            raise QuestionValidationError("options")
        folded = cleaned.casefold()
        if folded in seen:
            raise QuestionValidationError("options")
        seen.add(folded)
        cleaned_options.append(cleaned)

    normalized_keys: list[str] = []
    for key in correct_keys:
        if key not in OPTION_KEYS:
            raise QuestionValidationError("correct")
        if key not in normalized_keys:
            normalized_keys.append(key)
    normalized_keys.sort(key=lambda k: OPTION_KEYS.index(k))
    if not normalized_keys:
        raise QuestionValidationError("correct")
    if not multiple and len(normalized_keys) != 1:
        raise QuestionValidationError("correct")

    cleaned_explanation: str | None = None
    if explanation is not None and explanation.strip():
        cleaned_explanation = clean_multiline(explanation, 1, MAX_EXPLANATION_LEN)
        if cleaned_explanation is None:
            raise QuestionValidationError("explanation")

    return QuestionPayload(
        text=cleaned_text,
        options=cleaned_options,
        correct_keys=normalized_keys,
        multiple=bool(multiple),
        explanation=cleaned_explanation,
    )


def _build_question(test_id: int, position: int, payload: QuestionPayload) -> Question:
    question = Question(
        test_id=test_id,
        text=payload.text,
        explanation=payload.explanation,
        multiple=payload.multiple,
        position=position,
    )
    question.options = [
        AnswerOption(
            text=option_text,
            is_correct=OPTION_KEYS[index] in payload.correct_keys,
            position=index,
        )
        for index, option_text in enumerate(payload.options)
    ]
    return question


async def load_question(session: AsyncSession, question_id: int) -> Question | None:
    stmt = (
        select(Question)
        .where(Question.id == question_id)
        .options(selectinload(Question.options))
    )
    return (await session.execute(stmt)).scalar_one_or_none()


async def list_questions(session: AsyncSession, test_id: int) -> list[Question]:
    stmt = (
        select(Question)
        .where(Question.test_id == test_id)
        .options(selectinload(Question.options))
        .order_by(Question.position.asc(), Question.id.asc())
    )
    return list((await session.execute(stmt)).scalars().all())


async def count_questions(session: AsyncSession, test_id: int) -> int:
    return int(
        (
            await session.execute(select(func.count(Question.id)).where(Question.test_id == test_id))
        ).scalar_one()
    )


async def add_question(
    session: AsyncSession,
    *,
    test_id: int,
    text: str,
    options: list[str],
    correct_keys: list[str],
    multiple: bool,
    explanation: str | None = None,
) -> Question:
    test = await session.get(Test, test_id)
    if test is None:
        raise LookupError("test_not_found")
    payload = validate_question_payload(
        text=text, options=options, correct_keys=correct_keys, multiple=multiple, explanation=explanation
    )
    max_position = (
        await session.execute(
            select(func.coalesce(func.max(Question.position), -1)).where(Question.test_id == test_id)
        )
    ).scalar_one()
    question = _build_question(test_id, int(max_position) + 1, payload)
    session.add(question)
    await session.commit()
    return question


async def bulk_add_questions(session: AsyncSession, test_id: int, payloads: list[QuestionPayload]) -> int:
    test = await session.get(Test, test_id)
    if test is None:
        raise LookupError("test_not_found")
    max_position = (
        await session.execute(
            select(func.coalesce(func.max(Question.position), -1)).where(Question.test_id == test_id)
        )
    ).scalar_one()
    start = int(max_position) + 1
    for offset, payload in enumerate(payloads):
        validated = validate_question_payload(
            text=payload.text,
            options=payload.options,
            correct_keys=payload.correct_keys,
            multiple=payload.multiple,
            explanation=payload.explanation,
        )
        session.add(_build_question(test_id, start + offset, validated))
    await session.commit()
    return len(payloads)


async def update_question_text(session: AsyncSession, question: Question, text: str) -> Question:
    payload = validate_question_payload(
        text=text,
        options=[option.text for option in question.options],
        correct_keys=[OPTION_KEYS[option.position] for option in question.options if option.is_correct],
        multiple=question.multiple,
        explanation=question.explanation,
    )
    question.text = payload.text
    await session.commit()
    return question


async def update_question_option(
    session: AsyncSession, question: Question, key: str, text: str
) -> Question:
    index = key_to_index(key)
    cleaned = clean_single_line(text, 1, MAX_OPTION_LEN)
    if cleaned is None:
        raise QuestionValidationError("option_text")
    other = question.options[index]
    if any(
        option.position != index and one_line(option.text).casefold() == cleaned.casefold()
        for option in question.options
    ):
        raise QuestionValidationError("option_duplicate")
    other.text = cleaned
    await session.commit()
    return question


async def update_question_explanation(
    session: AsyncSession, question: Question, explanation: str | None
) -> Question:
    if explanation is None or not explanation.strip():
        question.explanation = None
    else:
        cleaned = clean_multiline(explanation, 1, MAX_EXPLANATION_LEN)
        if cleaned is None:
            raise QuestionValidationError("explanation")
        question.explanation = cleaned
    await session.commit()
    return question


async def set_question_correct(
    session: AsyncSession,
    question: Question,
    correct_keys: list[str],
    multiple: bool | None = None,
) -> Question:
    requested_multiple = bool(question.multiple if multiple is None else multiple)
    payload = validate_question_payload(
        text=question.text,
        options=[option.text for option in question.options],
        correct_keys=correct_keys,
        multiple=requested_multiple,
        explanation=question.explanation,
    )
    question.multiple = payload.multiple
    for option in question.options:
        option.is_correct = OPTION_KEYS[option.position] in payload.correct_keys
    await session.commit()
    return question


async def delete_question(session: AsyncSession, question: Question) -> None:
    test_id = question.test_id
    position = question.position
    await session.delete(question)
    await session.flush()
    await session.execute(
        update(Question)
        .where(Question.test_id == test_id, Question.position > position)
        .values(position=Question.position - 1)
    )
    await session.commit()
