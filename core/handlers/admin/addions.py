from aiogram.types import InlineQuery, InlineQueryResultArticle, InlineQueryResultCachedPhoto, InputTextMessageContent, Message, BufferedInputFile
from asyncmy.cursors import DictCursor as Cursor
from aiogram import Bot, Router, F, html
from aiogram.filters import Command
from aiogram.exceptions import TelegramRetryAfter, TelegramBadRequest
from core.utils.db_api.repo_users import RequestsRepoUser
from core.data import texttriggers as trg
from core.data.tricks.tricks import tricks
from core import func
from core.utils.add_state import addion_states
from aiogram.fsm.context import FSMContext
from pyrogram import Client, enums
from pyrogram.types import Photo, Animation
from pyrogram.errors import UserAlreadyParticipant, ChatAdminRequired, ChannelPrivate, FloodWait, InviteRequestSent

from core.settings import (
    SYNDICATE_CHATS, SCAM_WORDS, CMD_TOPIC_ACCESS, SCAM_OWNERS,
    IMGs, SYNDICATE_ADMINS_CHAT, refresh_admin_chat_members, SYNDICATE_SYNDIBASE, SYNDIBASE_TOPIC_ID,
    SYNDIBASE_USERNAME, SYNDICATE_ZAM, SYNDICATE_ZAM_NICK, SYNDICATE_OWNER_NICK, SYNDICATE_OWNER,
    GLOBAN_GIVE_CHAT, COMMAND_LOG_CHAT_ID, queue, SCAM_BASE_ONWER_NICK, SCAM_BASE_OWNER, settings
)
from core.utils.genai import gpt_thinks
from core.utils.image_gen import MikuImageGenerator
from core.utils.scam_ai import handle_scam_ai, analyze_message, media_file, ADMIN_REASON_FALLBACK
from cachetools import TTLCache
from core.data.tricks.tricks import Emoji

import asyncio
import hashlib
import logging
import random
import re
import os
from datetime import datetime

router = Router()

# TTLCache для pending подтверждений скам-вноса (5 минут)
# Ключ: chat_id, Значение: {msg_id: {user_id, scam_id, reason, proofs, proofs_reserve, admin, target_mention, scam_name}}
pending_scam_confirmations = TTLCache(maxsize=100, ttl=300)


def _msg_command_text(msg: Message) -> str:
    return msg.text or msg.caption or ''


async def _log_admin_action(
    repo_users: RequestsRepoUser,
    msg: Message,
    action: str,
    target_id: int | None = None,
    target_name: str | int | None = None,
    details: str | None = None,
):
    await repo_users.add_scam_admin_action_log(
        admin_id=msg.from_user.id,
        action=action,
        target_id=target_id,
        target_name=str(target_name) if target_name is not None else None,
        details=details,
        command_text=_msg_command_text(msg),
    )


def _format_log_dt(value) -> str:
    if isinstance(value, datetime):
        return value.strftime('%Y-%m-%d %H:%M:%S')
    return str(value)


def _format_admin_logs_text(admin_data: dict, logs: list[dict] | None) -> str:
    admin_name = admin_data.get('full_name') or admin_data.get('id')
    admin_id = admin_data.get('id')
    generated_at = datetime.now().strftime('%Y-%m-%d %H:%M:%S')

    lines = [
        'ЛОГИ ДЕЙСТВИЙ АДМИНА СКАМ-БАЗЫ',
        '=' * 48,
        f'Админ: {admin_name} [{admin_id}]',
        f'Всего записей: {len(logs or [])}',
        f'Сформировано: {generated_at}',
        '=' * 48,
        '',
    ]

    if not logs:
        lines.append('Логов за всё время не найдено.')
        return '\n'.join(lines)

    for num, row in enumerate(logs, 1):
        target = 'не указана'
        if row.get('target_id') is not None:
            target = f'{row.get("target_name") or row["target_id"]} [{row["target_id"]}]'
        elif row.get('target_name'):
            target = str(row['target_name'])

        lines.extend([
            f'{num}. [{_format_log_dt(row.get("created_at"))}] {row.get("action")}',
            f'   Цель: {target}',
        ])
        if row.get('details'):
            lines.append(f'   Детали: {row["details"]}')
        if row.get('command_text'):
            lines.append(f'   Команда: {row["command_text"]}')
        lines.append('')

    return '\n'.join(lines)


async def _resolve_log_target(msg: Message, repo_users: RequestsRepoUser, app: Client) -> dict | None:
    link = func.link_getter(_msg_command_text(msg))
    if not link and msg.reply_to_message:
        link = msg.reply_to_message.from_user.id
    if not link:
        raw_id = re.search(r'(?<!\d)(\d{5,32})(?!\d)', _msg_command_text(msg))
        if raw_id:
            link = int(raw_id.group(1))
    if not link:
        return None

    user_data = await func.get_user(repo_users, app, link)
    if user_data:
        return user_data

    if str(link).isdigit():
        return {'id': int(link), 'full_name': str(link), 'username': None}

    return None


def _get_inline_check_link(query: str) -> str | int | None:
    target = query.strip()
    if not target:
        return None

    if match := re.fullmatch(r'(чек|скам)\s+(.+)', target, re.IGNORECASE):
        target = match.group(2).strip()

    link = func.link_getter(target)
    if link:
        return link

    if raw_id := re.fullmatch(r'\d{5,32}', target):
        return int(raw_id.group(0))

    if username := re.fullmatch(r'@?([\w\d]{4,32})', target):
        return username.group(1)

    return None


def _inline_help_result() -> InlineQueryResultArticle:
    text = (
        f'{Emoji.syndi_heart} <b>Проверка SYNDICATE SCAM BASE</b>\n\n'
        'Чтобы проверить пользователя через inline-режим, начните вводить в любом чате:\n\n'
        '<code>@bot_username @username</code>\n'
        'или\n'
        '<code>@bot_username 123456789</code>\n\n'
        'Когда появится результат проверки, нажмите на него — бот отправит проверку в чат.'
    )

    return InlineQueryResultArticle(
        id='scam-check-help',
        title='Проверить пользователя в скам-базе',
        description='Введите @username или ID после username бота',
        input_message_content=InputTextMessageContent(
            message_text=text,
            parse_mode='HTML',
        ),
    )


