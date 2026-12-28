from __future__ import annotations

import logging
import secrets

from aiogram import F, Router
from aiogram.exceptions import TelegramAPIError
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.cache import BaseCache
from app.keyboards.admin import (
    admin_back_panel_kb,
    admin_import_confirm_kb,
    admin_import_tests_kb,
)
from app.keyboards.common import cancel_kb, clamp_page
from app.services import catalog
from app.services import import_export
from app.services import questions as questions_service
from app.services.questions import QuestionPayload, QuestionValidationError
from app.states import AdminImportStates
from app.utils.i18n import t
from app.utils.render import render_issues
from app.utils.text import esc
from app.utils.ui import edit_or_send, parse_int, safe_answer, split_callback

logger = logging.getLogger(__name__)
router = Router(name="admin_import")
PER_PAGE = 8
IMPORT_TTL_SECONDS = 600


async def import_tests_view(session, lang: str, page: int) -> tuple[str, object]:
    page = max(0, page)
    cards, total = await catalog.list_tests_for_import(session, page, PER_PAGE)
    clamped, pages = clamp_page(page, total, PER_PAGE)
    if clamped != page:
        page = clamped
        cards, total = await catalog.list_tests_for_import(session, page, PER_PAGE)
    text = t("ad.import_title", lang)
    if total == 0:
        text += "\n\n" + t("ad.import_empty", lang)
    else:
        text += "\n\n" + t("common.page", lang, page=page + 1, pages=pages)
    return text, admin_import_tests_kb(cards, page, total, PER_PAGE, lang)


@router.callback_query(F.data.startswith("ad:import:"))
async def admin_import_menu(callback: CallbackQuery, lang: str, session) -> None:
    parts = split_callback(callback.data or "")
    page = parse_int(parts[2], 0) if len(parts) > 2 else 0
    text, kb = await import_tests_view(session, lang, page or 0)
    await safe_answer(callback)
    await edit_or_send(callback, text, kb)


@router.callback_query(F.data.startswith("ad:imp:"))
async def admin_import_choose_test(
    callback: CallbackQuery, state: FSMContext, lang: str, session
) -> None:
    parts = split_callback(callback.data or "")
    test_id = parse_int(parts[2]) if len(parts) > 2 else None
    test = await catalog.get_test(session, test_id) if test_id else None
    if test is None:
        await safe_answer(callback, t("ad.test_not_found", lang), show_alert=True)
        return
    await state.clear()
    await state.set_state(AdminImportStates.file)
    await state.update_data(test_id=test.id)
    await safe_answer(callback)
    await edit_or_send(
        callback,
        t("ad.import_instructions", lang, title=esc(test.title)),
        cancel_kb(lang),
    )


@router.callback_query(F.data.startswith("ad:impy:"))
async def admin_import_confirm(
    callback: CallbackQuery,
    state: FSMContext,
    lang: str,
    session,
    cache: BaseCache,
) -> None:
    parts = split_callback(callback.data or "")
    token = parts[2] if len(parts) > 2 else ""
    key = f"import:{token}"
    payload = await cache.get_json(key) if token else None
    if not isinstance(payload, dict):
        await safe_answer(callback, t("ad.import_expired", lang), show_alert=True)
        return
    test_id = parse_int(str(payload.get("test_id")))
    rows = payload.get("rows")
    if test_id is None or not isinstance(rows, list) or not rows:
        await cache.delete(key)
        await safe_answer(callback, t("ad.import_expired", lang), show_alert=True)
        return
    test = await catalog.get_test(session, test_id)
    if test is None:
        await cache.delete(key)
        await safe_answer(callback, t("ad.import_failed", lang), show_alert=True)
        return
    payloads: list[QuestionPayload] = []
    try:
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError("bad row")
            payloads.append(
                QuestionPayload(
                    text=str(row["text"]),
                    options=[str(item) for item in row["options"]],
                    correct_keys=[str(item) for item in row["correct_keys"]],
                    multiple=bool(row["multiple"]),
                    explanation=row.get("explanation"),
                )
            )
    except (KeyError, TypeError, ValueError):
        await cache.delete(key)
        await safe_answer(callback, t("ad.import_failed", lang), show_alert=True)
        return
    lock_key = f"lock:import:{token}"
    lock_token = await cache.acquire_lock(lock_key, ttl=60)
    if lock_token is None:
        await safe_answer(callback, t("ad.import_in_progress", lang), show_alert=True)
        return
    try:
        await cache.delete(key)
        try:
            count = await questions_service.bulk_add_questions(session, test_id, payloads)
        except (LookupError, QuestionValidationError, ValueError):
            await safe_answer(callback, t("ad.import_failed", lang), show_alert=True)
            return
        if await state.get_state() == AdminImportStates.file.state:
            await state.clear()
        await safe_answer(callback)
        await edit_or_send(
            callback,
            t("ad.import_done", lang, count=count, title=esc(test.title)),
            admin_back_panel_kb(lang),
        )
    finally:
        await cache.release_lock(lock_key, lock_token)


