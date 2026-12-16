from asyncmy.cursors import DictCursor
from asyncmy.pool import Pool
from redis.asyncio import Redis

from datetime import datetime

from aiogram import BaseMiddleware
from aiogram.types import Update
from aiogram import html
from aiogram.dispatcher.flags import get_flag

from pyrogram.client import Client

from typing import Awaitable, Callable, Dict, Any
from asyncio import Lock
from aiogram import Bot

from core.utils.db_api.repo_users import RequestsRepoUser
from core.utils.moderation_stats import moderation_action
from core.settings import SYNDICATE_CHATS, SYNDICATE_CHAT_GARANT, SYNDICATE_ADMINS_CHAT, settings


class DBPoolMiddleware(BaseMiddleware):

    def __init__(
        self,
        pool: Pool,
        redis: Redis,
        lock: Lock,
        bot_reserve: Bot,
        app: Client | None = None,
        app_scam_db_helper: Client | None = None
        ) -> None:
        self.pool: Pool = pool
        self.redis: Redis = redis
        self.lock: Lock = lock
        self.app: Client | None = app
        self.app_scam_db_helper: Client | None = app_scam_db_helper
        self.bot_reserve: Bot = bot_reserve

    async def __call__(
        self,
        handler: Callable[[Update, Dict[str, Any]], Awaitable[Any]],
        event: Update,
        data: Dict[str, Any]
    ) -> Any:
        db_status = get_flag(data, 'db_status')
        
        if db_status:
            return await handler(event, data)
        
        async with self.pool.acquire() as conn:
            async with conn.cursor(DictCursor) as cur:
                repo_users = RequestsRepoUser(cur)
                user = data.get('event_from_user')
                chat = data.get('event_chat')
                
                if user is None:
                    return handler(event, data)
                
                name_quote = html.quote(user.full_name)
                
                await repo_users.add_data_user(
                    user.id,
                    (name_quote.replace('+42777', 'запрещенный номер') if '+42777' in name_quote else name_quote),
                    user.username
                )
                
                if not settings.debug:
                    if chat and user.id in SYNDICATE_ADMINS_CHAT['admins'] and chat.id in SYNDICATE_CHATS:
                        if chat.id != SYNDICATE_CHAT_GARANT:
                            await repo_users.add_data_msg_stats(user.id)
                        if event.message and not user.is_bot:
                            action = moderation_action(event.message)
                            if action:
                                await repo_users.add_moderation_stats(user.id, action)
                
                data['redis'] = self.redis
                data['db'] = cur
                data['repo_users'] = repo_users
                data['lock'] = self.lock
                data['app'] = self.app
                data['app_scam_db_helper'] = self.app_scam_db_helper
                data['bot_reserve'] = self.bot_reserve
                
                return await handler(event, data)