async def build_scam_check_result(
    repo_users: RequestsRepoUser,
    app: Client,
    app_scam_db_helper: Client,
    link: str | int,
) -> dict | None:
    if not link:
        return None

    user_data = await func.get_user(repo_users, app, link)
    if user_data is None:
        return {
            'error': tricks['addions']['username_not_found'].format(link=link),
            'title': 'Юзернейм не найден',
            'description': 'Используйте айди пользователя',
        }

    scam_id = user_data['id']
    target_mention = func.entity_create_consider_username(user_data)
    check_status = await repo_users.get_check_status(scam_id)

    if not SYNDICATE_ADMINS_CHAT.get('admins'):
        await refresh_admin_chat_members(app_scam_db_helper)

    staff_profile = await repo_users.get_admin_staff(scam_id)
    path = tricks['addions']['img_paths']['user_not_in_scam_db']
    obj_path = IMGs.user_not_in_scam_db
    obj_attr = 'user_not_in_scam_db'
    title = f'{Emoji.syndi_heart} Пользователь не в скам базе'
    description = str(user_data['full_name'])

    if (scam_id in SYNDICATE_ADMINS_CHAT['admins']
            and not await repo_users.was_admin_removed(scam_id)):
        if scam_id == SYNDICATE_ZAM:
            text = SYNDICATE_ZAM_NICK.format(target_mention)
        elif scam_id == SYNDICATE_OWNER:
            text = SYNDICATE_OWNER_NICK.format(target_mention)
        elif scam_id == SCAM_BASE_OWNER:
            text = SCAM_BASE_ONWER_NICK.format(target_mention)
        else:
            text = tricks['addions']['scam_check_is_admin'].format(mention=target_mention)
        path = tricks['addions']['img_paths']['user_is_scam_admin']
        obj_path = IMGs.user_is_scam_admin
        obj_attr = 'user_is_scam_admin'
        title = '💎 Админ SYNDICATE'
    elif check_status and check_status.get('scam_id'):
        scam_admin_id = check_status['scam_admin']
        admin = await repo_users.get_user(scam_admin_id)
        if admin:
            admin_mention = func.entity_create(admin['id'], admin['full_name'])
        else:
            admin_mention = func.entity_create(scam_admin_id, scam_admin_id)
        if 'тима' in check_status['scam_reason'].lower() or 'тимы' in check_status['scam_reason'].lower():
            text = tricks['addions']['scam_check_is_scam_2'].format(
                mention=target_mention,
                reason=check_status["scam_reason"],
                proofs=check_status["scam_proofs"],
                proofs_reserve=check_status["scam_proofs_reserve"].lower().replace('ссылка', 'рез').replace('сылка', 'рез') or tricks['addions']['proofs_empty'],
                admin_mention=admin_mention
            )
        else:
            text = tricks['addions']['scam_check_is_scam'].format(
                mention=target_mention,
                reason=check_status["scam_reason"],
                proofs=check_status["scam_proofs"],
                proofs_reserve=check_status["scam_proofs_reserve"].lower().replace('ссылка', 'рез').replace('сылка', 'рез') or tricks['addions']['proofs_empty'],
                admin_mention=admin_mention
            )
        path = tricks['addions']['img_paths']['user_in_scam_db']
        obj_path = IMGs.user_in_scam_db
        obj_attr = 'user_in_scam_db'
        title = '⚠️ Пользователь в скам базе'
        description = check_status["scam_reason"]
    elif check_status and check_status.get('scam_partnership_user_id'):
        scam_part_admin_id = check_status['scam_partnership_admin']
        admin = await repo_users.get_user(scam_part_admin_id)
        if admin:
            admin_mention = func.entity_create(admin['id'], admin['full_name'])
        else:
            admin_mention = func.entity_create(scam_part_admin_id, scam_part_admin_id)
        text = tricks['addions']['scam_check_is_scam_partnership'].format(
            mention=target_mention,
            reason=check_status["scam_partnership_reason"],
            proofs=check_status["scam_partnership_proofs"],
            admin_mention=admin_mention
        )
        path = tricks['addions']['img_paths']['user_in_partnership_scam_db']
        obj_path = IMGs.user_in_partnership_scam_db
        obj_attr = 'user_in_partnership_scam_db'
        title = '⚠️ Сотрудничает со скамером'
        description = check_status["scam_partnership_reason"]
    elif check_status and check_status.get('suspicious_user_id'):
        sus_admin_id = check_status['suspicious_admin']
        admin = await repo_users.get_user(sus_admin_id)
        if admin:
            admin_mention = func.entity_create(admin['id'], admin['full_name'])
        else:
            admin_mention = func.entity_create(sus_admin_id, sus_admin_id)
        text = tricks['addions']['scam_check_is_suspicious'].format(
            mention=target_mention,
            reason=check_status["suspicious_reason"],
            proofs=check_status["suspicious_proofs"],
            admin_mention=admin_mention
        )
        path = tricks['addions']['img_paths']['user_in_partnership_scam_db']
        obj_path = IMGs.user_in_partnership_scam_db
        obj_attr = 'user_in_partnership_scam_db'
        title = '⚠️ Подозрительный пользователь'
        description = check_status["suspicious_reason"]
    elif check_status and check_status.get('partnership_user_id'):
        text = tricks['addions']['scam_check_is_partner'].format(mention=target_mention)
        title = '🤝 Партнёр SYNDICATE'
    elif check_status and check_status.get('exclusion_user_id'):
        text = tricks['addions']['scam_check_is_exclusion_user'].format(mention=target_mention)
        title = '✏️ Пользователь в исключениях'
    else:
        text = tricks['addions']['scam_check_is_not_scam'].format(mention=target_mention)

    if staff_profile and staff_profile.get('custom_text'):
        text = staff_profile['custom_text'].replace('{mention}', target_mention)

    if user_data.get('type') == 'channel':
        text = f'📢 <b>Канал:</b> {target_mention}\n\n' + text
        title = title.replace('Пользователь', 'Канал').replace('пользователь', 'канал')

    text = text.rstrip()

    return {
        'scam_id': scam_id,
        'target_mention': target_mention,
        'text': text,
        'title': title,
        'description': description,
        'path': path,
        'obj_path': obj_path,
        'obj_attr': obj_attr,
        'staff_profile': staff_profile,
    }


# @router.message((F.chat.id == ADMIN_CHAT) & (F.text.lower().startswith('мику')))
# async def syndicate_assistant_reply(msg: Message, app: Client):
    
#     type_of_text = msg.text or msg.caption
    
#     if not type_of_text:
#         return
    
#     ai_answer = gpt_thinks(type_of_text, msg.from_user.full_name, msg.from_user.id)
    
#     if not ai_answer:
#         return await app.send_message(
#             chat_id=msg.chat.id,
#             text='Генерация ответа не удалась',
#             reply_to_message_id=msg.message_id
#         )
    
#     await app.send_message(
#         chat_id=msg.chat.id,
#         text=f'{ai_answer}',
#         reply_to_message_id=msg.message_id
#     )

# @router.message((F.chat.id == ADMIN_CHAT) & (F.reply_to_message.from_user.id == 900000051))
# async def syndicate_assistant_reply_to(msg: Message, app: Client):
    
#     type_of_text = msg.text or msg.caption
    
#     if not type_of_text:
#         sticker_set = await app.get_stickers("Miku01vocaloid")
#         random_sticker = random.choice(sticker_set)
#         await app.send_chat_action(msg.chat.id, enums.ChatAction.CHOOSE_STICKER)
#         num = random.choice([1,2,3,4])
#         await asyncio.sleep(num)
#         return await app.send_sticker(
#             msg.chat.id,
#             random_sticker.file_id,
#             reply_to_message_id=msg.message_id
#         )
    
#     ai_answer = gpt_thinks(type_of_text, msg.from_user.full_name, msg.from_user.id)
    
#     if not ai_answer:
#         return await app.send_message(
#             chat_id=msg.chat.id,
#             text='Генерация ответа не удалась',
#             reply_to_message_id=msg.message_id
#         )
    
#     await app.send_message(
#         chat_id=msg.chat.id,
#         text=f'{ai_answer}',
#         reply_to_message_id=msg.message_id
#     )

