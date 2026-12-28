from __future__ import annotations

from aiogram import F, Router
from aiogram.fsm.context import FSMContext
from aiogram.types import CallbackQuery, Message

from app.config.settings import Settings
from app.keyboards.admin import (
    admin_back_panel_kb,
    admin_confirm_kb,
    admin_q_correct_select_kb,
    admin_q_expl_kb,
    admin_q_type_kb,
    admin_question_detail_kb,
    admin_questions_kb,
)
from app.keyboards.common import cancel_kb, clamp_page
from app.services import catalog
from app.services import questions as questions_service
from app.services.questions import (
    MAX_EXPLANATION_LEN,
    MAX_OPTION_LEN,
    MAX_QUESTION_LEN,
    OPTION_KEYS,
    QuestionValidationError,
)
from app.states import AdminQuestionEditStates, AdminQuestionStates
from app.utils.i18n import t
from app.utils.render import question_options_text, question_preview, render_admin_question
from app.utils.text import clean_multiline, clean_single_line, esc, truncate
from app.utils.ui import edit_or_send, parse_int, safe_answer, split_callback

router = Router(name="admin_questions")
PER_PAGE = 5


def _q_error_key(code: str) -> str:
    if code in {"text", "question"}:
        return "ad.q_text_invalid"
    if code in {"options", "option", "option_text", "option_duplicate"}:
        return "ad.q_option_invalid"
    if code == "correct":
        return "ad.q_correct_empty"
    if code == "explanation":
        return "ad.q_expl_invalid"
    return "common.action_unavailable"


def _option_dicts(texts: list[str]) -> list[dict]:
    return [{"key": key, "text": text} for key, text in zip(OPTION_KEYS, texts)]


def _create_options_texts(data: dict) -> list[str]:
    texts: list[str] = []
    for key in OPTION_KEYS:
        value = data.get(f"opt_{key.lower()}")
        if value is None:
            break
        texts.append(str(value))
    return texts


async def ensure_state(state: FSMContext, expected) -> bool:
    return await state.get_state() == expected.state


async def questions_list_view(session, test_id: int, page: int, lang: str):
    test = await catalog.get_test(session, test_id)
    if test is None:
        return None
    all_questions = await questions_service.list_questions(session, test_id)
    total = len(all_questions)
    page, pages = clamp_page(max(0, page), total, PER_PAGE)
    text = t("ad.questions_title", lang, test=esc(test.title), total=total)
    if total == 0:
        text += "\n\n" + t("ad.questions_empty", lang)
    else:
        text += "\n\n" + t("common.page", lang, page=page + 1, pages=pages)
    chunk = all_questions[page * PER_PAGE : (page + 1) * PER_PAGE]
    kb = admin_questions_kb(chunk, test_id, page, total, PER_PAGE, lang)
    return text, kb


async def question_detail_view(session, question_id: int, page: int, lang: str):
    question = await questions_service.load_question(session, question_id)
    if question is None:
        return None
    text = render_admin_question(question, lang)
    kb = admin_question_detail_kb(question, page, lang)
    return text, kb


def _create_correct_prompt(data: dict, lang: str) -> tuple[str, object]:
    texts = _create_options_texts(data)
    selected = list(data.get("selected") or [])
    multiple = bool(data.get("multiple"))
    prompt = t(
        "ad.q_correct_prompt",
        lang,
        text=esc(str(data.get("q_text", ""))),
        options=question_options_text(texts, lang=lang),
    )
    kb = admin_q_correct_select_kb(
        _option_dicts(texts),
        selected,
        lang,
        opt_prefix="qc:opt",
        confirm_data="qc:confirm",
        toggle_data="qc:toggle",
        toggle_label=t(
            "ad.q_edit_type_toggle",
            lang,
            qtype=t("ad.qtype_multiple" if multiple else "ad.qtype_single", lang),
        ),
    )
    return prompt, kb


