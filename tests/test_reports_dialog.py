import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from aiogram import Dispatcher
from aiogram_dialog import DialogManager, setup_dialogs
from aiogram_dialog.test_tools import BotClient, MockMessageManager
from aiogram_dialog.test_tools.keyboard import InlineButtonTextLocator

from core.dialogs.scam_reports_dialog import ScamReportsSG, scam_reports_dialog


class ReportsDialogTests(unittest.IsolatedAsyncioTestCase):
    async def test_buttons_pagination_and_shrinking_queue(self):
        repo = AsyncMock()
        repo.count_unchecked_scam_reports.return_value = 23

        async def page(limit, offset):
            return [dict(id=i, identifier=f'@example{i}', reports=2, reporter_username=None,
                         reporter_name='Reporter', message_link=f'https://t.me/example/{i}')
                    for i in range(offset, min(offset + limit, repo.count_unchecked_scam_reports.return_value))]

        repo.get_unchecked_scam_reports.side_effect = page
        dp = Dispatcher(repo_users=repo)
        messages = MockMessageManager()

        @dp.message()
        async def start(message, dialog_manager: DialogManager):
            await dialog_manager.start(ScamReportsSG.LIST)

        dp.include_router(scam_reports_dialog)
        setup_dialogs(dp, message_manager=messages)
        client = BotClient(dp, chat_type='supergroup', chat_id=-1001234567890)
        access = AsyncMock(return_value=True)
        with patch.dict('sys.modules', {'core.func': SimpleNamespace(is_scam_admin=access)}):
            await client.send('скам заявки')
            for size, offset in [(10, 0), (10, 10), (3, 20)]:
                if offset:
                    await client.click(messages.last_message(), InlineButtonTextLocator('Далее ›'))
                rows = messages.last_message().reply_markup.inline_keyboard
                links = [b.url for row in rows for b in row if b.url]
                self.assertEqual(len(links), size)
                self.assertEqual(links[0], f'https://t.me/example/{offset}')
            repo.count_unchecked_scam_reports.return_value = 0
            await client.click(messages.last_message(), InlineButtonTextLocator('‹ Назад'))
            self.assertIn('Нет непроверенных', messages.last_message().text)