@router.message(Command('ai'))
async def ai_chat_reply(msg: Message, bot: Bot, app: Client, repo_users: RequestsRepoUser):
    from core.utils.ai_access import require_ai_access
    if not await require_ai_access(msg, bot, repo_users):
        return
    await handle_scam_ai(msg, bot, app)


@router.message(Command('ai_img'))
async def ai_generate_image(msg: Message, bot: Bot, repo_users: RequestsRepoUser):
    from core.utils.ai_access import require_ai_access
    if not await require_ai_access(msg, bot, repo_users):
        return
    wait_msg = await msg.answer('🎨 Генерирую изображение Мику...', disable_web_page_preview=True)
    image_bytes = await MikuImageGenerator.generate()
    if image_bytes is None:
        return await wait_msg.edit_text('❌ Не удалось сгенерировать изображение, попробуйте позже.')
    photo = BufferedInputFile(image_bytes, filename='miku_ai.png')
    await msg.answer_photo(photo)
    await wait_msg.delete()


@router.message(F.text.regexp(trg.remove_scam, mode='fullmatch'))
async def remscam(msg: Message, bot: Bot, repo_users: RequestsRepoUser, app: Client, app_scam_db_helper, bot_reserve: Bot):

    adminlist = await repo_users.get_scamdb_admins()
    if adminlist:
        adminlist = [u['user_id'] for u in adminlist]
    
    if msg.from_user.id not in SCAM_OWNERS:
        if msg.from_user.id not in adminlist:
            return
    
    link = func.link_getter(msg.text)
    if not link and msg.reply_to_message:
        link = msg.reply_to_message.from_user.id

    # Check if id exist and get entity info
    user_data = await func.get_user(repo_users, app, link)

    if user_data is None:
        return await msg.answer(tricks['addions']['username_not_found'].format(link=link), disable_web_page_preview=True)

    scam_id = user_data['id']
    scam_name = user_data['full_name']
    target_mention = func.entity_create_consider_username(user_data)

    scammers = await repo_users.get_scamlist()
    admin_scamdb = await repo_users.get_scamdb_admin(msg.from_user.id)

    if scammers:
        scammers = [u['id'] for u in scammers]

    text_unban = random.choice(['.', '!', '/', '']) + f'Глоразбан @{scam_id}'

    if scam_id not in scammers:
        return await msg.answer(tricks['addions']['user_not_in_scam'].format(mention=target_mention), disable_web_page_preview=True)
    else:
        await repo_users.remove_scam_report(scam_id)
        await _log_admin_action(
            repo_users,
            msg,
            'remove_scam',
            target_id=scam_id,
            target_name=scam_name,
            details='Вынос пользователя из скам-базы'
        )
        await func.send_admin_command_log(
            bot_reserve,
            COMMAND_LOG_CHAT_ID,
            func.entity_create(msg.from_user.id, msg.from_user.full_name),
            '-скам',
            target_mention,
        )
        if admin_scamdb and admin_scamdb['score'] > 0:
            await repo_users.update_admin_score(msg.from_user.id, 1, '-')
        await msg.answer(tricks['addions']['user_removed'].format(mention=target_mention), disable_web_page_preview=True)
        await asyncio.sleep(0.1)
        if msg.chat.id == SYNDICATE_SYNDIBASE:
            await app.send_message(chat_id=GLOBAN_GIVE_CHAT, text=text_unban, disable_web_page_preview=True)


@router.message(F.text.regexp(trg.remove_scam_list, mode='fullmatch'))
async def remove_scam_list(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
    app_scam_db_helper: Client,
    bot_reserve: Bot,
):

    adminlist = await repo_users.get_scamdb_admins()
    if adminlist:
        adminlist = [u['user_id'] for u in adminlist]

    if msg.from_user.id not in SCAM_OWNERS:
        if msg.from_user.id not in adminlist:
            return

    if not msg.reply_to_message:
        return await msg.answer(tricks['addions']['need_reply_list'], disable_web_page_preview=True)

    reply_msg_text = msg.reply_to_message.text or msg.reply_to_message.caption

    if not reply_msg_text:
        return await msg.answer(tricks['addions']['need_reply_album'], disable_web_page_preview=True)

    link_list = []
    link_list_db = []
    link_list_text_add = ''
    link_list_length = 0
    link_list_length_active = False

    for user_id in reply_msg_text.split():
        if not user_id.strip():
            continue

        if link_list_length >= 3500 and link_list_length_active is False:
            link_list_text_add += tricks['addions']['list_too_long_suffix']
            link_list_length_active = True

        if link := func.link_getter(user_id):
            if isinstance(link, int):
                if link_list_length < 3500:
                    link_list.append(link)
                    link_list_length += len(str(link))
                link_list_db.append(link)
        else:
            if link := re.search(r'(\d{5,32})', user_id):
                link = int(link.group(1))
                if link_list_length < 3500:
                    link_list.append(link)
                    link_list_length += len(str(link))
                link_list_db.append(link)

    link_list = list(dict.fromkeys(link_list))
    link_list_db = list(dict.fromkeys(link_list_db))

    if not link_list_db:
        return await msg.answer(tricks['addions']['ids_not_found'], disable_web_page_preview=True)

    scammers = await repo_users.get_scamlist()
    scammers = {u['id']: u for u in scammers} if scammers else {}
    admin_scamdb = await repo_users.get_scamdb_admin(msg.from_user.id)
    admin_mention = func.entity_create(msg.from_user.id, msg.from_user.full_name)

    mention_list = []
    removed_ids = []
    scammers_approved = 0
    scammers_denied = 0

    for scam_id in link_list_db:
        if scam_id not in scammers:
            scammers_denied += 1
            continue

        target = await repo_users.get_user(scam_id)
        if target:
            target_mention = func.entity_create(target['id'], target['full_name'])
        else:
            target_mention = func.entity_create(scam_id, scam_id)

        if scam_id in link_list:
            mention_list.append(target_mention)

        await repo_users.remove_scam_report(scam_id)
        await _log_admin_action(
            repo_users,
            msg,
            'remove_scam_list',
            target_id=scam_id,
            target_name=target['full_name'] if target else scam_id,
            details='Массовый вынос пользователя из скам-базы'
        )
        removed_ids.append(scam_id)
        scammers_approved += 1

    if admin_scamdb and admin_scamdb['score'] > 0 and scammers_approved > 0:
        score = min(scammers_approved, admin_scamdb['score'])
        await repo_users.update_admin_score(msg.from_user.id, score, '-')

    text = tricks['addions']['remove_scam_list_removed'].format(
        mentions='\n'.join(mention_list) or 'Список слишком длинный',
        suffix=link_list_text_add,
        admin_mention=admin_mention,
        approved=scammers_approved,
        denied=scammers_denied
    )

    await msg.answer(text, disable_web_page_preview=True)

    if removed_ids:
        await func.send_admin_command_log(
            bot_reserve,
            COMMAND_LOG_CHAT_ID,
            admin_mention,
            '-скам список',
            f'<b>список из {len(removed_ids)} пользователей</b>',
        )

    if removed_ids and msg.chat.id == SYNDICATE_SYNDIBASE:
        await queue.put(lambda: func.globan_remove_chat(app_scam_db_helper, removed_ids))
    