def _edit_correct_prompt(question, data: dict, lang: str) -> tuple[str, object]:
    texts = [option.text for option in question.options]
    selected = list(data.get("selected") or [])
    multiple = bool(data.get("multiple"))
    prompt = t("ad.q_correct_edit_prompt", lang) + "\n\n" + question_preview(
        question.text, texts, lang, selected
    )
    kb = admin_q_correct_select_kb(
        _option_dicts(texts),
        selected,
        lang,
        opt_prefix="qe:copt",
        confirm_data="qe:csave",
        toggle_data="qe:ctoggle",
        toggle_label=t(
            "ad.q_edit_type_toggle",
            lang,
            qtype=t("ad.qtype_multiple" if multiple else "ad.qtype_single", lang),
        ),
    )
    return prompt, kb


async def _create_question_from_data(session, data: dict, explanation: str | None):
    test_id = parse_int(str(data.get("test_id")))
    if test_id is None:
        raise LookupError("test_not_found")
    q_text = data.get("q_text")
    if not q_text:
        raise QuestionValidationError("text")
    options = _create_options_texts(data)
    selected = [str(key) for key in (data.get("selected") or [])]
    return await questions_service.add_question(
        session,
        test_id=test_id,
        text=str(q_text),
        options=options,
        correct_keys=selected,
        multiple=bool(data.get("multiple")),
        explanation=explanation,
    )


async def _send_questions_list_message(message: Message, session, test_id: int, lang: str, prefix: str) -> None:
    view = await questions_list_view(session, test_id, 0, lang)
    if view is None:
        await message.answer(prefix, reply_markup=admin_back_panel_kb(lang))
        return
    text, kb = view
    await message.answer(prefix + "\n\n" + text, reply_markup=kb)


@router.callback_query(F.data.startswith("ad:qs:"))
async def admin_questions_entry(callback: CallbackQuery, lang: str, session) -> None:
    parts = split_callback(callback.data or "")
    page = parse_int(parts[2], 0) if len(parts) > 2 else 0
    from app.handlers.admin.tests import tests_list_view

    text, kb = await tests_list_view(session, lang, page or 0)
    await safe_answer(callback)
    await edit_or_send(callback, text, kb)


@router.callback_query(F.data.startswith("ad:testqs:"))
async def admin_questions_list(callback: CallbackQuery, lang: str, session) -> None:
    parts = split_callback(callback.data or "")
    test_id = parse_int(parts[2]) if len(parts) > 2 else None
    page = parse_int(parts[3], 0) if len(parts) > 3 else 0
    if test_id is None:
        await safe_answer(callback, t("ad.test_not_found", lang), show_alert=True)
        return
    view = await questions_list_view(session, test_id, page or 0, lang)
    if view is None:
        await safe_answer(callback, t("ad.test_not_found", lang), show_alert=True)
        return
    text, kb = view
    await safe_answer(callback)
    await edit_or_send(callback, text, kb)


@router.callback_query(F.data.startswith("ad:qadd:"))
async def admin_question_add(
    callback: CallbackQuery, state: FSMContext, lang: str, session
) -> None:
    test_id = parse_int(split_callback(callback.data or "")[2]) if len(split_callback(callback.data or "")) > 2 else None
    test = await catalog.get_test(session, test_id) if test_id else None
    if test is None:
        await safe_answer(callback, t("ad.test_not_found", lang), show_alert=True)
        return
    await state.clear()
    await state.set_state(AdminQuestionStates.text)
    await state.update_data(test_id=test.id)
    await safe_answer(callback)
    await edit_or_send(callback, t("ad.ask_q_text", lang), cancel_kb(lang))


@router.callback_query(F.data.startswith("ad:q:"))
async def admin_question_detail(callback: CallbackQuery, lang: str, session) -> None:
    parts = split_callback(callback.data or "")
    qid = parse_int(parts[2]) if len(parts) > 2 else None
    page = parse_int(parts[3], 0) if len(parts) > 3 else 0
    if qid is None:
        await safe_answer(callback, t("ad.question_not_found", lang), show_alert=True)
        return
    view = await question_detail_view(session, qid, page or 0, lang)
    if view is None:
        await safe_answer(callback, t("ad.question_not_found", lang), show_alert=True)
        return
    text, kb = view
    await safe_answer(callback)
    await edit_or_send(callback, text, kb)


