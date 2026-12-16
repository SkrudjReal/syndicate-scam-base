from aiogram import Bot, F, Router, html
from aiogram.types import Message
from aiogram_dialog import DialogManager, StartMode
from core.dialogs.scam_reports_dialog import ScamReportsSG
from pyrogram import Client

from core import func
from core.data import texttriggers as trg
from core.data.tricks.tricks import tricks
from core.settings import settings
from core.utils.db_api.repo_users import RequestsRepoUser

import random
import re
import asyncio
import os
import sys

router = Router()


def _is_staff_allowed(user_id: int) -> bool:
    return user_id in settings.bots.admin_id


def _is_unban_allowed(user_id: int) -> bool:
    return user_id in settings.bots.admin_id or user_id == int(os.getenv('LEGACY_UNBAN_ADMIN') or 0)


async def _resolve_target(msg: Message, repo_users: RequestsRepoUser, app: Client, source_text: str | None):
    link = func.link_getter(source_text or "")
    if not link and msg.reply_to_message:
        link = msg.reply_to_message.from_user.id

    if not link:
        user_id = msg.from_user.id
        user = await repo_users.get_user(user_id)
        if user:
            return user["id"], func.entity_create(user["id"], user["full_name"])
        return user_id, func.entity_create(user_id, msg.from_user.full_name)

    user_data = await func.get_user(repo_users, app, link)
    if user_data is None:
        return None, None

    user = await repo_users.get_user(user_data["id"])
    if user:
        return user["id"], func.entity_create(user["id"], user["full_name"])

    if str(link).isdigit():
        await repo_users.add_data_user(int(link), str(link))
        return int(link), func.entity_create(int(link), str(link))

    return None, None


@router.message(F.text.regexp(trg.set_staff_avatar, mode="fullmatch"))
@router.message(F.caption.regexp(trg.set_staff_avatar, mode="fullmatch"))
async def set_staff_avatar(msg: Message, bot: Bot, repo_users: RequestsRepoUser, app: Client):
    if not _is_staff_allowed(msg.from_user.id):
        return await msg.answer(tricks["admin_staffs"]["no_access"])

    source_text = msg.text or msg.caption or ""
    target_id, target_mention = await _resolve_target(msg, repo_users, app, source_text)
    if target_id is None:
        link = func.link_getter(source_text) or ""
        return await msg.answer(tricks["partnerships"]["username_not_found"].format(link=link))

    photo = None
    if msg.photo:
        photo = msg.photo[-1]
    elif msg.reply_to_message and msg.reply_to_message.photo:
        photo = msg.reply_to_message.photo[-1]

    if photo is None:
        return await msg.answer(tricks["admin_staffs"]["avatar_need_photo"])

    await repo_users.set_admin_staff_photo(target_id, photo.file_id)
    await msg.answer(
        tricks["admin_staffs"]["avatar_saved"].format(
            target_mention=target_mention,
            target_id=target_id,
        )
    )


@router.message(F.text.regexp(trg.set_staff_text, mode="fullmatch"))
async def set_staff_text(msg: Message, bot: Bot, repo_users: RequestsRepoUser, app: Client):
    if not _is_staff_allowed(msg.from_user.id):
        return await msg.answer(tricks["admin_staffs"]["no_access"])

    source_text = msg.text or ""
    target_id, target_mention = await _resolve_target(msg, repo_users, app, source_text.splitlines()[0])
    if target_id is None:
        link = func.link_getter(source_text) or ""
        return await msg.answer(tricks["partnerships"]["username_not_found"].format(link=link))

    # Use html_text to preserve entities (including premium/custom emoji as <tg-emoji ...>).
    source_html = msg.html_text or msg.text or ""
    custom_text = "\n".join(source_html.splitlines()[1:]).strip()
    if not custom_text:
        return await msg.answer(tricks["admin_staffs"]["text_need_body"])

    await repo_users.set_admin_staff_text(target_id, custom_text)
    await msg.answer(
        tricks["admin_staffs"]["text_saved"].format(
            target_mention=target_mention,
            target_id=target_id,
        )
    )