@router.message(F.text.regexp(trg.add_scam_ai, mode='fullmatch') | F.caption.regexp(trg.add_scam_ai, mode='fullmatch'))
@router.message(F.text.regexp(trg.add_scam, mode='fullmatch'))
async def add_scam(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
    app_scam_db_helper: Client,
    bot_reserve: Bot
):

    if not msg.from_user or not await func.is_scam_admin(repo_users, msg.from_user.id):
        return

    admin = msg.from_user

    # Get and check input info
    command_text = _msg_command_text(msg)
    ai_command = trg.add_scam_ai.fullmatch(command_text)
    if ai_command:
        from core.utils.ai_access import require_ai_access
        if not await require_ai_access(msg, bot, repo_users, scam_admin=True):
            return
    reason = '' if ai_command else ' '.join(command_text.splitlines()[1:])
    link = ai_command.group('target') if ai_command else func.link_getter(command_text)
    if ai_command and not link and re.match(r'\+(?:скам|скм)[ \t]+аи[ \t]+(?:@|https?://|-?\d)', command_text, re.I):
        return await msg.answer('Некорректная цель вноса. Укажите <code>@username</code> или числовой ID, затем дополнительный контекст.')
    admin_mention = func.entity_create(admin.id, admin.full_name)
    if not link and msg.reply_to_message:
        reply = msg.reply_to_message
        author = reply.sender_chat or reply.from_user
        link = author.id if author else None
    if ai_command and not link:
        return await msg.answer('Укажите цель: <code>+скам аи @user</code>, <code>+скам аи 123456789</code> или реплай на её сообщение. Причину писать не нужно.')

    # Check if id exist and get entity info
    user_data = await func.get_user(repo_users, app, link)

    if user_data is None:
        return await msg.answer(tricks['addions']['username_not_found'].format(link=link), disable_web_page_preview=True)

    scam_id = user_data['id']
    scam_name = user_data['full_name']
    target_username = user_data['username']
    target_mention = func.entity_create_consider_username(user_data)

    syndicate_admins = SYNDICATE_ADMINS_CHAT.get('admins', [])
    if scam_id in syndicate_admins:
        return await msg.answer(tricks['addions']['protected_chat_member'].format(mention=target_mention), disable_web_page_preview=True)

    is_partner = await repo_users.get_partnership(scam_id)
    if is_partner:
        return await msg.answer(
            tricks['addions']['scam_check_is_partner'].format(mention=target_mention),
            disable_web_page_preview=True
        )

    exclusion = await repo_users.get_exclusion_user(scam_id)
    if exclusion:
        text = tricks['addions']['scam_check_is_exclusion_user'].format(mention=target_mention)
        return await msg.answer(text, disable_web_page_preview=True)

    scam_partnership = await repo_users.get_scam_partnership(scam_id)
    if scam_partnership:
        admin = await repo_users.get_user(scam_partnership['admin'])
        if admin:
            admin_mention = func.entity_create(admin['id'], admin['full_name'])
        else:
            admin_mention = func.entity_create(scam_partnership['admin'], scam_partnership['admin'])

        return await msg.answer(
            tricks['partnerships']['already_scam_partnership_prefix']
            + tricks['addions']['scam_check_is_scam_partnership'].format(
                mention=target_mention,
                reason=scam_partnership['reason'],
                proofs=scam_partnership['proofs'],
                admin_mention=admin_mention
            ),
            disable_web_page_preview=True
        )
    

    if msg.reply_to_message:
        proofs = f'<a href="{msg.reply_to_message.get_url(include_thread_id=True)}">ссылка</a>'
    elif ai_command and media_file(msg):
        proofs = f'<a href="{msg.get_url(include_thread_id=True)}">ссылка</a>'
    else:
        proofs = tricks['addions']['proofs_empty']

    if 'https://t.me/c/' in reason:
        proof = re.search(r'(https://t\.me/c/[\w\d]+/[\w\d]+(|/[\w\d]+))', reason)
        if proof:
            proofs = f'<a href="{proof.group(0)}">Cсылка</a>'
            reason = reason.replace(proof.group(0), '')

    scammers = await repo_users.get_scamlist()

    if scammers:
        scammer = await repo_users.check_scam(scam_id)
        scammers = [u['id'] for u in scammers]

    if scammers and scam_id in scammers:
        return await msg.answer(
            text=tricks['addions']['add_scam_exists'].format(
                target_mention=target_mention,
                reason=scammer["reason"],
                proofs=scammer["proofs"]
            ),
            disable_web_page_preview=True
        )
    else:
        if ai_command:
            reason = ADMIN_REASON_FALLBACK
            try:
                result, _ = await analyze_message(
                    msg, bot, app,
                    user_text=(ai_command.group('operator_context') or '').strip(),
                    context=f'Администратор вносит {target_username or scam_id}. Сформулируй причину по материалам.',
                    for_insertion=True,
                )
                if result['reason']:
                    reason = result['reason']
            except Exception as error:
                logging.getLogger(__name__).warning('AI scam insertion analysis failed: %s', type(error).__name__)

        text = tricks['addions']['add_scam_added'].format(
            target_mention=target_mention,
            reason=html.quote(reason) if ai_command else reason,
            proofs=proofs,
            admin_mention=admin_mention,
        )
        text_ban = random.choice(['.', '!', '/', '']) + f'Глобан @{scam_id}\n{reason.replace("@","")}'
        if msg.reply_to_message or (ai_command and media_file(msg)):
            try:
                proofs_reserve = await func.send_reserve_proofs(
                    msg,
                    bot_reserve,
                    settings.bots.reserve_chat_id,
                    scam_id,
                    app,
                    **({'source_message': msg} if not msg.reply_to_message else {}),
                )
            except Exception as error:
                if not ai_command:
                    raise
                logging.getLogger(__name__).warning('AI scam proof archive failed: %s', type(error).__name__)
                proofs_reserve = proofs
                text += '\nℹ️ Резервная копия пруфов недоступна; сохранена ссылка на исходное сообщение.'
        else:
            proofs_reserve = 'Нету'
        await repo_users.add_scam_report(scam_id, reason, admin.id, proofs, proofs_reserve)
        await _log_admin_action(
            repo_users,
            msg,
            'add_scam',
            target_id=scam_id,
            target_name=scam_name,
            details=f'Причина: {reason}\nПруфы: {proofs}'
        )
        await func.send_admin_command_log(
            bot_reserve,
            COMMAND_LOG_CHAT_ID,
            admin_mention,
            '+скам аи' if ai_command else '+скам',
            target_mention,
        )
        try:
            await repo_users.update_admin_score(admin.id, 1, '+')
        except:
            pass
        await repo_users.add_data_scammer_stats(admin.id)
        try:
            await repo_users.mark_scam_reports_checked_for_user(scam_id, target_username)
        except Exception:
            pass
        await msg.answer(text, disable_web_page_preview=True)
        await asyncio.sleep(0.1)
        if msg.chat.id == SYNDICATE_SYNDIBASE:
            await app_scam_db_helper.send_message(GLOBAN_GIVE_CHAT, text_ban, disable_web_page_preview=True)

