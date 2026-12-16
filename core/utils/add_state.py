from aiogram.fsm.context import FSMContext
from aiogram.fsm.state import State, StatesGroup

class addion_states(StatesGroup):
    reason = State()
    id = State()

class login_admin(StatesGroup):
    password = State()
