from aiogram.types import Message, CallbackQuery
from asyncmy.cursors import DictCursor as Cursor
from aiogram import Bot, Router, F, html
from aiogram.utils.markdown import hlink
from pyrogram import Client

from collections import Counter

from core.utils.db_api.repo_users import RequestsRepoUser
from core.data.tricks.tricks import tricks
from core.settings import (
    SPAM_MSG_FILTER, ADMIN_CHAT, adv_keywords,
    GARANT_CHAT_ADMINS, SYNDICATE_CHAT_GARANT, adv_hikka_keywords,
    security_keywords_hikka, SCAM_OWNERS, SYNDICATE_GARANTS,
    SYNDICATE_GARANT_TEG_MSG_IDS, SYNDICATE_ADMINS_CHAT
)
from core.keyboards.inline_help import report_kb, del_mention
from core.utils.callbackdata import Report, DelMention
from core import func

import random
import re

router_collect_msg = Router()
router_collect_msg1 = Router()
router = Router()

@router_collect_msg1.message(F.chat.id == SYNDICATE_CHAT_GARANT)
async def spam_msg_filter1(msg: Message, bot: Bot, repo_users: RequestsRepoUser, app_scam_db_helper: Client):
    
    get_chat = await bot.get_chat(msg.chat.id)
    
    msg_link = f'https://t.me/c/{msg.chat.shifted_id}/{msg.message_id}'
    mention = func.entity_create_consider_username(None, msg.from_user.id, msg.from_user.full_name, msg.from_user.username)
    
    text_to_admin = (
        '<b>📨 ФЛУД/СПАМ ЗАБЛОКИРОВАН!</b>\n'
        f'{mention} [<code>{msg.from_user.id}</code>] выдано варн за нарушение правил рассылки продажа/покупка хикки/юзербота в чате:\n'
        f'<b><a href="{get_chat.username}">{get_chat.title}</a></b>\n\n'
        f'✉️ <a href="{msg_link}">Посмотреть сообщение</a>'
        
        f'<blockquote expandable>Текст сообщения: {msg.text}</blockquote>'
    )
    
    if msg.text == tricks['help_staff']['spam_msg_1']:
        await msg.delete()
        text_ban = random.choice(['.', '!', '']) + f'Бан @{msg.from_user.id}\nРеклама чата/канала'
        try:
            await app_scam_db_helper.send_message(msg.chat.id, text_ban, reply_to_message_id=msg.message_id, disable_web_page_preview=True)
        except:
            pass
        else:
            await bot.send_message(
                ADMIN_CHAT,
                text_to_admin,
                disable_web_page_preview=True,
                reply_markup=report_kb(msg_link)
            )
        finally:
            return

