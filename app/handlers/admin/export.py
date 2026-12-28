from __future__ import annotations

import logging

from aiogram import F, Router
from aiogram.types import BufferedInputFile, CallbackQuery

from app.config.settings import Settings
from app.keyboards.admin import admin_export_kb
from app.services import import_export
from app.utils.i18n import t
from app.utils.time import format_datetime, utcnow
from app.utils.ui import edit_or_send, safe_answer, split_callback

logger = logging.getLogger(__name__)
router = Router(name="admin_export")


@router.callback_query(F.data == "ad:export")
async def admin_export_menu(callback: CallbackQuery, lang: str) -> None:
    await safe_answer(callback)
    await edit_or_send(callback, t("ad.export_title", lang), admin_export_kb(lang))


@router.callback_query(F.data.startswith("ad:exp:"))
async def admin_export_file(
    callback: CallbackQuery,
    lang: str,
    session,
    settings: Settings,
) -> None:
    parts = split_callback(callback.data or "")
    kind = parts[2] if len(parts) > 2 else ""
    if kind not in {"xlsx", "csv"}:
        await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
        return
    attempts, total = await import_export.fetch_export_attempts(
        session, limit=import_export.MAX_EXPORT_ROWS
    )
    if not attempts:
        await safe_answer(callback, t("ad.export_empty", lang), show_alert=True)
        return
    try:
        if kind == "xlsx":
            data = import_export.build_results_xlsx(attempts, settings.tz)
        else:
            data = import_export.build_results_csv(attempts, settings.tz)
        file_name = f"test_results_{utcnow().strftime('%Y%m%d_%H%M%S')}.{kind}"
        caption = t(
            "ad.export_caption",
            lang,
            count=len(attempts),
            date=format_datetime(utcnow(), settings.tz),
        )
        if total > len(attempts):
            caption += "\n" + t("ad.export_too_many", lang, total=total)
        await callback.bot.send_document(
            chat_id=callback.from_user.id,
            document=BufferedInputFile(data, filename=file_name),
            caption=caption,
        )
    except Exception:  # noqa: BLE001 - report export failure to admin
        logger.exception("Export failed")
        await safe_answer(callback, t("ad.export_failed", lang), show_alert=True)
        return
    await safe_answer(callback, t("ad.export_done", lang))