@router.callback_query(F.data.startswith("qc:"))
async def admin_question_create_callback(
    callback: CallbackQuery, state: FSMContext, lang: str, session
) -> None:
    parts = split_callback(callback.data or "")
    action = parts[1] if len(parts) > 1 else ""
    data = await state.get_data()

    if action == "type":
        if not await ensure_state(state, AdminQuestionStates.correct):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        if not data.get("q_text") or len(_create_options_texts(data)) != 4:
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        kind = parts[2] if len(parts) > 2 else ""
        if kind not in {"single", "multi"}:
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        await state.update_data(multiple=(kind == "multi"), selected=[])
        data = await state.get_data()
        prompt, kb = _create_correct_prompt(data, lang)
        await safe_answer(callback)
        await edit_or_send(callback, prompt, kb)
        return

    if action in {"opt", "toggle", "confirm"}:
        if not await ensure_state(state, AdminQuestionStates.correct):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        if len(_create_options_texts(data)) != 4:
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        multiple = data.get("multiple")
        if multiple is None:
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        if action == "opt":
            key = parts[2] if len(parts) > 2 else ""
            if key not in OPTION_KEYS:
                await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
                return
            selected = [str(item) for item in (data.get("selected") or [])]
            if multiple:
                if key in selected:
                    selected.remove(key)
                else:
                    selected.append(key)
            else:
                selected = [key]
            selected = sorted(set(selected), key=lambda item: OPTION_KEYS.index(item))
            await state.update_data(selected=selected)
            data = await state.get_data()
            prompt, kb = _create_correct_prompt(data, lang)
            await safe_answer(callback)
            await edit_or_send(callback, prompt, kb)
            return
        if action == "toggle":
            new_multiple = not bool(multiple)
            selected = [str(item) for item in (data.get("selected") or [])]
            if not new_multiple:
                selected = selected[:1]
            await state.update_data(multiple=new_multiple, selected=selected)
            data = await state.get_data()
            prompt, kb = _create_correct_prompt(data, lang)
            await safe_answer(callback)
            await edit_or_send(callback, prompt, kb)
            return
        selected = [str(item) for item in (data.get("selected") or [])]
        if not selected:
            await safe_answer(callback, t("ad.q_correct_empty", lang), show_alert=True)
            return
        await state.update_data(selected=selected)
        await state.set_state(AdminQuestionStates.explanation)
        await safe_answer(callback)
        await edit_or_send(callback, t("ad.q_expl_prompt", lang), admin_q_expl_kb(lang))
        return

    if action == "skipexpl":
        if not await ensure_state(state, AdminQuestionStates.explanation):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        test_id = parse_int(str(data.get("test_id")))
        try:
            await _create_question_from_data(session, data, None)
        except LookupError:
            await state.clear()
            await safe_answer(callback, t("ad.test_not_found", lang), show_alert=True)
            return
        except QuestionValidationError as exc:
            await safe_answer(callback, t(_q_error_key(exc.code), lang), show_alert=True)
            return
        await state.clear()
        await safe_answer(callback)
        view = await questions_list_view(session, test_id, 0, lang) if test_id else None
        success = t("ad.question_created", lang)
        if view is None:
            await edit_or_send(callback, success, admin_back_panel_kb(lang))
            return
        text, kb = view
        await edit_or_send(callback, success + "\n\n" + text, kb)
        return

    await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)


