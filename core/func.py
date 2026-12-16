from aiogram.types import Message, BufferedInputFile, InputMediaPhoto, InputMediaVideo
from aiogram import html
from aiogram import Bot
from aiogram.exceptions import TelegramNetworkError

from pyrogram import Client, enums
from pyrogram.errors import FloodWait

from typing import List
from datetime import datetime

from core.utils.db_api.repo_users import RequestsRepoUser
from core.data.texttriggers import deep_links
from core.settings import (
    GLOBAN_GIVE_CHAT,
    SYNDIBASE_PROOFS_CHAT_USERNAME,
    IMGs,
    SCAM_OWNERS,
    SYNDICATE_CHATS,
    SYNDICATE_ADMINS_CHAT,
    ADMIN_CHAT,
    moscow_tz,
)


import secrets
import string
import re
import random
import asyncio
import logging


logger = logging.getLogger('syndicate')


def entity_create_full_name(id: int, fname: str, lname: str=None, entity: str=deep_links['mention']) -> str:
    full_name = f'{fname} {lname}' if lname else fname
    return f'<a href="{entity}{id}">{full_name}</a>'


async def is_scam_admin(repo_users: RequestsRepoUser, user_id: int) -> bool:
    """Проверяет что юзер — владелец скам базы или админ скам базы."""
    if user_id in SCAM_OWNERS:
        return True
    adminlist = await repo_users.get_scamdb_admins()
    if not adminlist:
        return False
    return user_id in [u['user_id'] for u in adminlist]

def link_getter(text: str) -> str | int | bool:
    expression = r'((http(|s)://t\.me/|@)[\w\d]{4,32}|tg://openmessage\?user_id=\d{6,14})'
    result = re.search(expression, text)
    if result:
        result = result[0].replace('https://t.me/', '').replace('tg://openmessage?user_id=', '').strip('@').replace('http://t.me/', '')
        if result.isdigit():
            return int(result)
        else:
            return str(result)
    else:
        return None

def entity_create(id: int | str, name: str, entity: str=deep_links['mention']) -> str:
    if isinstance(id, int) and id < 0:
        # It's a channel or group
        if str(id).startswith("-100"):
            chat_id = str(id)[4:]
            return f'<a href="https://t.me/c/{chat_id}/1">{str(name).replace("<", "").replace(">", "")}</a>'
        return f'<a href="https://t.me/{id}">{str(name).replace("<", "").replace(">", "")}</a>'
    return f'<a href="{entity}{id}">{str(name).replace("<", "").replace(">", "")}</a>'

def entity_create_consider_username(user: dict = None, user_id: int = None, name: str = None, username: str = None) -> str:
    if user:
        if user['username']:
            mention = entity_create(user['username'], user['full_name'], deep_links['link'])
        else:
            mention = entity_create(user['id'], user['full_name'])
        return mention
    elif user_id and name:
        if username:
            mention = entity_create(username, name, deep_links['link'])
        else:
            mention = entity_create(user_id, name)
        return mention
    else:
        raise SyntaxError('No provided any data')

async def get_scamlist(scamlist: List[dict], repo: dict):
    
    if not scamlist:
        return 'Здесь пусто...'
    
    text = []
    
    for num, string in enumerate(scamlist, 1):
        entity = entity_create(string['id'], html.quote(string['full_name'] if string['full_name'] else string['id']))
        admin = await repo.get_user(string['admin'])
        admin_entity = entity_create(admin['id'], html.quote(admin['full_name']))
        text.append(
            f'{num}. {entity} - {string["reason"]} | внес(ла) {admin_entity}'
        )
    
    return '\n'.join(text)


async def get_scamdb_admin_list(admins: List[dict]):
    
    if not admins:
        return 'Здесь пусто...'
    
    text = []
    
    for num, string in enumerate(admins, 1):
        entity = entity_create(string['id'], html.quote(string['full_name']))
        text.append(
            f'{num}. {entity} - внес(ла) {string["score"]}'
        )
    
    return '\n'.join(text)

