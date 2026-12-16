from aiogram.client.default import DefaultBotProperties
from aiogram import Bot, Dispatcher
from aiogram_dialog import setup_dialogs
from core.dialogs.scam_reports_dialog import scam_reports_dialog
from aiogram.enums import ParseMode
from aiogram.fsm.storage.base import DefaultKeyBuilder
from aiogram.fsm.storage.redis import RedisStorage
from apscheduler.schedulers.asyncio import AsyncIOScheduler
from asyncmy.pool import Pool
from pyrogram.client import Client
from pytz import timezone
from redis.asyncio import Redis

from core.filters.is_not_forward import IsNotForwardFilter
from core.handlers import admi_router, start_router, users_router
from core.middlewares import DBPoolMiddleware, setup_throttling_middleware
from core.middlewares.command_syntax import CommandSyntaxMiddleware
from core.service import loop_task
from core.service.anti_crash import AntiCrash
from core.service.join_notifications import register_join_notification_handler
from core.settings import initialize_data, logger, queue, settings
from core.utils.commands import del_commands, set_commands
from core.utils.db_api.create_database import db_settings_up
from core.utils.db_api.database import create_mysql_pool

import asyncio
import logging
import os
import uvloop

async def create_pyro_session(
    ses_name: str, api_id: int, api_hash: str,
    phone_number: str, debug_mode: bool = False) -> Client | None:

    if debug_mode:
        return None
    
    app = Client(
        f'core/sessions/{ses_name}',
        api_id,
        api_hash,
        phone_number=phone_number
    )
    await app.start()
    return app

async def scheduler_tasks(
    pool: Pool,
    bot: Bot,
    scheduler,
    app_scam_db_helper: Client | None,
):
    if app_scam_db_helper and getattr(app_scam_db_helper, 'join_notifications', None):
        scheduler.add_job(app_scam_db_helper.join_notifications.check_pending, 'interval',
                          seconds=30, args=(app_scam_db_helper,), max_instances=1)
    scheduler.add_job(loop_task.daily_report, 'cron', hour=21, args=(pool, bot, app_scam_db_helper))
    asyncio.create_task(loop_task.repeat_initialize_data(bot, app_scam_db_helper))
    asyncio.create_task(loop_task.worker(queue))

async def on_startup(bot: Bot):
    me = await bot.get_me()
    logger.info(f'Бот @{me.username} [{me.id}] - PID {os.getpid()} запущен.')


async def main():
    bot = Bot(settings.bots.bot_token, default = DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
    bot_reserve = (
        Bot(settings.bots.reserve_bot_token, default=DefaultBotProperties(parse_mode=ParseMode.HTML, link_preview_is_disabled=True))
        if settings.bots.reserve_bot_token else bot
    )
    redis_db = Redis(host=settings.redis.ip, port=6379, db=0, decode_responses=True)
    storage = RedisStorage(redis=redis_db, key_builder=DefaultKeyBuilder(with_destiny=True))
    scheduler = AsyncIOScheduler(timezone=timezone('Europe/Moscow'))
    
    dp = Dispatcher(storage=storage)
    pool = await create_mysql_pool()
    lock = asyncio.Lock()
    await bot.delete_webhook(drop_pending_updates = True)
    
    app = await create_pyro_session(
        'ses',
        settings.account.api_id,
        settings.account.api_hash,
        settings.account.phone_number,
        debug_mode = settings.debug
    )
    app_scam_db_helper = app

    if app:
        await register_join_notification_handler(app, bot)

    await initialize_data(bot, app_scam_db_helper)
    await db_settings_up(pool)
    await scheduler_tasks(pool, bot, scheduler, app_scam_db_helper)

    # temp reset commands
    await del_commands(bot, debug_mode = settings.debug)
    
    await set_commands(bot, debug_mode = settings.debug)
    
    # Middlewares
    anti_crash = AntiCrash(bot, app)
    dp.update.outer_middleware.register(anti_crash)
    dp.update.outer_middleware.register(CommandSyntaxMiddleware())
    setup_throttling_middleware(dp, rate_limit=0.5)
    dp.update.outer_middleware.register(DBPoolMiddleware(pool, redis_db, lock, bot_reserve, app, app_scam_db_helper))

    # Filters
    # dp.message.filter()
    start_router.message.filter(IsNotForwardFilter())
    users_router.message.filter(IsNotForwardFilter())
    
    
    # Start
    
    dp.include_routers(
        start_router, users_router,
        admi_router, scam_reports_dialog,
    )
    setup_dialogs(dp)


    logger.info('Started successfully')

    anti_crash_task = asyncio.create_task(anti_crash.worker())
    try:
        scheduler.start()
        await on_startup(bot)
        allowed_updates = set(dp.resolve_used_update_types()) | {'message', 'edited_message', 'chat_member'}
        await dp.start_polling(bot, allowed_updates=sorted(allowed_updates))
    finally:
        anti_crash_task.cancel()
        await asyncio.gather(anti_crash_task, return_exceptions=True)
        await bot.session.close()
        if bot_reserve is not bot:
            await bot_reserve.session.close()


if __name__ == '__main__':
    asyncio.set_event_loop_policy(uvloop.EventLoopPolicy())
    uvloop.run(main())