@router.callback_query(F.data.startswith("qe:"))
async def admin_question_edit_callback(
    callback: CallbackQuery, state: FSMContext, lang: str, session
) -> None:
    parts = split_callback(callback.data or "")
    action = parts[1] if len(parts) > 1 else ""
    data = await state.get_data()

    if action == "copt":
        if not await ensure_state(state, AdminQuestionEditStates.correct):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        key = parts[2] if len(parts) > 2 else ""
        if key not in OPTION_KEYS:
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        qid = parse_int(str(data.get("qid")))
        question = await questions_service.load_question(session, qid) if qid else None
        if question is None:
            await state.clear()
            await safe_answer(callback, t("ad.question_not_found", lang), show_alert=True)
            return
        selected = [str(item) for item in (data.get("selected") or [])]
        multiple = bool(data.get("multiple"))
        if multiple:
            if key in selected:
                selected.remove(key)
            else:
                selected.append(key)
        else:
            selected = [key]
        selected = sorted(set(selected), key=lambda item: OPTION_KEYS.index(item))
        await state.update_data(selected=selected)
        data = await state.get_data()
        prompt, kb = _edit_correct_prompt(question, data, lang)
        await safe_answer(callback)
        await edit_or_send(callback, prompt, kb)
        return

    if action == "ctoggle":
        if not await ensure_state(state, AdminQuestionEditStates.correct):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        qid = parse_int(str(data.get("qid")))
        question = await questions_service.load_question(session, qid) if qid else None
        if question is None:
            await state.clear()
            await safe_answer(callback, t("ad.question_not_found", lang), show_alert=True)
            return
        new_multiple = not bool(data.get("multiple"))
        selected = [str(item) for item in (data.get("selected") or [])]
        if not new_multiple:
            selected = selected[:1]
        await state.update_data(multiple=new_multiple, selected=selected)
        data = await state.get_data()
        prompt, kb = _edit_correct_prompt(question, data, lang)
        await safe_answer(callback)
        await edit_or_send(callback, prompt, kb)
        return

    if action == "csave":
        if not await ensure_state(state, AdminQuestionEditStates.correct):
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        page = parse_int(str(data.get("page")), 0) or 0
        qid = parse_int(str(data.get("qid")))
        selected = [str(item) for item in (data.get("selected") or [])]
        if not selected:
            await safe_answer(callback, t("ad.q_correct_empty", lang), show_alert=True)
            return
        question = await questions_service.load_question(session, qid) if qid else None
        if question is None:
            await state.clear()
            await safe_answer(callback, t("ad.question_not_found", lang), show_alert=True)
            return
        try:
            await questions_service.set_question_correct(
                session, question, selected, multiple=bool(data.get("multiple"))
            )
        except QuestionValidationError as exc:
            await safe_answer(callback, t(_q_error_key(exc.code), lang), show_alert=True)
            return
        except ValueError:
            await safe_answer(callback, t("ad.q_correct_empty", lang), show_alert=True)
            return
        await state.clear()
        await safe_answer(callback, t("ad.question_updated", lang))
        view = await question_detail_view(session, qid, page, lang)
        if view is None:
            return
        text, kb = view
        await edit_or_send(callback, text, kb)
        return

    qid = parse_int(parts[2]) if len(parts) > 2 else None
    question = await questions_service.load_question(session, qid) if qid else None
    if question is None:
        await safe_answer(callback, t("ad.question_not_found", lang), show_alert=True)
        return
    page = parse_int(parts[-1], 0) or 0

    if action == "text":
        await state.set_state(AdminQuestionEditStates.text)
        await state.update_data(qid=question.id, page=page)
        await safe_answer(callback)
        await edit_or_send(callback, t("ad.q_new_text_prompt", lang), cancel_kb(lang))
        return

    if action == "opt":
        key = parts[3] if len(parts) > 3 else ""
        if key not in OPTION_KEYS:
            await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)
            return
        await state.set_state(AdminQuestionEditStates.option)
        await state.update_data(qid=question.id, key=key, page=page)
        texts = [option.text for option in question.options]
        prompt = t("ad.q_new_option_prompt", lang, key=key) + "\n\n" + question_preview(
            question.text, texts, lang
        )
        await safe_answer(callback)
        await edit_or_send(callback, prompt, cancel_kb(lang))
        return

    if action == "correct":
        current = [
            OPTION_KEYS[option.position] for option in question.options if option.is_correct
        ]
        await state.set_state(AdminQuestionEditStates.correct)
        await state.update_data(
            qid=question.id,
            page=page,
            multiple=bool(question.multiple),
            selected=current,
        )
        data = await state.get_data()
        prompt, kb = _edit_correct_prompt(question, data, lang)
        await safe_answer(callback)
        await edit_or_send(callback, prompt, kb)
        return

    if action == "expl":
        await state.set_state(AdminQuestionEditStates.explanation)
        await state.update_data(qid=question.id, page=page)
        await safe_answer(callback)
        await edit_or_send(callback, t("ad.q_new_expl_prompt", lang), cancel_kb(lang))
        return

    if action == "del":
        body = f"<i>{esc(truncate(question.text, 200))}</i>"
        await safe_answer(callback)
        await edit_or_send(
            callback,
            t("ad.confirm_delete_question", lang) + "\n\n" + body,
            admin_confirm_kb(f"qe:dely:{question.id}:{page}", f"ad:q:{question.id}:{page}", lang),
        )
        return

    if action == "dely":
        test_id = question.test_id
        await questions_service.delete_question(session, question)
        await safe_answer(callback, t("ad.question_deleted", lang))
        view = await questions_list_view(session, test_id, page, lang)
        if view is None:
            await edit_or_send(callback, t("ad.test_not_found", lang), admin_back_panel_kb(lang))
            return
        text, kb = view
        await edit_or_send(callback, text, kb)
        return

    await safe_answer(callback, t("common.unknown_callback", lang), show_alert=True)


