from asyncmy.pool import Pool
from asyncmy.cursors import DictCursor
from aiogram import Bot
from datetime import datetime

from pyrogram.client import Client

from core.settings import ADMIN_CHAT, initialize_data, moscow_tz
from core.func import publish_daily_stats
from core.utils.db_api.repo_users import RequestsRepoUser

import asyncio


async def daily_report(pool: Pool, bot: Bot, app_scam_db_helper: Client | None = None):
    stat_date = datetime.now(moscow_tz).date()
    async with pool.acquire() as conn:
        async with conn.cursor(DictCursor) as cur:
            stats = await RequestsRepoUser(cur).get_admin_stats(stat_date)
    # Release MySQL before contacting Telegram and the image API.
    await publish_daily_stats(bot, ADMIN_CHAT, stats, stat_date, app_scam_db_helper)


async def repeat_initialize_data(bot: Bot, app_scam_db_helper: Client | None):
    while True:
        await asyncio.sleep(4*60*60)
        await initialize_data(bot, app_scam_db_helper)

async def worker(queue: asyncio.Queue):
    while True:
        task = await queue.get()
        try:
            await task()
        finally:
            queue.task_done()