#@router_collect_msg.message(F.chat.id == SYNDICATE_CHAT_GARANT)
async def spam_msg_filter(msg: Message, bot: Bot, repo_users: RequestsRepoUser, app_scam_db_helper: Client):
    
    chat_id = msg.chat.id
    user_id = msg.from_user.id
    
    if not msg.photo:
        text_message = msg.text
        if not msg.text:
            return
        if not any([kword for kword in adv_keywords if kword in msg.text.lower()]):
            return
        if len(msg.text) < 15:
            return
    else:
        if msg.text and any([kword for kword in adv_keywords if kword in msg.text.lower()]):
            text_message = msg.text
        elif msg.text and len(msg.text) < 15:
            text_message = str(msg.photo[0].file_unique_id)
        else:
            text_message = str(msg.photo[0].file_unique_id)
    
    if 'admins' not in GARANT_CHAT_ADMINS:
        GARANT_CHAT_ADMINS['admins'] = []
    
    if len(GARANT_CHAT_ADMINS['admins']) < 1:
        chat_admins = await bot.get_chat_administrators(chat_id)
        admins_ids = [admin_id.user.id for admin_id in chat_admins]
        GARANT_CHAT_ADMINS['admins'].extend(admins_ids)
    
    if user_id in GARANT_CHAT_ADMINS['admins']:
        return
    
    get_chat = await bot.get_chat(chat_id)
    
    msg_link = f'https://t.me/c/{msg.chat.shifted_id}/{msg.message_id}'
    mention = func.entity_create_consider_username(None, user_id, msg.from_user.full_name, msg.from_user.username)
    
    if msg.text and any(
        [kword for kword in adv_hikka_keywords if kword in msg.text.lower()]
    ) and any([kword for kword in security_keywords_hikka if kword in msg.text.lower()]):
        text_to_admin = (
            '<b>📨 ПРАВИЛА РАССЫЛКИ НАРУШЕНЫ!</b>\n'
            f'{mention} [<code>{user_id}</code>] выдано варн за нарушение правил рассылки продажа/покупка хикки/юзербота в чате:\n'
            f'<b><a href="{get_chat.username}">{get_chat.title}</a></b>\n\n'
            f'✉️ <a href="{msg_link}">Посмотреть сообщение</a>'
        )
        text_warn = random.choice(['.', '!', '/', '']) + f'Варн @{user_id}\nНарушение правил рассылки(продажа/покупка хикки/юзербота)'
        try:
            await app_scam_db_helper.send_message(chat_id, text_warn, reply_to_message_id=msg.message_id, disable_web_page_preview=True)
        except:
            pass
        else:
            await bot.send_message(
                ADMIN_CHAT,
                text_to_admin,
                disable_web_page_preview=True,
                reply_markup=report_kb(msg_link)
            )
        finally:
            return
    else:
        text_to_admin = (
            '<b>📨 ПРАВИЛА РАССЫЛКИ НАРУШЕНЫ!</b>\n'
            f'{mention} [<code>{user_id}</code>] выдано варн за нарушение правил рассылки 3 смс/10 мин. в чате:\n'
            f'<b><a href="{get_chat.username}">{get_chat.title}</a></b>\n\n'
            f'✉️ <a href="{msg_link}">Посмотреть сообщение</a>'
        )
        text_warn_two = random.choice(['.', '!', '/', '']) + f'Варн @{user_id}\nНарушение правил рассылки - 2 сообщения, вместо 1 допустимого за 10 минут'
        text_warn = random.choice(['.', '!', '/', '']) + f'Варн @{user_id}\nНарушение правил рассылки - 3 сообщения, вместо 1 допустимого за 10 минут\nПосле предупреждения никакой реакции'
    
    if user_id not in SPAM_MSG_FILTER:
        SPAM_MSG_FILTER[user_id] = []
    
    SPAM_MSG_FILTER[user_id].append(text_message)
    
    counts = Counter(SPAM_MSG_FILTER[user_id])
    duplicates = {
        item: count for item, count in counts.items() if count > 1
    }
    
    if duplicates:
        max_duplicate_msg = max(duplicates, key=duplicates.get)
        max_duplicate_count = duplicates[max_duplicate_msg]
        
        if max_duplicate_msg not in text_message:
            return
        
        if max_duplicate_count >= 2 and max_duplicate_count < 3:
            try:
                await app_scam_db_helper.send_message(chat_id, text_warn_two, reply_to_message_id=msg.message_id, disable_web_page_preview=True)
            except:
                pass
            # await msg.delete()
        elif max_duplicate_count >= 3:
            try:
                await bot.send_message(
                    ADMIN_CHAT,
                    text_to_admin,
                    disable_web_page_preview=True,
                    reply_markup=report_kb(msg_link)
                )
                await app_scam_db_helper.send_message(chat_id, text_warn, reply_to_message_id=msg.message_id, disable_web_page_preview=True)
            except:
                pass
            finally:
                if user_id in SPAM_MSG_FILTER:
                    SPAM_MSG_FILTER.pop(user_id)
    