@router.message(AdminQuestionStates.text, F.text)
async def admin_q_text(message: Message, state: FSMContext, lang: str) -> None:
    data = await state.get_data()
    if parse_int(str(data.get("test_id"))) is None:
        await state.clear()
        await message.answer(t("ad.test_not_found", lang))
        return
    q_text = clean_multiline(message.text or "", 3, MAX_QUESTION_LEN)
    if q_text is None:
        await message.answer(t("ad.q_text_invalid", lang))
        return
    await state.update_data(q_text=q_text)
    await state.set_state(AdminQuestionStates.opt_a)
    await message.answer(
        t("ad.ask_q_option", lang, text=esc(q_text), key="A"), reply_markup=cancel_kb(lang)
    )


@router.message(AdminQuestionStates.opt_a, F.text)
@router.message(AdminQuestionStates.opt_b, F.text)
@router.message(AdminQuestionStates.opt_c, F.text)
@router.message(AdminQuestionStates.opt_d, F.text)
async def admin_q_option(message: Message, state: FSMContext, lang: str) -> None:
    current = await state.get_state() or ""
    suffix = current.split(":")[-1]
    letter_by_suffix = {"opt_a": "A", "opt_b": "B", "opt_c": "C", "opt_d": "D"}
    key = letter_by_suffix.get(suffix)
    data = await state.get_data()
    if key is None or not data.get("q_text"):
        await state.clear()
        await message.answer(t("common.unknown_callback", lang))
        return
    cleaned = clean_single_line(message.text or "", 1, MAX_OPTION_LEN)
    texts = _create_options_texts(data)
    if cleaned is None or any(existing.casefold() == cleaned.casefold() for existing in texts):
        await message.answer(t("ad.q_option_invalid", lang))
        return
    await state.update_data({f"opt_{key.lower()}": cleaned})
    texts = _create_options_texts(await state.get_data())
    if key != "D":
        next_key = chr(ord(key) + 1)
        next_state = {
            "A": AdminQuestionStates.opt_b,
            "B": AdminQuestionStates.opt_c,
            "C": AdminQuestionStates.opt_d,
        }[key]
        await state.set_state(next_state)
        prompt = t("ad.ask_q_option", lang, text=esc(str(data.get("q_text"))), key=next_key)
        prompt += "\n\n" + question_options_text(texts, lang=lang)
        await message.answer(prompt, reply_markup=cancel_kb(lang))
        return
    await state.update_data(multiple=None, selected=[])
    await state.set_state(AdminQuestionStates.correct)
    prompt = t(
        "ad.q_type_prompt",
        lang,
        text=esc(str(data.get("q_text"))),
        options=question_options_text(texts, lang=lang),
    )
    await message.answer(prompt, reply_markup=admin_q_type_kb(lang))


