from aiogram.types import (
    BotCommand, BotCommandScopeAllPrivateChats, BotCommandScopeAllGroupChats,
    BotCommandScopeDefault, BotCommandScopeAllChatAdministrators,
    BotCommandScopeChat, MenuButtonCommands
)
from aiogram import Bot

from core.settings import settings

async def set_commands(bot: Bot, debug_mode: bool = False):
    # Force the regular command menu instead of a Mini App configured via BotFather.
    await bot.set_chat_menu_button(menu_button=MenuButtonCommands())

    commands = [
        BotCommand(command='ai_check', description='🔎 AI и метаданные файла'),
        BotCommand(
            command = 'start',
            description = '🔄 Перезапустить бота'
        ),
        BotCommand(
            command = 'check',
            description = '⁉️ Проверить пользователя '
        ),
        BotCommand(
            command = 'scam_help',
            description = '⚙️ Помощь по командам'
        ),
        BotCommand(command='dev', description='🍷 Разработчик и разработка ботов'),
        BotCommand(command='developer', description='🍷 О разработчике'),
        BotCommand(command='info', description='ℹ️ Информация о разработчике'),
    ]
    commands1 = [
        BotCommand(command='ai_check', description='🔎 AI и метаданные файла'),
        BotCommand(
            command = 'check',
            description = '⁉️ Проверить пользователя '
        ),
        BotCommand(
            command = 'scam_help',
            description = '⚙️ Помощь по командам'
        )
    ]

    await bot.set_my_commands(commands1, BotCommandScopeDefault())
    await bot.set_my_commands(commands, BotCommandScopeAllPrivateChats())

    admin_commands = [
        BotCommand(command='ai_check', description='🔎 AI и метаданные файла'),
        BotCommand(command="ai", description="💬 Спросить Мику (ChatGPT)"),
        BotCommand(command="ai_img", description="🎨 Сгенерировать арт Мику"),
    ]
    
    if not debug_mode:
        await bot.set_my_commands(
            admin_commands,
            scope=BotCommandScopeChat(chat_id=settings.bots.admin_chat_id)
        )

async def del_commands(bot: Bot, debug_mode: bool = False):
    
    await bot.delete_my_commands(BotCommandScopeDefault())
    await bot.delete_my_commands(BotCommandScopeAllPrivateChats())
    await bot.delete_my_commands(BotCommandScopeAllGroupChats())
    await bot.delete_my_commands(BotCommandScopeAllChatAdministrators())
    if not debug_mode:
        await bot.delete_my_commands(BotCommandScopeChat(chat_id=settings.bots.admin_chat_id))
