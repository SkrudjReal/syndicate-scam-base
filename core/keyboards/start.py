from aiogram.utils.keyboard import InlineKeyboardBuilder


def start_kb_inline():
    kb = InlineKeyboardBuilder()
    
    kb.button(text='Чатик скам-базы', url='https://t.me/syndibase')
    
    return kb.as_markup()