@router.message(F.text.lower() == 'да', F.reply_to_message)
async def confirm_scam_add(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
    app_scam_db_helper: Client,
    bot_reserve: Bot
):
    if not msg.reply_to_message:
        return

    cache_key = f'{msg.chat.id}:{msg.reply_to_message.message_id}'
    pending = pending_scam_confirmations.get(cache_key)

    if not pending:
        return
    if pending['user_id'] != msg.from_user.id:
        return

    # Удаляем из кеша
    del pending_scam_confirmations[cache_key]

    scam_id = pending['scam_id']
    reason = pending['reason']
    proofs = pending['proofs']
    proofs_reserve = pending['proofs_reserve']
    admin_id = pending['admin_id']
    admin_mention = pending['admin_mention']
    target_mention = pending['target_mention']

    await repo_users.add_scam_report(scam_id, reason, admin_id, proofs, proofs_reserve)
    target_user = await repo_users.get_user(scam_id)
    await _log_admin_action(
        repo_users,
        msg,
        'add_scam_confirm',
        target_id=scam_id,
        target_name=target_user['full_name'] if target_user else target_mention,
        details=f'Подтверждённый внос\nПричина: {reason}\nПруфы: {proofs}'
    )
    await func.send_admin_command_log(
        bot_reserve,
        COMMAND_LOG_CHAT_ID,
        admin_mention,
        '+скам',
        target_mention,
    )
    try:
        await repo_users.update_admin_score(admin_id, 1, '+')
    except:
        pass
    await repo_users.add_data_scammer_stats(admin_id)
    try:
        target_username = target_user.get('username') if target_user else None
        await repo_users.mark_scam_reports_checked_for_user(scam_id, target_username)
    except Exception:
        pass

    text = tricks['addions']['add_scam_added'].format(
        target_mention=target_mention,
        reason=reason,
        proofs=proofs,
        admin_mention=admin_mention
    )
    text_ban = random.choice(['.', '!', '/', '']) + f'Глобан @{scam_id}\n{reason.replace("@","")}'

    await msg.answer(text, disable_web_page_preview=True)
    await asyncio.sleep(0.1)
    if msg.chat.id == SYNDICATE_SYNDIBASE:
        await app_scam_db_helper.send_message(GLOBAN_GIVE_CHAT, text_ban, disable_web_page_preview=True)


@router.message(F.text.regexp(trg.add_scam_list, mode='fullmatch'))
async def add_scam_list(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
    app_scam_db_helper: Client,
    bot_reserve: Bot,
):

    adminlist = await repo_users.get_scamdb_admins()
    if adminlist:
        adminlist = [u['user_id'] for u in adminlist]
    
    if msg.from_user.id not in SCAM_OWNERS:
        if msg.from_user.id not in adminlist:
            return
    if not msg.reply_to_message:
        return await msg.answer(tricks['addions']['need_reply_list'], disable_web_page_preview=True)

    admin = msg.from_user

    reason = ' '.join(msg.text.splitlines()[1:])
    link_list = []
    link_list_db = []
    link_list_text_add = ''
    link_list_length = 0
    link_list_length_active = False
    mention_list = []
    
    reply_msg_text = msg.reply_to_message.text or msg.reply_to_message.caption
    
    if not reply_msg_text:
        return await msg.answer(tricks['addions']['need_reply_album'], disable_web_page_preview=True)
    
    for id in reply_msg_text.split():
        if not id.strip():
            continue
        
        if link_list_length >= 3500 and link_list_length_active is False:
            link_list_text_add += tricks['addions']['list_too_long_suffix']
            link_list_length_active = True
        
        if link := func.link_getter(id):
            if isinstance(link, int):
                if link_list_length < 3500:
                    link_list.append(link)
                    link_list_length += len(str(link))
                link_list_db.append(link)
        else:
            if link := re.search(r'(\d{5,32})', id):
                if link_list_length < 3500:
                    link_list.append(int(link.group(1)))
                    link_list_length += len(str(link))
                link_list_db.append(int(link.group(1)))
    
    if not link_list:
        return await msg.answer(tricks['addions']['ids_not_found'], disable_web_page_preview=True)
    
    admin_mention = func.entity_create(admin.id, admin.full_name)

    for id in link_list:
        target = await repo_users.get_user(id)
        if target:
            target_mention = func.entity_create(target['id'], target['full_name'])
            scam_name = target['full_name']
        else:
            target_mention = func.entity_create(id, id)
            scam_id = id
            scam_name = id
            await repo_users.add_data_user(scam_id, scam_name)
        mention_list.append(target_mention)

    for id in link_list_db:
        target = await repo_users.get_user(id)
        if target:
            scam_name = target['full_name']
        else:
            scam_id = id
            scam_name = id
            await repo_users.add_data_user(scam_id, scam_name)

    proofs = f'<a href="{msg.reply_to_message.get_url(include_thread_id=True)}">ссылка</a>'

    if 'https://t.me/c/' in reason:
        proof = re.search(r'(https://t\.me/c/[\w\d]+/[\w\d]+(|/[\w\d]+))', reason)
        if proof:
            proofs = f'<a href="{proof.group(0)}">Cсылка</a>'
            reason = reason.replace(proof.group(0), '')

    scammers = await repo_users.get_scamlist()
    
    if scammers:
        scammers = [u['id'] for u in scammers]
    else:
        await repo_users.add_scam_report(777000, 'тест', 777000, 'тест')
        scammers = await repo_users.get_scamlist()
        scammers = [u['id'] for u in scammers]
    
    scammers_approved = 0
    scammers_denied = 0
    score = 0
    
    for scam_id in link_list_db:
        if scam_id in scammers:
            scammers_denied += 1
        else:
            is_partner = await repo_users.get_partnership(scam_id)
            exclusion = await repo_users.get_exclusion_user(scam_id)
            if is_partner or exclusion:
                scammers_denied += 1
                mention_list = [m for m in mention_list if str(scam_id) not in m]
                continue
            scammers_approved += 1
            score += 1
            await repo_users.add_scam_report(scam_id, reason, admin.id, proofs)
            target = await repo_users.get_user(scam_id)
            await _log_admin_action(
                repo_users,
                msg,
                'add_scam_list',
                target_id=scam_id,
                target_name=target['full_name'] if target else scam_id,
                details=f'Массовый внос\nПричина: {reason}\nПруфы: {proofs}'
            )
    
    text = tricks['addions']['add_scam_list_added'].format(
        mentions='\n'.join([m for m in mention_list]),
        suffix=link_list_text_add,
        reason=reason,
        proofs=proofs,
        admin_mention=admin_mention,
        approved=scammers_approved,
        denied=scammers_denied
    )
    
    try:
        await repo_users.update_admin_score(admin.id, score, '+')
    except:
        pass
    await repo_users.add_data_scammer_stats(admin.id, score)
    await msg.answer(text, disable_web_page_preview=True)

    if scammers_approved:
        await func.send_admin_command_log(
            bot_reserve,
            COMMAND_LOG_CHAT_ID,
            admin_mention,
            '+скам список',
            f'<b>список из {scammers_approved} пользователей</b>',
        )
    
    await queue.put(lambda: func.globan_give_chat(app_scam_db_helper, link_list, reason))



@router.message(F.text.regexp(trg.scamlist, mode='fullmatch'))
async def scamlist(msg: Message, bot: Bot, db: Cursor, repo_users: RequestsRepoUser, app: Client):

    adminlist = await repo_users.get_scamdb_admins()
    if adminlist:
        adminlist = [u['user_id'] for u in adminlist]
    
    if msg.from_user.id not in SCAM_OWNERS:
        if msg.from_user.id not in adminlist:
            return

    scamlist = await repo_users.get_scamlist()
    scamlist_text = await func.get_scamlist(scamlist, repo_users)

    text = tricks['addions']['scam_list_title'].format(scamlist=scamlist_text)

    await msg.answer(text, disable_web_page_preview=True)