@router.message(AdminQuestionStates.explanation, F.text)
async def admin_q_explanation(
    message: Message, state: FSMContext, lang: str, session
) -> None:
    data = await state.get_data()
    test_id = parse_int(str(data.get("test_id")))
    if test_id is None or not data.get("q_text"):
        await state.clear()
        await message.answer(t("ad.test_not_found", lang))
        return
    raw = (message.text or "").strip()
    explanation: str | None = None
    if raw not in {"/skip", "-"}:
        explanation = clean_multiline(raw, 1, MAX_EXPLANATION_LEN)
        if explanation is None:
            await message.answer(t("ad.q_expl_invalid", lang))
            return
    try:
        await _create_question_from_data(session, data, explanation)
    except LookupError:
        await state.clear()
        await message.answer(t("ad.test_not_found", lang))
        return
    except QuestionValidationError as exc:
        await message.answer(t(_q_error_key(exc.code), lang))
        return
    await state.clear()
    await _send_questions_list_message(
        message, session, test_id, lang, t("ad.question_created", lang)
    )


@router.message(AdminQuestionEditStates.text, F.text)
async def admin_qe_text(
    message: Message, state: FSMContext, lang: str, session
) -> None:
    data = await state.get_data()
    qid = parse_int(str(data.get("qid")))
    page = parse_int(str(data.get("page")), 0) or 0
    question = await questions_service.load_question(session, qid) if qid else None
    if question is None:
        await state.clear()
        await message.answer(t("ad.question_not_found", lang))
        return
    try:
        await questions_service.update_question_text(session, question, message.text or "")
    except QuestionValidationError as exc:
        await message.answer(t(_q_error_key(exc.code), lang))
        return
    await state.clear()
    view = await question_detail_view(session, qid, page, lang)
    if view is None:
        await message.answer(t("ad.question_not_found", lang))
        return
    text, kb = view
    await message.answer(t("ad.question_updated", lang) + "\n\n" + text, reply_markup=kb)


@router.message(AdminQuestionEditStates.option, F.text)
async def admin_qe_option(
    message: Message, state: FSMContext, lang: str, session
) -> None:
    data = await state.get_data()
    qid = parse_int(str(data.get("qid")))
    key = str(data.get("key", ""))
    page = parse_int(str(data.get("page")), 0) or 0
    question = await questions_service.load_question(session, qid) if qid else None
    if question is None or key not in OPTION_KEYS:
        await state.clear()
        await message.answer(t("ad.question_not_found", lang))
        return
    try:
        await questions_service.update_question_option(session, question, key, message.text or "")
    except QuestionValidationError:
        await message.answer(t("ad.q_option_invalid", lang))
        return
    await state.clear()
    view = await question_detail_view(session, qid, page, lang)
    if view is None:
        await message.answer(t("ad.question_not_found", lang))
        return
    text, kb = view
    await message.answer(t("ad.question_updated", lang) + "\n\n" + text, reply_markup=kb)


@router.message(AdminQuestionEditStates.explanation, F.text)
async def admin_qe_explanation(
    message: Message, state: FSMContext, lang: str, session
) -> None:
    data = await state.get_data()
    qid = parse_int(str(data.get("qid")))
    page = parse_int(str(data.get("page")), 0) or 0
    question = await questions_service.load_question(session, qid) if qid else None
    if question is None:
        await state.clear()
        await message.answer(t("ad.question_not_found", lang))
        return
    raw = (message.text or "").strip()
    explanation: str | None = None
    if raw not in {"-", "/skip"}:
        explanation = clean_multiline(raw, 1, MAX_EXPLANATION_LEN)
        if explanation is None:
            await message.answer(t("ad.q_expl_invalid", lang))
            return
    try:
        await questions_service.update_question_explanation(session, question, explanation)
    except QuestionValidationError:
        await message.answer(t("ad.q_expl_invalid", lang))
        return
    await state.clear()
    view = await question_detail_view(session, qid, page, lang)
    if view is None:
        await message.answer(t("ad.question_not_found", lang))
        return
    text, kb = view
    await message.answer(t("ad.question_updated", lang) + "\n\n" + text, reply_markup=kb)
