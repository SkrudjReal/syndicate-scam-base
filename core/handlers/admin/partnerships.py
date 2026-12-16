from aiogram import Bot, F, Router
from aiogram.types import Message
from pyrogram import Client

from core import func
from core.data import texttriggers as trg
from core.data.tricks.tricks import tricks
from core.settings import COMMAND_LOG_CHAT_ID, SCAM_OWNERS, SYNDICATE_ADMINS_CHAT, settings
from core.utils.db_api.repo_users import RequestsRepoUser

import re


router = Router()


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


async def _resolve_target(
    msg: Message,
    repo_users: RequestsRepoUser,
    app: Client,
    link: str | int | None,
):
    if not link and msg.reply_to_message:
        link = msg.reply_to_message.from_user.id
    if link is None:
        return None

    user_data = await func.get_user(repo_users, app, link)
    if user_data is None:
        return None

    target = await repo_users.get_user(user_data["id"])
    if target:
        target_mention = func.entity_create(target["id"], target["full_name"])
        user_id = target["id"]
        user_name = target["full_name"]
    elif not str(link).isdigit():
        return None
    else:
        target_mention = func.entity_create(link, link)
        user_id = int(link)
        user_name = str(link)
        await repo_users.add_data_user(user_id, user_name)

    return user_id, target_mention, user_name


async def _is_admin_allowed(repo_users: RequestsRepoUser, user_id: int) -> bool:
    adminlist = await repo_users.get_scamdb_admins()
    if adminlist:
        adminlist = [u["user_id"] for u in adminlist]
    else:
        adminlist = []
    return user_id in SCAM_OWNERS or user_id in adminlist


@router.message(F.text.regexp(trg.add_scam_partnership, mode="fullmatch"))
async def add_scam_partnership(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
    bot_reserve: Bot,
):
    if not await _is_admin_allowed(repo_users, msg.from_user.id):
        return

    reason = " ".join(msg.text.splitlines()[1:])
    link = func.link_getter(msg.text)
    target = await _resolve_target(msg, repo_users, app, link)
    if target is None:
        return await msg.answer(tricks["partnerships"]["username_not_found"].format(link=link))

    target_id, target_mention, target_name = target
    syndicate_admins = SYNDICATE_ADMINS_CHAT.get("admins", [])
    if target_id in syndicate_admins:
        return await msg.answer(tricks["addions"]["protected_chat_member"].format(mention=target_mention))

    is_partner = await repo_users.get_partnership(target_id)
    if is_partner:
        return await msg.answer(
            tricks["addions"]["scam_check_is_partner"].format(target_mention=target_mention)
        )

    if msg.reply_to_message:
        proofs = f'<a href="{msg.reply_to_message.get_url(include_thread_id=True)}">ссылка</a>'
    else:
        proofs = tricks["partnerships"]["proofs_empty"]

    if "https://t.me/c/" in reason:
        proof = re.search(r"(https://t\.me/c/[\w\d]+/[\w\d]+(|/[\w\d]+))", reason)
        if proof:
            proofs = f'<a href="{proof.group(0)}">Cсылка</a>'

    if not reason.strip():
        reason = 'Пользователь был <b>замечен в работе / взаимодействии</b> со скамером'

    existing = await repo_users.get_scam_partnership(target_id)
    await repo_users.add_scam_partnership(target_id, reason, msg.from_user.id, proofs)
    await _log_admin_action(
        repo_users,
        msg,
        'update_scam_partnership' if existing else 'add_scam_partnership',
        target_id=target_id,
        target_name=target_name,
        details=f'Причина: {reason}\nПруфы: {proofs}'
    )
    await func.send_admin_command_log(
        bot_reserve,
        COMMAND_LOG_CHAT_ID,
        func.entity_create(msg.from_user.id, msg.from_user.full_name),
        '+скам сотрудник',
        target_mention,
    )
    try:
        target_user = await repo_users.get_user(target_id)
        target_username = target_user.get('username') if target_user else None
        await repo_users.mark_scam_reports_checked_for_user(target_id, target_username)
    except Exception:
        pass

    admin_mention = func.entity_create(msg.from_user.id, msg.from_user.full_name)
    if existing:
        text = tricks["partnerships"]["scam_partnership_updated"].format(
            target_mention=target_mention,
            reason=reason,
            proofs=proofs,
            admin_mention=admin_mention,
        )
    else:
        text = tricks["partnerships"]["scam_partnership_added"].format(
            target_mention=target_mention,
            reason=reason,
            proofs=proofs,
            admin_mention=admin_mention,
        )

    await msg.answer(text, disable_web_page_preview=True)
    try:
        await bot_reserve.send_message(
            settings.bots.reserve_chat_id,
            text,
            disable_web_page_preview=True
        )
    except Exception:
        pass
    if msg.reply_to_message:
        proofs_reserve = await func.send_reserve_proofs(
            msg,
            bot_reserve,
            settings.bots.reserve_chat_id,
            target_id,
            app
        )
    else:
        proofs_reserve = 'Нету'