@router.message(F.text.regexp(trg.scam_admin_logs, mode='fullmatch'))
async def scam_admin_logs(msg: Message, bot: Bot, repo_users: RequestsRepoUser, app: Client):
    if msg.from_user.id not in SCAM_OWNERS:
        return

    target = await _resolve_log_target(msg, repo_users, app)
    if target is None:
        return await msg.answer(
            'Укажите админа: <code>скам логи @user</code> или <code>скам логи 123456789</code>',
            disable_web_page_preview=True
        )

    logs = await repo_users.get_scam_admin_action_logs(target['id'])
    report_text = _format_admin_logs_text(target, logs)
    file = BufferedInputFile(
        report_text.encode('utf-8'),
        filename=f'scam_admin_logs_{target["id"]}.txt'
    )
    await msg.answer_document(
        file,
        caption=f'📄 Логи действий админа {func.entity_create_consider_username(target)}',
        disable_web_page_preview=True
    )


@router.message(F.chat.type == 'private', F.text.regexp(r'(@[\w]{4,32}|\d{4,16})', mode='fullmatch'))
@router.message(F.text.regexp(trg.check_scam, mode='fullmatch'))
async def check_scam(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
    app_scam_db_helper: Client,
    target_link: str | int | None = None,
):
    link = target_link
    if link is None:
        if msg.chat.type == 'private' and (msg.text.startswith('@') or msg.text.isdigit()):
            link = int(msg.text) if msg.text.isdigit() else func.link_getter(msg.text)
        else:
            link = func.link_getter(' '.join(msg.text.split()[1:]))
        if not link and msg.reply_to_message:
            link = msg.reply_to_message.from_user.id
    if not link:
        # `чек`/`/check` without a target checks the command author.
        link = msg.from_user.id

    result = await build_scam_check_result(repo_users, app, app_scam_db_helper, link)
    if not result:
        return
    if result.get('error'):
        return await msg.answer(result['error'], disable_web_page_preview=True)

    scam_id = result['scam_id']
    text = result['text']
    staff_profile = result['staff_profile']

    if staff_profile and staff_profile.get('photo_file_id'):
        return await msg.answer_photo(staff_profile['photo_file_id'], caption=text)

    if scam_id in SYNDICATE_ADMINS_CHAT.get('admins', []):
        profile_pics = await bot.get_user_profile_photos(scam_id, limit=1)
        if len(profile_pics.photos) >= 1:
            profile_pic = profile_pics.photos[0][-1].file_id
            return await msg.answer_photo(profile_pic, caption=text)
    
    await func.send_photo(msg, result['path'], result['obj_path'], text, result['obj_attr'])


@router.inline_query()
async def inline_check_scam(inline_query: InlineQuery, repo_users: RequestsRepoUser, app: Client, app_scam_db_helper: Client):
    link = _get_inline_check_link(inline_query.query)
    if not link:
        return await inline_query.answer([_inline_help_result()], cache_time=1, is_personal=True)

    result = await build_scam_check_result(repo_users, app, app_scam_db_helper, link)
    if not result:
        return await inline_query.answer([_inline_help_result()], cache_time=1, is_personal=True)

    text = result.get('error') or result['text']
    title = result.get('title') or 'Проверить пользователя'
    description = result.get('description') or 'Результат проверки скам-базы'
    photo_file_id = None
    if not result.get('error'):
        staff_profile = result.get('staff_profile')
        if staff_profile and staff_profile.get('photo_file_id'):
            photo_file_id = staff_profile['photo_file_id']
        elif result.get('obj_path'):
            photo_file_id = result['obj_path']

    result_version = hashlib.sha256(
        f'{result.get("scam_id", link)}:{photo_file_id or "text"}:{text}'.encode()
    ).hexdigest()[:12]
    result_id = f'scam-check-{result_version}'

    if photo_file_id:
        inline_result = InlineQueryResultCachedPhoto(
            id=result_id,
            photo_file_id=photo_file_id,
            title=title,
            description=description[:120],
            caption=text,
            parse_mode='HTML',
        )
        return await inline_query.answer([inline_result], cache_time=0, is_personal=True)

    article = InlineQueryResultArticle(
        id=result_id,
        title=title,
        description=description[:120],
        input_message_content=InputTextMessageContent(
            message_text=text,
            parse_mode='HTML',
        ),
    )

    await inline_query.answer([article], cache_time=0, is_personal=True)


@router.message(F.text.regexp(trg.auto_scam, mode='fullmatch'))
async def auto_add_scam(msg: Message, bot: Bot, repo_users: RequestsRepoUser, app: Client):

    adminlist = await repo_users.get_scamdb_admins()
    if adminlist:
        adminlist = [u['user_id'] for u in adminlist]
    
    if msg.from_user.id not in SCAM_OWNERS:
        if msg.from_user.id not in adminlist:
            return
    
    if not any([i for i in SCAM_WORDS if i in msg.text.lower()]):
        return
    if msg.chat.id not in SYNDICATE_CHATS:
        return
    
    link = func.link_getter(msg.text)
    reason = ' '.join(msg.text.splitlines()[1:])
    if not link and msg.reply_to_message:
        link = msg.reply_to_message.from_user.id

    # Check if id exist and get entity info
    user_data = await func.get_user(repo_users, app, link)

    if user_data is None:
        return await msg.answer(tricks['addions']['username_not_found_auto'].format(link=link), disable_web_page_preview=True)

    scam_id = user_data['id']
    scam_name = user_data['full_name']
    target_mention = func.entity_create_consider_username(user_data)

    admin = msg.from_user
    is_scam = await repo_users.check_scam(scam_id)
    
    if msg.reply_to_message and msg.reply_to_message:
        proofs = f'<a href="{msg.reply_to_message.get_url(include_thread_id=True)}">Cсылка</a>'
    else:
        proofs = tricks['addions']['proofs_empty']
    
    if 'https://t.me/c/' in reason:
        proof = re.search(r'(https://t\.me/c/[\w\d]+/[\w\d]+(|/[\w\d]+))', reason)
        if proof:
            proofs = f'<a href="{proof.group(0)}">Cсылка</a>'
            reason = reason.replace(proof.group(0), '')
    
    if is_scam:
        admin = await repo_users.get_user(is_scam['admin'])
        admin_mention = func.entity_create(admin['id'], admin['full_name'])
        text = tricks['addions']['auto_scam_exists'].format(
            target_mention=target_mention,
            reason=is_scam["reason"],
            proofs=is_scam["proofs"],
            admin_mention=admin_mention
        )
    else:
        admin = msg.from_user
        admin_mention = func.entity_create(admin.id, admin.full_name)
        text = tricks['addions']['auto_scam_added'].format(
            target_mention=target_mention,
            reason=reason,
            proofs=proofs,
            admin_mention=admin_mention
        )
        await repo_users.add_scam_report(scam_id, reason, admin.id, proofs)
        await _log_admin_action(
            repo_users,
            msg,
            'auto_scam',
            target_id=scam_id,
            target_name=scam_name,
            details=f'Авто-внос\nПричина: {reason}\nПруфы: {proofs}'
        )
        await repo_users.update_admin_score(admin.id, 1, '+')
        await repo_users.add_data_scammer_stats(admin.id)
    
    await asyncio.sleep(1)
    await msg.answer(text, disable_web_page_preview=True)


