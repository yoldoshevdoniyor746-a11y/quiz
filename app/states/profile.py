from __future__ import annotations

from aiogram.fsm.state import State, StatesGroup


class ProfileStates(StatesGroup):
    first_name = State()
    last_name = State()