@router.message(F.text.regexp(trg.add_syndi_partner, mode="fullmatch"))
async def add_syndi_partner(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
    bot_reserve: Bot,
):
    if not await _is_admin_allowed(repo_users, msg.from_user.id):
        return

    link = func.link_getter(msg.text)
    target = await _resolve_target(msg, repo_users, app, link)
    if target is None:
        return await msg.answer(tricks["partnerships"]["username_not_found"].format(link=link))

    target_id, target_mention, target_name = target
    exists = await repo_users.get_partnership(target_id)
    await repo_users.add_partnership(target_id)

    if exists:
        await msg.answer(tricks["partnerships"]["syndi_partner_exists"].format(target_mention=target_mention))
    else:
        await _log_admin_action(
            repo_users,
            msg,
            'add_syndi_partner',
            target_id=target_id,
            target_name=target_name,
            details='Добавление сотрудника/партнёра SYNDICATE'
        )
        await func.send_admin_command_log(
            bot_reserve,
            COMMAND_LOG_CHAT_ID,
            func.entity_create(msg.from_user.id, msg.from_user.full_name),
            '+синди партнер',
            target_mention,
        )
        await msg.answer(tricks["partnerships"]["syndi_partner_added"].format(target_mention=target_mention))


@router.message(F.text.regexp(trg.add_suspicious_user, mode="fullmatch"))
async def add_suspicious_user(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
    bot_reserve: Bot,
):
    if not await _is_admin_allowed(repo_users, msg.from_user.id):
        return

    reason = " ".join(msg.text.splitlines()[1:])
    link = func.link_getter(msg.text)
    target = await _resolve_target(msg, repo_users, app, link)
    if target is None:
        return await msg.answer(tricks["partnerships"]["username_not_found"].format(link=link), disable_web_page_preview=True)

    target_id, target_mention, target_name = target
    syndicate_admins = SYNDICATE_ADMINS_CHAT.get("admins", [])
    if target_id in syndicate_admins:
        return await msg.answer(tricks["addions"]["protected_chat_member"].format(mention=target_mention), disable_web_page_preview=True)

    is_partner = await repo_users.get_partnership(target_id)
    if is_partner:
        return await msg.answer(
            tricks["addions"]["scam_check_is_partner"].format(target_mention=target_mention), disable_web_page_preview=True
        )

    if msg.reply_to_message:
        proofs = f'<a href="{msg.reply_to_message.get_url(include_thread_id=True)}">ссылка</a>'
    else:
        proofs = tricks["partnerships"]["proofs_empty"]

    if "https://t.me/c/" in reason:
        proof = re.search(r"(https://t\.me/c/[\w\d]+/[\w\d]+(|/[\w\d]+))", reason)
        if proof:
            proofs = f'<a href="{proof.group(0)}">Cсылка</a>'

    if not reason.strip():
        reason = 'Подозрительная активность'

    existing = await repo_users.get_suspicious_user(target_id)
    await repo_users.add_suspicious_user(target_id, reason, msg.from_user.id, proofs)
    await _log_admin_action(
        repo_users,
        msg,
        'update_suspicious_user' if existing else 'add_suspicious_user',
        target_id=target_id,
        target_name=target_name,
        details=f'Причина: {reason}\nПруфы: {proofs}'
    )
    try:
        target_user = await repo_users.get_user(target_id)
        target_username = target_user.get('username') if target_user else None
        await repo_users.mark_scam_reports_checked_for_user(target_id, target_username)
    except Exception:
        pass

    admin_mention = func.entity_create(msg.from_user.id, msg.from_user.full_name)
    if existing:
        text = tricks["partnerships"]["suspicious_user_updated"].format(
            target_mention=target_mention,
            reason=reason,
            proofs=proofs,
            admin_mention=admin_mention,
        )
    else:
        text = tricks["partnerships"]["suspicious_user_added"].format(
            target_mention=target_mention,
            reason=reason,
            proofs=proofs,
            admin_mention=admin_mention,
        )

    await msg.answer(text, disable_web_page_preview=True)
    await func.send_admin_command_log(
        bot_reserve,
        COMMAND_LOG_CHAT_ID,
        admin_mention,
        '+скам подозрительный',
        target_mention,
    )
    try:
        await bot_reserve.send_message(
            settings.bots.reserve_chat_id,
            text,
            disable_web_page_preview=True
        )
    except Exception:
        pass