@router.message(AdminImportStates.file, F.document)
async def admin_import_file(
    message: Message,
    state: FSMContext,
    lang: str,
    session,
    cache: BaseCache,
) -> None:
    data = await state.get_data()
    test_id = parse_int(str(data.get("test_id")))
    if test_id is None:
        await state.clear()
        await message.answer(t("ad.import_test_missing", lang))
        return
    test = await catalog.get_test(session, test_id)
    if test is None:
        await state.clear()
        await message.answer(
            t("ad.import_test_missing", lang), reply_markup=admin_back_panel_kb(lang)
        )
        return

    document = message.document
    filename = document.file_name or ""
    if document.file_size is not None and document.file_size > import_export.MAX_IMPORT_FILE_BYTES:
        await message.answer(
            t("ad.import_too_big", lang) + "\n\n" + t("ad.import_send_file", lang),
            reply_markup=cancel_kb(lang),
        )
        return
    try:
        downloaded = await message.bot.download(document)
        raw = downloaded.read()
        if isinstance(raw, str):
            raw = raw.encode("utf-8")
    except TelegramAPIError:
        await message.answer(
            t("ad.import_parse_error", lang, error="download")
            + "\n\n"
            + t("ad.import_send_file", lang),
            reply_markup=cancel_kb(lang),
        )
        return
    except Exception as exc:  # noqa: BLE001 - report read failures to admin
        logger.exception("Failed to download import file")
        await message.answer(
            t("ad.import_parse_error", lang, error=exc.__class__.__name__)
            + "\n\n"
            + t("ad.import_send_file", lang),
            reply_markup=cancel_kb(lang),
        )
        return

    result = import_export.parse_questions_file(raw, filename)
    if not result.rows:
        errors_text = (
            render_issues(result.errors, lang, limit=10)
            if result.errors
            else t("ad.no_value", lang)
        )
        await message.answer(
            t("ad.import_no_valid", lang, errors=errors_text),
            reply_markup=cancel_kb(lang),
        )
        return

    rows = [
        {
            "text": parsed.text,
            "options": list(parsed.options),
            "correct_keys": list(parsed.correct_keys),
            "multiple": bool(parsed.multiple),
            "explanation": parsed.explanation,
        }
        for parsed in result.rows
    ]
    token = secrets.token_urlsafe(12)
    key = f"import:{token}"
    try:
        await cache.set_json(
            key, {"test_id": test.id, "rows": rows}, ttl=IMPORT_TTL_SECONDS
        )
    except Exception:  # noqa: BLE001 - cache outage must not crash handler
        logger.exception("Failed to cache import payload")
        await message.answer(
            t("ad.import_failed", lang), reply_markup=admin_back_panel_kb(lang)
        )
        return

    errors_block = ""
    if result.errors:
        shown = min(10, len(result.errors))
        errors_block = (
            t("ad.import_errors_title", lang, shown=shown)
            + "\n"
            + render_issues(result.errors, lang, limit=10)
        )
    text = t(
        "ad.import_preview",
        lang,
        title=esc(test.title),
        valid=len(rows),
        invalid=len(result.errors),
        errors=errors_block,
    )
    await message.answer(text, reply_markup=admin_import_confirm_kb(token, lang))


@router.message(AdminImportStates.file)
async def admin_import_file_hint(message: Message, lang: str) -> None:
    await message.answer(t("ad.import_send_file", lang), reply_markup=cancel_kb(lang))