async def get_user(repo: RequestsRepoUser, app: Client, user_link: str | int, channel: bool = False) -> dict | None:
    # Commands and inline checks may pass either a username or its public URL.
    if isinstance(user_link, str):
        user_link = link_getter(user_link) or user_link.strip()
        if str(user_link).lstrip('-').isdigit():
            user_link = int(user_link)
    if not user_link:
        return None
    user = await repo.get_user(user_link)
    user_find = {}
    
    if not user:
        if isinstance(user_link, str) or (isinstance(user_link, int) and user_link < 0):
            try:
                # Try getting as user first if it's not obviously a channel ID
                if isinstance(user_link, int) and user_link < 0:
                     raise Exception("Obviously a channel")
                user = await app.get_users(user_link)
                entity_type = 'user'
                full_name = user.first_name + (f" {user.last_name}" if user.last_name else '')
                username = user.username
                entity_id = user.id
            except:
                try:
                    chat = await app.get_chat(user_link)
                    if chat:
                        entity_type = 'channel' if chat.type in [enums.ChatType.CHANNEL, enums.ChatType.SUPERGROUP] else 'user'
                        full_name = chat.title if chat.title else (chat.first_name + (f" {chat.last_name}" if chat.last_name else ''))
                        username = chat.username
                        entity_id = chat.id
                    else:
                        return None
                except:
                    return None
            
            await repo.add_data_user(
                entity_id,
                full_name,
                username
            )
            user_find = {
                'id': entity_id,
                'full_name': full_name,
                'username': username,
                'type': entity_type
            }
        else:
            # If it's a positive integer ID and not in DB, we can't do much without app.get_users
            # But get_users(int) works if the bot has seen the user.
            try:
                user = await app.get_users(user_link)
                full_name = user.first_name + (f" {user.last_name}" if user.last_name else '')
                await repo.add_data_user(user.id, full_name, user.username)
                user_find = {
                    'id': user.id,
                    'full_name': full_name,
                    'username': user.username,
                    'type': 'user'
                }
            except:
                user_find = {
                    'id': user_link,
                    'full_name': str(user_link),
                    'username': None,
                    'type': 'user'
                }
    else:
        # Detect type by ID if not stored
        entity_type = 'user'
        if isinstance(user['id'], int) and user['id'] < 0:
            entity_type = 'channel'
            
        user_find = {
            'id': user['id'],
            'full_name': user['full_name'],
            'username': user['username'],
            'type': entity_type
        }
    return user_find


async def send_photo(
    msg: Message,
    img_path: str,
    img_class_variable: object,
    msg_text: str,
    img_attr_name: str | None = None
):
    try:
        if not img_class_variable:
            with open(img_path, 'rb') as img:
                result = await msg.answer_photo(
                    BufferedInputFile(
                        img.read(),
                        filename=img_path
                    ),
                    caption=msg_text
                )
                file_id = result.photo[-1].file_id
                if img_attr_name:
                    setattr(IMGs, img_attr_name, file_id)
                return file_id
        else:
            await msg.answer_photo(
                img_class_variable,
                caption=msg_text
            )
            return img_class_variable
    except TelegramNetworkError:
        await msg.answer(msg_text, disable_web_page_preview=True)
        return None

async def get_admin_chat_member_ids(app: Client | None = None) -> set[int] | None:
    if app:
        try:
            member_ids = {
                member.user.id
                async for member in app.get_chat_members(ADMIN_CHAT)
                if member.user
            }
            if member_ids:
                return member_ids
        except Exception:
            pass

    cached_member_ids = SYNDICATE_ADMINS_CHAT.get('admins', [])
    return set(cached_member_ids) if cached_member_ids else None

