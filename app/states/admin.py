from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class AdminSubjectStates(StatesGroup):
    add = State()
    rename = State()


class AdminCategoryStates(StatesGroup):
    add = State()
    rename = State()


class AdminTestCreateStates(StatesGroup):
    title = State()
    subject = State()
    category = State()
    time = State()
    start = State()
    end = State()


class AdminTestEditStates(StatesGroup):
    title = State()
    time = State()
    start = State()
    end = State()
    subject = State()
    category = State()


class AdminQuestionStates(StatesGroup):
    text = State()
    opt_a = State()
    opt_b = State()
    opt_c = State()
    opt_d = State()
    correct = State()
    explanation = State()


class AdminQuestionEditStates(StatesGroup):
    text = State()
    option = State()
    correct = State()
    explanation = State()


class AdminImportStates(StatesGroup):
    file = State()


class AdminUserStates(StatesGroup):
    search = State()
