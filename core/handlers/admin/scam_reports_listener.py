import re
import logging

from aiogram import F, Router
from aiogram.types import Message

from core.settings import SYNDICATE_SYNDIBASE, SYNDIBASE_TOPIC_ID
from core.utils.db_api.repo_users import RequestsRepoUser


router = Router()


# ID: 6+ digits, может быть с префиксом @ или без
_ID_PATTERN = re.compile(r'\b(\d{6,14})\b')
# Username: должен начинаться с буквы
_USERNAME_PATTERN = re.compile(r'@([A-Za-z]\w{3,31})')

@router.message(
    F.chat.id == SYNDICATE_SYNDIBASE,
    F.message_thread_id == SYNDIBASE_TOPIC_ID,
    F.text,
)
async def scam_reports_listener(msg: Message, repo_users: RequestsRepoUser):
    if not msg.from_user or msg.from_user.is_bot:
        return

    text = msg.text or ''
    if not text:
        return

    reported_id: int | None = None
    reported_username: str | None = None
    identifier: str | None = None

    # ID в приоритете (6+ цифр)
    id_match = _ID_PATTERN.search(text)
    if id_match:
        reported_id = int(id_match.group(1))
        identifier = str(reported_id)
    else:
        username_match = _USERNAME_PATTERN.search(text)
        if username_match:
            reported_username = username_match.group(1)
            identifier = f'@{reported_username}'

    if identifier is None:
        return

    # Не записываем если репортер пишет про себя
    if reported_id == msg.from_user.id:
        return
    if reported_username and msg.from_user.username \
            and reported_username.lower() == msg.from_user.username.lower():
        return

    # Ссылка на сообщение
    try:
        message_link = msg.get_url(include_thread_id=True)
    except Exception:
        message_link = None
    if not message_link:
        return

    try:
        await repo_users.add_scam_report_queue(
            identifier=identifier,
            reported_id=reported_id,
            reported_username=reported_username,
            reporter_id=msg.from_user.id,
            reporter_name=msg.from_user.full_name,
            reporter_username=msg.from_user.username,
            chat_id=msg.chat.id,
            message_id=msg.message_id,
            message_link=message_link,
        )
    except Exception:
        logging.exception("Failed to enqueue scam report")