@router.message(F.text.regexp(trg.remove_staff_avatar, mode="fullmatch"))
async def remove_staff_avatar(msg: Message, bot: Bot, repo_users: RequestsRepoUser, app: Client):
    if not _is_staff_allowed(msg.from_user.id):
        return await msg.answer(tricks["admin_staffs"]["no_access"])

    source_text = msg.text or ""
    target_id, target_mention = await _resolve_target(msg, repo_users, app, source_text)
    if target_id is None:
        link = func.link_getter(source_text) or ""
        return await msg.answer(tricks["partnerships"]["username_not_found"].format(link=link))

    staff = await repo_users.get_admin_staff(target_id)
    if not staff or not staff.get("photo_file_id"):
        return await msg.answer(tricks["admin_staffs"]["avatar_not_set"].format(target_mention=target_mention))

    await repo_users.clear_admin_staff_photo(target_id)
    await msg.answer(tricks["admin_staffs"]["avatar_removed"].format(target_mention=target_mention))


@router.message(F.text.regexp(trg.remove_staff_text, mode="fullmatch"))
async def remove_staff_text(msg: Message, bot: Bot, repo_users: RequestsRepoUser, app: Client):
    if not _is_staff_allowed(msg.from_user.id):
        return await msg.answer(tricks["admin_staffs"]["no_access"])

    source_text = msg.text or ""
    target_id, target_mention = await _resolve_target(msg, repo_users, app, source_text)
    if target_id is None:
        link = func.link_getter(source_text) or ""
        return await msg.answer(tricks["partnerships"]["username_not_found"].format(link=link))

    staff = await repo_users.get_admin_staff(target_id)
    if not staff or not staff.get("custom_text"):
        return await msg.answer(tricks["admin_staffs"]["text_not_set"].format(target_mention=target_mention))

    await repo_users.clear_admin_staff_text(target_id)
    await msg.answer(tricks["admin_staffs"]["text_removed"].format(target_mention=target_mention))


@router.message(
    F.text.regexp(
        r'^[.!/]?анбан\s+(@[A-Za-z0-9_]{4,32}|\d{1,20})$',
        flags=re.IGNORECASE,
        mode='fullmatch',
    )
)
async def unban_user(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
):
    if not msg.from_user or not _is_unban_allowed(msg.from_user.id):
        return

    if str(getattr(msg.chat.type, 'value', msg.chat.type)).lower() not in {
        'group',
        'supergroup',
    }:
        return await msg.answer('❌ Команду нужно использовать в группе или супергруппе.')

    raw_target = msg.text.split(maxsplit=1)[1].strip()
    target_link = raw_target[1:] if raw_target.startswith('@') else raw_target
    target_link = int(target_link) if target_link.isdigit() else target_link

    target = await func.get_user(repo_users, app, target_link)
    if not target or target.get('id', 0) <= 0:
        return await msg.answer(f'❌ Пользователь {raw_target} не найден.')

    target_id = int(target['id'])
    target_name = target.get('full_name') or raw_target
    target_mention = func.entity_create(target_id, target_name)

    try:
        await bot.unban_chat_member(
            chat_id=msg.chat.id,
            user_id=target_id,
            only_if_banned=True,
        )
    except Exception:
        return await msg.answer(
            '❌ Не удалось разбанить пользователя. '
            'Проверьте, что бот является администратором с правом блокировки пользователей.'
        )

    await msg.answer(
        f'✅ Пользователь {target_mention} разблокирован в этом чате. '
        'Теперь он может снова войти.'
    )


@router.message(
    F.text.regexp(
        r'^\.линк$',
        flags=re.IGNORECASE,
        mode='fullmatch',
    )
)
async def get_chat_link(msg: Message, bot: Bot):
    if not msg.from_user or not _is_unban_allowed(msg.from_user.id):
        return

    if str(getattr(msg.chat.type, 'value', msg.chat.type)).lower() not in {
        'group',
        'supergroup',
    }:
        return await msg.answer('❌ Команду нужно использовать в группе или супергруппе.')

    try:
        chat = await bot.get_chat(msg.chat.id)
        if chat.username:
            link = 'https://t.me/' + chat.username.lstrip('@')
        else:
            try:
                link = await bot.export_chat_invite_link(msg.chat.id)
            except Exception:
                invite = await bot.create_chat_invite_link(msg.chat.id)
                link = invite.invite_link
    except Exception:
        return await msg.answer(
            '❌ Не удалось получить ссылку. Проверьте, что бот является '
            'администратором с правом приглашения пользователей.'
        )

    await msg.reply(
        f'🔗 <b>Ссылка на чат:</b>\n<code>{html.quote(link)}</code>',
        disable_web_page_preview=True,
    )


