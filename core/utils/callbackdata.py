from aiogram.filters.callback_data import CallbackData

class Report(CallbackData, prefix='report'):
    action: str = 'report_confirm'

class MainMenu(CallbackData, prefix='mn'):
    action: str = 'menu'

class DelMention(CallbackData, prefix='dl_tag'):
    key: str