@router.message(F.text.regexp(trg.add_admin, mode='fullmatch'))
async def add_admin(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
    bot_reserve: Bot,
):
    
    if msg.from_user.id not in SCAM_OWNERS:
        return

    admin = msg.from_user
    admin_mention = func.entity_create(admin.id, admin.full_name)

    link = func.link_getter(msg.text)
    if not link and msg.reply_to_message:
        link = msg.reply_to_message.from_user.id

    if not link:
        return await msg.answer(tricks['addions']['username_not_found'].format(link=link), disable_web_page_preview=True)

    target = await repo_users.get_user(link)

    if target:
        target_mention = func.entity_create(target['id'], target['full_name'])
        scam_id = target['id']
        scam_name = target['full_name']
    elif not target and not str(link).isdigit():
        return await msg.answer(tricks['addions']['username_not_found'].format(link=link), disable_web_page_preview=True)
    else:
        target_mention = func.entity_create(link, link)
        scam_id = link
        scam_name = link
        await repo_users.add_data_user(scam_id, scam_name)

    if '+' == msg.text[0]:
        text = tricks['addions']['admin_added'].format(mention=target_mention)
        await repo_users.add_scamdb_admin(scam_id)
        await _log_admin_action(
            repo_users,
            msg,
            'add_scamdb_admin',
            target_id=scam_id,
            target_name=scam_name,
            details='Назначение админа скам-базы'
        )
    else:
        text = tricks['addions']['admin_removed'].format(mention=target_mention)
        await repo_users.del_scamdb_admin(scam_id)
        await _log_admin_action(
            repo_users,
            msg,
            'remove_scamdb_admin',
            target_id=scam_id,
            target_name=scam_name,
            details='Снятие админа скам-базы'
        )

    await refresh_admin_chat_members(app)

    await func.send_admin_command_log(
        bot_reserve,
        COMMAND_LOG_CHAT_ID,
        admin_mention,
        '+админ' if msg.text[0] == '+' else '-админ',
        target_mention,
    )

    await msg.answer(text, disable_web_page_preview=True)


@router.message(F.text.regexp(trg.admin_list, mode='fullmatch'))
async def admin_list(msg: Message, bot: Bot, repo_users: RequestsRepoUser, app: Client):
    
    adminlist = await repo_users.get_scamdb_admins()
    if adminlist:
        adminlist = [u['user_id'] for u in adminlist]
    
    if msg.from_user.id not in SCAM_OWNERS:
        if msg.from_user.id not in adminlist:
            return

    adminlist = await repo_users.get_scamdb_admins()
    adminlist_text = await func.get_scamdb_admin_list(adminlist)

    text = tricks['addions']['admin_list_title'].format(adminlist=adminlist_text)

    await msg.answer(text, disable_web_page_preview=True)