@router.message(
    F.text.regexp(
        r'^\.апрув\s+@[A-Za-z0-9_]{4,32}$',
        flags=re.IGNORECASE,
        mode='fullmatch',
    )
)
async def approve_join_request(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
):
    if not msg.from_user or not _is_unban_allowed(msg.from_user.id):
        return

    if str(getattr(msg.chat.type, 'value', msg.chat.type)).lower() not in {
        'group',
        'supergroup',
    }:
        return await msg.answer('❌ Команду нужно использовать в группе или супергруппе.')

    raw_target = msg.text.split(maxsplit=1)[1].strip()
    target_link = raw_target[1:]
    target_link = int(target_link) if target_link.isdigit() else target_link
    target = await func.get_user(repo_users, app, target_link)
    if not target or target.get('id', 0) <= 0:
        return await msg.answer(f'❌ Пользователь {raw_target} не найден.')

    target_id = int(target['id'])
    target_name = target.get('full_name') or raw_target
    target_mention = func.entity_create(target_id, target_name)

    try:
        await bot.approve_chat_join_request(
            chat_id=msg.chat.id,
            user_id=target_id,
        )
    except Exception:
        return await msg.answer(
            f'❌ Не удалось одобрить заявку {target_mention}. '
            'Проверьте, что пользователь действительно отправил заявку, '
            'а бот является администратором с правом приглашения пользователей.'
        )

    await msg.answer(f'✅ Заявка пользователя {target_mention} одобрена.')


@router.message(F.text.lower().regexp(r"^мику хатсуне$", mode="fullmatch"))
async def miku_hatsune_quote(msg: Message):
    mention = func.entity_create(msg.from_user.id, msg.from_user.full_name)
    text = random.choice(tricks["admin_staffs"]["miku_quotes"]).format(mention=mention)
    await msg.answer(text)


@router.message(F.text.regexp(trg.scam_reports_list_cmd, mode="fullmatch"))
async def scam_reports_list_cmd(
    msg: Message,
    repo_users: RequestsRepoUser,
    dialog_manager: DialogManager,
):
    if await func.is_scam_admin(repo_users, msg.from_user.id):
        await dialog_manager.start(ScamReportsSG.LIST, mode=StartMode.RESET_STACK)


@router.message((F.text == '.сдел') & F.reply_to_message & (F.from_user.id.in_(settings.bots.admin_id)))
async def delete_msg(msg: Message):
    await msg.delete()
    await msg.reply_to_message.delete()


@router.message(
    F.text.regexp(r'^\.спин$', flags=re.IGNORECASE, mode='fullmatch')
    & F.reply_to_message
)
async def pin_replied_message(msg: Message):
    if not _is_staff_allowed(msg.from_user.id):
        return

    try:
        await msg.reply_to_message.pin(disable_notification=True)
    except Exception:
        return await msg.answer('❌ Не удалось закрепить сообщение.')


@router.message(
    F.text.regexp(r'^\.текст(?:\s|$)', flags=re.IGNORECASE)
)
async def send_text_as_bot(msg: Message, bot: Bot):
    if not _is_staff_allowed(msg.from_user.id):
        return

    text = (msg.html_text or msg.text or '')[len('.текст'):].lstrip()
    if not text:
        return await msg.answer('❌ После команды укажите текст.')

    await bot.send_message(
        chat_id=msg.chat.id,
        text=text,
        message_thread_id=msg.message_thread_id,
    )


@router.message(
    F.text.regexp(r'^\.пересыл\s+@[A-Za-z0-9_]{4,32}$', flags=re.IGNORECASE, mode='fullmatch')
)
async def resend_bot_message(
    msg: Message,
    repo_users: RequestsRepoUser,
    app: Client,
):
    if not _is_staff_allowed(msg.from_user.id):
        return

    reply = msg.reply_to_message
    if not reply or not reply.from_user:
        return await msg.answer('Команду нужно отправить ответом на сообщение.')

    username = msg.text.split(maxsplit=1)[1].lstrip('@')
    user_data = await func.get_user(repo_users, app, username) if app else None
    if not user_data or user_data['id'] <= 0:
        return await msg.answer(f'Пользователь @{username} не найден.')

    try:
        await reply.copy_to(user_data['id'])
    except Exception:
        return await msg.answer(f'Не удалось отправить сообщение пользователю @{username}.')

    await msg.answer(f'✅ Сообщение отправлено пользователю @{username}.')


@router.message(F.text.lower() == '!рестарт')
async def restart_bot(msg: Message):
    if not _is_staff_allowed(msg.from_user.id):
        return

    await msg.answer('♻️ Перезапускаю бота...')
    await asyncio.sleep(0.5)
    os.execv(sys.executable, [sys.executable, *sys.argv])