async def tracked_chats_block(bot: Bot | None = None, app: Client | None = None) -> str:
    chat_mentions = []

    for chat_id in SYNDICATE_CHATS:
        chat = None

        # Prefer aiogram's ChatFullInfo; a user session is not needed for links.
        if bot:
            try:
                chat = await bot.get_chat(chat_id)
            except Exception:
                pass

        if chat is None and app:
            try:
                chat = await app.get_chat(chat_id)
            except Exception:
                pass

        title = (
            getattr(chat, 'title', None)
            or (f'@{chat.username}' if getattr(chat, 'username', None) else None)
            or str(chat_id)
        )
        username = getattr(chat, 'username', None)
        invite_link = getattr(chat, 'invite_link', None)
        link = (f'https://t.me/{username}' if username else invite_link or (
            f'https://t.me/c/{str(chat_id)[4:]}' if str(chat_id).startswith('-100')
            else f'tg://openmessage?chat_id={chat_id}'))
        mention = f'<a href="{html.quote(link)}">{html.quote(title)}</a>'
        chat_mentions.append(f'• {mention}')

    return (
        '\n<b>📡 Отслеживаемые чаты:</b>\n'
        '<blockquote expandable>\n'
        + '\n'.join(chat_mentions)
        + '\n</blockquote>'
    )

async def admin_stats_text(
    stats: List[dict],
    title: str,
    bot: Bot | None = None,
    app: Client | None = None,
    member_ids: set[int] | None = None,
) -> str:
    """Build one Telegram-safe statistics caption."""
    text = f'<b>📊 {title}</b>\n\n<blockquote>'
    message_limit = 4096
    stats_closing = '</blockquote>\n'
    tracked_chats = await tracked_chats_block(bot=bot, app=app)
    closing = stats_closing + tracked_chats

    shown = 0
    for item in stats:
        if member_ids is not None and item['user_id'] not in member_ids:
            continue
        if not any(item.get(key, 0) for key in ('msg_count', 'add_scammers_count', 'ban_count', 'mute_count')):
            continue
        mention = (
            f'<a href="tg://openmessage?user_id={item["user_id"]}">'
            f'{html.quote(item["full_name"])}</a>'
        )
        line = (
            f'{shown + 1}. {mention} {item["msg_count"]} смс / '
            f'{item["add_scammers_count"]} внес(ла) / '
            f'{item.get("ban_count", 0)} банов / {item.get("mute_count", 0)} мутов ⏎\n'
        )
        if len(text) + len(line) + len(closing) > message_limit:
            break
        shown += 1
        text += line

    if shown == 0:
        text += 'Здесь пусто...'

    return text + closing

async def daily_report_get(
    repo,
    bot,
    msg,
    days: int | None = None,
    app_scam_db_helper: Client | None = None,
):
    thread = msg.message_thread_id or None
    if not days:
        day = datetime.now(moscow_tz).date()
        stats = await repo.get_admin_stats(day)
        return await publish_daily_stats(bot, msg.chat.id, stats, day, app_scam_db_helper, thread)

    stats = await repo.get_admin_stats_period(days)
    member_ids = await get_admin_chat_member_ids(app_scam_db_helper)
    text = await admin_stats_text(
        stats or [], f'Статистика админов за {days} дн.',
        bot=bot, app=app_scam_db_helper, member_ids=member_ids,
    )
    await bot.send_message(msg.chat.id, text, message_thread_id=thread, disable_web_page_preview=True)


async def publish_daily_stats(bot, chat_id, stats, day, app, thread=None):
    from core.service.daily_stats_image import send_daily_report

    stats = stats or []
    formatted_date = day.strftime("%d-%m-%Y")
    member_ids = await get_admin_chat_member_ids(app)
    text = await admin_stats_text(
        stats, f'Статистика админов за день {formatted_date}',
        bot=bot, app=app, member_ids=member_ids,
    )
    await send_daily_report(bot, chat_id, text, stats, formatted_date, member_ids, thread)


