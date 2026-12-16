from aiogram import BaseMiddleware
from core.utils.command_syntax import command_syntax_error


class CommandSyntaxMiddleware(BaseMiddleware):
    async def __call__(self, handler, event, data):
        message = event.message
        if message:
            error = command_syntax_error(message)
            if error:
                return await message.answer(error, disable_web_page_preview=True)
        return await handler(event, data)