@router.message(F.text.regexp(trg.chat_scammers_pars, mode='fullmatch'))
async def chat_scammers_pars(msg: Message, bot: Bot, app_scam_db_helper: Client, repo_users: RequestsRepoUser):
    
    adminlist = await repo_users.get_scamdb_admins()
    if adminlist:
        adminlist = [u['user_id'] for u in adminlist]
    
    if msg.from_user.id not in SCAM_OWNERS:
        if msg.from_user.id not in adminlist:
            return
    
    from core.utils.command_syntax import PARSER_USAGE, usage_message
    from pyrogram.errors import InviteHashExpired, InviteHashInvalid, UsernameInvalid, UsernameNotOccupied, PhoneNotOccupied, PeerIdInvalid
    command = trg.chat_scammers_pars.fullmatch(msg.text or '')
    if not command or int(command['limit'] or 5000) > 1000000:
        return await msg.answer(usage_message(PARSER_USAGE), disable_web_page_preview=True)
    msg_limit = int(command['limit'] or 5000)
    chat_link = command['chat_link']
    status_text = '🔍 Подключаюсь к чату…'
    msg_obj = await msg.answer(status_text, disable_web_page_preview=True)

    async def update_status(text=None, note=None):
        nonlocal status_text
        if text is not None:
            status_text = text
        rendered = status_text
        if note:
            rendered += f'\n\n<blockquote>{note}</blockquote>'
        for attempt in range(4):
            try:
                await msg_obj.edit_text(rendered, disable_web_page_preview=True)
                return
            except TelegramRetryAfter as error:
                if attempt == 3:
                    logging.warning('Parser status update rate limited after retries')
                    return
                await asyncio.sleep(error.retry_after)
            except TelegramBadRequest as error:
                if 'message is not modified' in error.message.lower():
                    return
                raise

    async def wait_for_flood(error):
        seconds = max(1, int(error.value))
        minutes, rest = divmod(seconds, 60)
        duration = f'{minutes} мин {rest} сек' if minutes else f'{seconds} сек'
        await update_status(note=f'⏳ <b>FloodWait</b> — ожидание {duration}.\nПарсинг продолжится автоматически.')
        await asyncio.sleep(seconds)
        await update_status(note='▶️ Ожидание завершено. Продолжаю парсинг…')

    async def request(call):
        for attempt in range(4):
            try:
                return await call()
            except FloodWait as error:
                if attempt == 3:
                    raise
                await wait_for_flood(error)

    async def members():
        # A failed generator must be recreated; duplicate members are removed below.
        for attempt in range(4):
            try:
                async for member in app_scam_db_helper.get_chat_members(chat.id):
                    yield member
                return
            except FloodWait as error:
                if attempt == 3:
                    raise
                await wait_for_flood(error)

    joined = False
    try:
        chat = await request(lambda: app_scam_db_helper.get_chat(chat_link))
        notifications = getattr(app_scam_db_helper, 'join_notifications', None)
        if notifications:
            notifications.remember_command(chat, command=msg.text, chat_link=chat_link)
        try:
            await request(lambda: app_scam_db_helper.join_chat(chat_link))
        except InviteRequestSent:
            notifications = getattr(app_scam_db_helper, 'join_notifications', None)
            if notifications:
                notifications.track_request(chat, command=msg.text, chat_link=chat_link)
            await update_status(
                '⏳ Заявка на вступление отправлена.',
                note='Аккаунт-помощник ожидает одобрения администратора чата. После одобрения повторите команду.')
            return
        except UserAlreadyParticipant:
            pass
        joined = True
        await asyncio.sleep(2)
        chat = await request(lambda: app_scam_db_helper.get_chat(chat_link))
        title = html.quote(chat.title or str(chat.id))
        # Same link priority as tg-godmode's .счаты: username, invite, internal link.
        username = getattr(chat, 'username', None)
        invite_link = getattr(chat, 'invite_link', None)
        link = (f'https://t.me/{username}' if username else invite_link or (
            f'https://t.me/c/{str(chat.id)[4:]}' if str(chat.id).startswith('-100') else None))
        if link:
            title = f'<a href="{html.quote(link)}">{title}</a>'
        status_text = f'🔍 Парсю участников чата «{title}»…'
        scammers_list = {}
        source = 'участники группы'
        # can_view_participants may expose only admins/self in a hidden list.
        members_unavailable = bool(chat.is_members_hidden)
        if members_unavailable:
            own_member = await request(lambda: app_scam_db_helper.get_chat_member(chat.id, 'me'))
            members_unavailable = own_member.status not in (
                enums.ChatMemberStatus.OWNER, enums.ChatMemberStatus.ADMINISTRATOR)
        if not members_unavailable:
            try:
                async for member in members():
                    if member.user:
                        user_id = str(member.user.id)
                        if user_id not in scammers_list:
                            scammers_list[user_id] = None

            except (ChatAdminRequired, ChannelPrivate):
                scammers_list.clear()
                members_unavailable = True

        if members_unavailable:
            source = f'авторы сообщений, лимит {msg_limit} сообщений'
            num, offset_id = 0, 0
            status_text = f'🔍 Парсю сообщения чата «{title}»…\nУчастники недоступны. Прочитано: 0 / {msg_limit}'
            next_progress = 25
            attempts = 0
            while num < msg_limit:
                try:
                    kwargs = {'limit': msg_limit - num}
                    if offset_id:
                        kwargs['offset_id'] = offset_id
                    async for message in app_scam_db_helper.get_chat_history(chat.id, **kwargs):
                        num += 1
                        offset_id = message.id
                        if next_progress <= 75 and num * 100 >= msg_limit * next_progress:
                            await update_status(f'🔍 Парсю сообщения чата «{title}»…\nПрочитано: {num} / {msg_limit} ({next_progress}%)')
                            next_progress += 25
                        if message.service or not message.from_user:
                            continue
                        scammers_list[str(message.from_user.id)] = None
                    break
                except FloodWait as error:
                    attempts += 1
                    if attempts > 3:
                        raise
                    await wait_for_flood(error)
        else:
            total = len(scammers_list)
            status_text = f'🔍 Проверяю активность участников чата «{title}»…\nПроверено: 0 / {total}'
            next_progress = 25
            for index, user_id in enumerate(list(scammers_list), 1):
                count = await request(lambda: app_scam_db_helper.search_messages_count(chat.id, from_user=int(user_id)))
                if count <= 1:
                    del scammers_list[user_id]
                if next_progress <= 75 and index * 100 >= total * next_progress:
                    await update_status(f'🔍 Проверяю активность участников чата «{title}»…\nПроверено: {index} / {total} ({next_progress}%)')
                    next_progress += 25

        if sum(len(uid) for uid in scammers_list) >= 3500:
            text = tricks['addions']['pars_file_caption'].format(title=title, source=source)
            file = BufferedInputFile(
                ('\n'.join(scammers_list) + f'\nВсего: {len(scammers_list)}').encode('utf-8'),
                filename=f'{chat.id}.txt')
            await msg.answer_document(file, caption=text)
            await update_status(f'✅ Парсинг чата «{title}» завершён.\nНайдено: {len(scammers_list)}. Список отправлен файлом.')
        else:
            text = tricks['addions']['pars_text_caption'].format(
                title=title, source=source, scammers='\n'.join(scammers_list), total=len(scammers_list))
            await update_status(text)
    except Exception as error:
        logging.exception('Chat parsing failed (%s)', type(error).__name__)
        if isinstance(error, FloodWait):
            detail = f'Лимит Telegram повторился несколько раз. Повторите команду через {max(1, int(error.value))} сек.'
        elif isinstance(error, (ChatAdminRequired, ChannelPrivate)):
            detail = 'Нет доступа к чату или его истории. Проверьте права аккаунта и ссылку.'
        elif isinstance(error, (InviteHashExpired, InviteHashInvalid, UsernameInvalid, UsernameNotOccupied, PhoneNotOccupied, PeerIdInvalid)):
            detail = ('Telegram не распознал чат: ссылка неверна, приглашение отозвано или истекло. '
                      'Проверьте ссылку и повторите команду.\n\n'
                      '<code>' + html.quote(PARSER_USAGE) + '</code>')
        elif isinstance(error, TimeoutError):
            detail = 'Telegram не ответил вовремя. Повторите команду позже.'
        else:
            detail = f'Не удалось завершить парсинг. Тип ошибки: <code>{html.quote(type(error).__name__)}</code>.'
        await update_status(note=f'❌ <b>Парсинг остановлен</b>\n{detail}')
    finally:
        if joined:
            try:
                await app_scam_db_helper.leave_chat(chat.id, delete=True)
            except Exception as error:
                logging.warning('Parser chat cleanup failed: %s', type(error).__name__)
                await update_status(note='⚠️ Не удалось выйти из чата после парсинга. Проверьте аккаунт-помощник.')

@router.message(F.text.regexp(trg.help_cmd, mode='fullmatch'))
async def cmd_help(msg: Message, bot: Bot, repo_users: RequestsRepoUser, app: Client):
    
    await msg.answer(tricks['addions']['cmd_help'], disable_web_page_preview=True)

@router.message(F.text.regexp(trg.addrm_exclusion_user, mode='fullmatch'))
async def addrm_exclusion_user(msg: Message, repo_users: RequestsRepoUser, app: Client):
    
    # Check if admin
    adminlist = await repo_users.get_scamdb_admins()
    if adminlist:
        adminlist = [u['user_id'] for u in adminlist]
    
    if msg.from_user.id not in SCAM_OWNERS:
        if msg.from_user.id not in adminlist:
            return

    admin = msg.from_user

    # Get and check input info
    link = func.link_getter(msg.text)
    admin_mention = func.entity_create(admin.id, admin.full_name)
    if not link and msg.reply_to_message:
        link = msg.reply_to_message.from_user.id

    # Check if id exist and get entity info
    user_data = await func.get_user(repo_users, app, link)

    if user_data is None:
        return await msg.answer(tricks['addions']['username_not_found'].format(link=link), disable_web_page_preview=True)

    scam_id = user_data['id']
    scam_name = user_data['full_name']
    target_mention = func.entity_create_consider_username(user_data)

    exclusion_action = 'delete'
    if msg.text[0] == '+':
        exclusion_action = 'add'
    
    exclusion = await repo_users.get_exclusion_user(scam_id)
    
    if exclusion_action == 'add':
        if exclusion:
            return await msg.answer(
                tricks['addions']['exclusion_user_exists'].format(mention=target_mention),
                disable_web_page_preview=True
            )
        await repo_users.add_exclusion_user(scam_id)
        await _log_admin_action(
            repo_users,
            msg,
            'add_exclusion_user',
            target_id=scam_id,
            target_name=scam_name,
            details='Добавление пользователя в исключения скам-базы'
        )
        text = tricks['addions']['exclusion_user_added'].format(mention=target_mention)
    elif exclusion_action == 'delete':
        if not exclusion:
            return await msg.answer(
                tricks['addions']['exclusion_user_not_exists'].format(mention=target_mention),
                disable_web_page_preview=True
            )
        await repo_users.del_exclusion_user(scam_id)
        await _log_admin_action(
            repo_users,
            msg,
            'remove_exclusion_user',
            target_id=scam_id,
            target_name=scam_name,
            details='Удаление пользователя из исключений скам-базы'
        )
        text = tricks['addions']['exclusion_user_deleted'].format(mention=target_mention)
    
    await msg.answer(text, disable_web_page_preview=True)
