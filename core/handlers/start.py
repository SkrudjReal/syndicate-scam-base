from aiogram.types import Message
from asyncmy.cursors import DictCursor as Cursor
from aiogram import Bot, Router, F
from aiogram.fsm.context import FSMContext
from aiogram.types import BufferedInputFile, CallbackQuery, ReplyKeyboardRemove
from aiogram.filters import CommandStart

from core.data.tricks.tricks import tricks
from core.keyboards.start import start_kb_inline
from core.settings import IMGs
from core.utils.callbackdata import MainMenu

from core import func

import asyncio

router = Router()


@router.message(CommandStart(), F.chat.type == 'private')
async def start(msg: Message, state: FSMContext):
    await state.clear()
    if not IMGs.main_img:
        with open('media/main.jpg', 'rb') as img:
            result = await msg.answer_photo(
                BufferedInputFile(
                    img.read(),
                    filename='main.jpg'
                ),
                caption=tricks['start']['welcome_text'], reply_markup=start_kb_inline()
            )
            IMGs.main_img = result.photo[-1].file_id
    else:
        await msg.answer_photo(
            IMGs.main_img,
            caption=tricks['start']['welcome_text'], reply_markup=start_kb_inline()
        )
    await asyncio.sleep(0.1)
    await msg.answer(tricks['start']['keyboard_del'], reply_markup=ReplyKeyboardRemove())