@router.callback_query(Report.filter(F.action == 'report_confirm'))
async def report_confirm(call: CallbackQuery, callback_data: Report):
    
    name = call.from_user.full_name
    user_id = call.from_user.id
    
    mention = func.entity_create(user_id, name)
    edited_text = call.message.html_text + f'\n\n~ ✅ {mention} [<code>{user_id}</code>]'
    
    await call.message.edit_text(edited_text, disable_web_page_preview=True)
    await call.answer()

@router.message(F.text.lower().regexp(r'([./!]|)скам стата(?:\s+(неделя|\d{1,3}))?', mode='fullmatch'))
async def bot_stats(
    msg: Message,
    bot: Bot,
    repo_users: RequestsRepoUser,
    app_scam_db_helper: Client | None,
):

    match = re.fullmatch(r'([./!]|)скам стата(?:\s+(неделя|\d{1,3}))?', msg.text.lower())
    period = match.group(2) if match else None

    if period == 'неделя':
        return await func.daily_report_get(repo_users, bot, msg, days=7, app_scam_db_helper=app_scam_db_helper)

    if period:
        days = int(period)
        if days < 1:
            return await msg.answer('Укажите количество дней больше 0.')
        return await func.daily_report_get(repo_users, bot, msg, days=days, app_scam_db_helper=app_scam_db_helper)

    await func.daily_report_get(repo_users, bot, msg, app_scam_db_helper=app_scam_db_helper)

@router.message(F.text.regexp(r'^[./!]гаранты[\s\S]*', flags=re.IGNORECASE))
async def garant_call(msg: Message, repo_users: RequestsRepoUser):
    
    chat_id = msg.chat.id
    
    garants_id = [SYNDICATE_GARANTS[i:i+5] for i in range(0, len(SYNDICATE_GARANTS), 5)]
    key_word = func.random_key(5)
    msgs_id = []
    comment = ''
    if len(msg.text.split()) > 1:
        comment = f'\n<blockquote>{msg.text.split(maxsplit=1)[1]}</blockquote>\n'
    
    for num, chunk in enumerate(garants_id, 1):
        
        for part in range(0, len(chunk)):
            garant_id = chunk[part]
            garant_info = await repo_users.get_user(garant_id)
            chunk[part] = hlink(garant_info['full_name'], f'tg://user?id={garant_id}')
        
        if num > 1 and num != len(garants_id):
            mesg = await msg.answer(tricks['help_staff']['garant_call_msg1'].format(', '.join(chunk), comment=comment))
            msgs_id.append(mesg.message_id)
        elif num == len(garants_id):
            if len(garants_id) == 1:
                mesg = await msg.answer(
                    tricks['help_staff']['garant_call_msg'].format(', '.join(chunk), comment=comment),
                    reply_markup=del_mention(key_word)
                )
                SYNDICATE_GARANT_TEG_MSG_IDS[key_word] = {
                    mesg.message_id: {
                        'chat_id': chat_id,
                        'msgs_id': msgs_id
                    }
                }
            else:
                mesg = await msg.answer(
                    tricks['help_staff']['garant_call_msg1'].format(', '.join(chunk), comment=comment),
                    reply_markup=del_mention(key_word)
                )
                SYNDICATE_GARANT_TEG_MSG_IDS[key_word] = {
                    mesg.message_id: {
                        'chat_id': chat_id,
                        'msgs_id': msgs_id
                    }
                }
        else:
            mesg = await msg.answer(tricks['help_staff']['garant_call_msg'].format(', '.join(chunk), comment=comment))
            msgs_id.append(mesg.message_id)

@router.callback_query(DelMention.filter())
async def del_msg_tags(call: CallbackQuery, callback_data: DelMention):
    
    if call.from_user.id not in SYNDICATE_ADMINS_CHAT['admins']:
        return await call.answer(tricks['help_staff']['not_syndicate_admin'])
    
    chat_id = call.message.chat.id
    tag_dict = SYNDICATE_GARANT_TEG_MSG_IDS[callback_data.key][call.message.message_id]
    
    for m in tag_dict['msgs_id']:
        await call.bot.delete_message(chat_id, m)
    
    await call.bot.delete_message(chat_id, call.message.message_id)
