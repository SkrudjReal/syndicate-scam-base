from aiogram import Router
from aiogram.enums import ChatType, ParseMode
from aiogram.exceptions import TelegramBadRequest
from aiogram.filters import Command
from aiogram.types import Message


router = Router(name=__name__)


@router.message(Command(commands=['dev', 'developer', 'info']))
async def dev(msg: Message) -> None:
    text = (
        '<tg-emoji emoji-id="5305267075739037458">🍷</tg-emoji> '
        'Project minded-dev is <b><a href="https://t.me/velunae">@velunae</a></b>'
    )
    effect_id = '5159385139981059251' if msg.chat.type == ChatType.PRIVATE else None
    try:
        await msg.answer(text, parse_mode=ParseMode.HTML, message_effect_id=effect_id)
    except TelegramBadRequest:
        plain_text = text.replace(
            '<tg-emoji emoji-id="5305267075739037458">🍷</tg-emoji>', '🍷'
        )
        await msg.answer(plain_text, parse_mode=ParseMode.HTML)
