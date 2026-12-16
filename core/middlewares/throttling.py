from __future__ import annotations

from typing import Any, Awaitable, Callable

from aiogram import BaseMiddleware, Dispatcher
from aiogram.types import CallbackQuery, Message, TelegramObject
from cachetools import TTLCache

from core.settings import settings


class ThrottlingMiddleware(BaseMiddleware):
    def __init__(self, rate_limit: float = 0.5) -> None:
        self.cache = TTLCache(maxsize=10_000, ttl=rate_limit)

    async def __call__(
        self,
        handler: Callable[[TelegramObject, dict[str, Any]], Awaitable[Any]],
        event: TelegramObject,
        data: dict[str, Any],
    ) -> Any:
        user = data.get('event_from_user')
        if not user or user.id in settings.bots.admin_id:
            return await handler(event, data)

        if user.id in self.cache and not isinstance(event, CallbackQuery):
            if isinstance(event, Message):
                await event.delete()
            return

        self.cache[user.id] = None
        return await handler(event, data)


def setup_throttling_middleware(dp: Dispatcher, rate_limit: float = 0.5) -> None:
    """Подключить throttling для сообщений и callback-запросов."""
    dp.message.middleware.register(ThrottlingMiddleware(rate_limit))
    dp.callback_query.middleware.register(ThrottlingMiddleware(rate_limit))
