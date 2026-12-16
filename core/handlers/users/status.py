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

@router.message(F.text.lower() == 'статус', F.chat.type == 'private')
@router.message(F.text.lower() == 'статус  👤', F.chat.type == 'private')
@router.message(Command('status'), F.chat.type == 'private')
async def start(msg: Message, bot: Bot, db: Cursor, repo_users: RequestsRepoUser):
    id = msg.from_user.id
    full_name = msg.from_user.full_name
    name_enty = func.entity_create_full_name(id, full_name)

    check_id = func.link_getter(msg.text) 
    print(check_id)

    if check_id: 
        user_status = await repo_users.get_user_status(int(check_id))

        if user_status:
            reason = user_status['reason']
            status = tricks['users']['status_scam'].format(reason=reason)
        elif user_status==None:
            status = tricks['users']['status_clean']
        else:
            status = tricks['users']['status_clean']

        await msg.answer(
            tricks['users']['status_target'].format(
                mention=func.entity_create(int(check_id), f"{check_id}"),
                status=status
            )
        )
        return

    user_status = await repo_users.get_user_status(id)

    if user_status:
        reason = user_status['reason']
        status = tricks['users']['status_scam'].format(reason=reason)
    else:
        status = tricks['users']['status_clean']

    await msg.answer(tricks['users']['status_self'].format(mention=name_enty, status=status))