@router.message(F.text.regexp(trg.remove_suspicious_user, mode="fullmatch"))
async def remove_suspicious_user(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
    bot_reserve: Bot,
):
    if not await _is_admin_allowed(repo_users, msg.from_user.id):
        return

    link = func.link_getter(msg.text)
    target = await _resolve_target(msg, repo_users, app, link)
    if target is None:
        return await msg.answer(tricks["partnerships"]["username_not_found"].format(link=link), disable_web_page_preview=True)

    target_id, target_mention, target_name = target
    exists = await repo_users.get_suspicious_user(target_id)
    if not exists:
        return await msg.answer(tricks["partnerships"]["suspicious_user_not_found"].format(target_mention=target_mention), disable_web_page_preview=True)

    await repo_users.del_suspicious_user(target_id)
    await _log_admin_action(
        repo_users,
        msg,
        'remove_suspicious_user',
        target_id=target_id,
        target_name=target_name,
        details='Удаление пользователя из подозрительных'
    )
    await func.send_admin_command_log(
        bot_reserve,
        COMMAND_LOG_CHAT_ID,
        func.entity_create(msg.from_user.id, msg.from_user.full_name),
        '-скам подозрительный',
        target_mention,
    )
    await msg.answer(tricks["partnerships"]["suspicious_user_removed"].format(target_mention=target_mention), disable_web_page_preview=True)


@router.message(F.text.regexp(trg.remove_scam_partnership, mode="fullmatch"))
async def remove_scam_partnership(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
    bot_reserve: Bot,
):
    if not await _is_admin_allowed(repo_users, msg.from_user.id):
        return

    link = func.link_getter(msg.text)
    target = await _resolve_target(msg, repo_users, app, link)
    if target is None:
        return await msg.answer(tricks["partnerships"]["username_not_found"].format(link=link))

    target_id, target_mention, target_name = target
    exists = await repo_users.get_scam_partnership(target_id)
    if not exists:
        return await msg.answer(tricks["partnerships"]["scam_partnership_not_found"].format(target_mention=target_mention))

    await repo_users.del_scam_partnership(target_id)
    await _log_admin_action(
        repo_users,
        msg,
        'remove_scam_partnership',
        target_id=target_id,
        target_name=target_name,
        details='Удаление пользователя из связанных со скамерами'
    )
    await func.send_admin_command_log(
        bot_reserve,
        COMMAND_LOG_CHAT_ID,
        func.entity_create(msg.from_user.id, msg.from_user.full_name),
        '-скам сотрудник',
        target_mention,
    )
    await msg.answer(tricks["partnerships"]["scam_partnership_removed"].format(target_mention=target_mention))


@router.message(F.text.regexp(trg.remove_syndi_partner, mode="fullmatch"))
async def remove_syndi_partner(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app: Client,
    bot_reserve: Bot,
):
    if not await _is_admin_allowed(repo_users, msg.from_user.id):
        return

    link = func.link_getter(msg.text)
    target = await _resolve_target(msg, repo_users, app, link)
    if target is None:
        return await msg.answer(tricks["partnerships"]["username_not_found"].format(link=link))

    target_id, target_mention, target_name = target
    exists = await repo_users.get_partnership(target_id)
    if not exists:
        return await msg.answer(tricks["partnerships"]["syndi_partner_not_found"].format(target_mention=target_mention))

    await repo_users.del_partnership(target_id)
    await _log_admin_action(
        repo_users,
        msg,
        'remove_syndi_partner',
        target_id=target_id,
        target_name=target_name,
        details='Удаление сотрудника/партнёра SYNDICATE'
    )
    await func.send_admin_command_log(
        bot_reserve,
        COMMAND_LOG_CHAT_ID,
        func.entity_create(msg.from_user.id, msg.from_user.full_name),
        '-синди партнер',
        target_mention,
    )
    await msg.answer(tricks["partnerships"]["syndi_partner_removed"].format(target_mention=target_mention))
