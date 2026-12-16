from aiogram.utils.keyboard import InlineKeyboardBuilder

from core.utils.callbackdata import Report, DelMention

def pruf():
    kb = InlineKeyboardBuilder()

    kb.button(text='📕Канал с пруфами', url='https://t.me/scambase_syndicate')
    
    kb.adjust(2),
    return kb.as_markup(resize_keyboard=True)

def report_kb(url: str):
    kb = InlineKeyboardBuilder()
    
    kb.button(text='✉️ Посмотреть сообщение', callback_data=Report(), url=url)
    
    return kb.as_markup()

def del_mention(key_word: str):
    kb = InlineKeyboardBuilder()
    
    kb.button(text='➖ Удалить упоминания', callback_data=DelMention(key=key_word))
    
    return kb.as_markup()