async def globan_give_chat(app: Client, globan_chat_scammers: list[int], reason: str):

    text_ban = random.choice(['.', '!', '/', '']) + 'Глобан @{scam_id}\n{reason}'
    
    for user_id in globan_chat_scammers:
        try:
            await app.send_message(
                GLOBAN_GIVE_CHAT,
                text_ban.format(scam_id=user_id, reason=reason),
                disable_web_page_preview=True,
            )
        except FloodWait as e:
            await asyncio.sleep(e.value)
        finally:
            await asyncio.sleep(random.randint(2100, 4000) / 1000)

async def globan_remove_chat(app: Client, globan_chat_scammers: list[int]):

    text_unban = random.choice(['.', '!', '/', '']) + 'Глоразбан @{scam_id}'

    for user_id in globan_chat_scammers:
        try:
            await app.send_message(
                GLOBAN_GIVE_CHAT,
                text_unban.format(scam_id=user_id),
                disable_web_page_preview=True,
            )
        except FloodWait as e:
            await asyncio.sleep(e.value)
        finally:
            await asyncio.sleep(random.randint(2100, 4000) / 1000)

def random_key(length: int = 8) -> str:
    alphabet = string.ascii_letters + string.digits
    return ''.join(secrets.choice(alphabet) for _ in range(length))


def build_message_link(chat_id: int | str, message_id: int) -> str:
    chat = str(chat_id)
    if chat.startswith("-100"):
        return f'https://t.me/c/{chat[4:]}/{message_id}'
    elif not chat.isdigit():
        return f'https://t.me/{chat}/{message_id}'
    return f'https://t.me/c/{chat.lstrip("-")}/{message_id}'


async def send_reserve_proofs(
    msg: Message,
    bot_reserve: Bot | None,
    reserve_chat_id: int,
    scammer_id: int,
    app: Client | None = None,
    source_message: Message | None = None,
) -> str:
    reply = source_message or msg.reply_to_message
    if not bot_reserve or not reserve_chat_id or not reply:
        return 'Нету'

    message_ids = [reply.message_id]

    if reply.media_group_id and app:
        try:
            group = await app.get_media_group(msg.chat.id, reply.message_id)
            message_ids = sorted({m.id for m in group})
        except Exception as e:
            print(e)
            message_ids = [reply.message_id]
    
    if reply.from_user:
        from_entity = entity_create(reply.from_user.id, html.quote(reply.from_user.full_name))
    elif reply.sender_chat:
        from_entity = html.quote(reply.sender_chat.title)
    else:
        from_entity = 'неизвестный отправитель'

    me = await msg.bot.get_me()
    add_text = (
        f'<blockquote>Пруфы выслал(а) {from_entity} - скамер @{scammer_id}\n'
        f'<a href="https://t.me/{me.username}?text=чек%20@{scammer_id}">&gt; Проверить скамера</a></blockquote>'
    )
    
    info_msg = await bot_reserve.copy_messages(
        chat_id=reserve_chat_id,
        from_chat_id=msg.chat.id,
        message_ids=message_ids,
    )
    await asyncio.sleep(0.5)
    info_msg = await bot_reserve.send_message(
        chat_id=reserve_chat_id,
        text=add_text,
        disable_web_page_preview=True,
        reply_to_message_id=info_msg[-1].message_id
    )
    return f'<a href="{build_message_link(SYNDIBASE_PROOFS_CHAT_USERNAME, info_msg.message_id)}">ссылка</a>'


async def send_admin_command_log(
    bot_reserve: Bot | None,
    reserve_chat_id: int,
    admin_mention: str,
    command: str,
    target: str,
) -> None:
    if not bot_reserve or not reserve_chat_id:
        return

    text = (
        f'📝 {admin_mention} использовал команду '
        f'<code>{html.quote(command)}</code> на {target} '
        f'<i>({datetime.now(moscow_tz).strftime("%d.%m.%Y %H:%M:%S")})</i>'
    )

    try:
        await bot_reserve.send_message(
            chat_id=reserve_chat_id,
            text=text,
            disable_web_page_preview=True,
        )
    except Exception:
        logger.exception('Не удалось отправить лог команды %s', command)
