from aiogram.types import Message
from aiogram import Router, F, Bot

from core.data.tricks.tricks import tricks
from core.settings import settings

import re

router = Router()

@router.message(F.text.lower().regexp(r'([./!]|)(скам|мику|бот) лс', mode='fullmatch'))
async def bot_pm(msg: Message, bot: Bot):
    
    bot_me = await bot.get_me()
    
    text = tricks['bot_pm']['bot_pm'].format(bot_username=bot_me.username)
    
    await msg.answer(text, disable_web_page_preview=True)

