from aiogram.types import Message
from asyncmy.cursors import DictCursor as Cursor
from aiogram import Bot, Router, F
import re
import random
from aiogram.filters import CommandStart, Command
from core.utils.db_api.repo_users import RequestsRepoUser
from core.data.tricks.tricks import tricks
from core.data import texttriggers as trg
from core import func
from redis.asyncio import Redis
from core.keyboards.start import *

router = Router()


@router.message(F.text == "ид")
async def get_id(msg: Message, bot: Bot, db: Cursor, repo_users: RequestsRepoUser):
    if msg.reply_to_message:
        id = msg.reply_to_message.from_user.id
        name = msg.reply_to_message.from_user.full_name
    else:
        id = msg.from_user.id
        name = msg.from_user.full_name
    
    enty = func.entity_create(id, name)

    await msg.answer(tricks['users']['id_result'].format(entity=enty, user_id=id))
