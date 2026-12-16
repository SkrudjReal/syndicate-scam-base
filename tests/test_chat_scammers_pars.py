import ast
import __future__
import html
import logging
import runpy
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from aiogram.types import BufferedInputFile
from aiogram.exceptions import TelegramRetryAfter, TelegramBadRequest
from aiogram.methods import EditMessageText
from pyrogram import enums
from pyrogram.errors import ChannelPrivate, ChatAdminRequired, UserAlreadyParticipant, FloodWait, InviteRequestSent


ROOT = Path(__file__).resolve().parents[1]


def load_handler():
    # Importing the handler module starts project settings and external clients.
    tree = ast.parse((ROOT / 'core/handlers/admin/addions.py').read_text())
    handler = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef)
                   and node.name == 'chat_scammers_pars')
    handler.decorator_list = []
    namespace = dict(
        SCAM_OWNERS=[1], enums=enums, TelegramRetryAfter=TelegramRetryAfter, TelegramBadRequest=TelegramBadRequest, html=SimpleNamespace(quote=html.escape), logging=logging,
        asyncio=SimpleNamespace(sleep=AsyncMock()), BufferedInputFile=BufferedInputFile,
        UserAlreadyParticipant=UserAlreadyParticipant, ChatAdminRequired=ChatAdminRequired,
        ChannelPrivate=ChannelPrivate, FloodWait=FloodWait, InviteRequestSent=InviteRequestSent,
        tricks=runpy.run_path(str(ROOT / 'core/data/tricks/tricks.py'))['tricks'],
        trg=SimpleNamespace(**runpy.run_path(str(ROOT / 'core/data/texttriggers.py'))),
    )
    exec(compile(ast.Module(body=[handler], type_ignores=[]), str(ROOT / 'core/handlers/admin/addions.py'),
                 'exec', flags=__future__.annotations.compiler_flag), namespace)
    return namespace['chat_scammers_pars']


def message(user_id, service=None):
    return SimpleNamespace(from_user=SimpleNamespace(id=user_id) if user_id else None,
                           service=service, id=user_id or 999)


class ChatParserTests(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_argument_order_is_rejected_before_chat_lookup(self):
        msg = SimpleNamespace(from_user=SimpleNamespace(id=1),
                              text='скампарс чат https://t.me/+AbCdEfGhIjKlMnOp 1', answer=AsyncMock())
        client = SimpleNamespace(get_chat=AsyncMock(), join_chat=AsyncMock())
        repo = SimpleNamespace(get_scamdb_admins=AsyncMock(return_value=[]))
        await load_handler()(msg, None, client, repo)
        client.get_chat.assert_not_awaited()
        client.join_chat.assert_not_awaited()
        self.assertIn('<blockquote><code>', msg.answer.call_args.args[0])

    async def test_expired_invite_has_readable_hint(self):
        from pyrogram.errors import InviteHashExpired
        msg, _ = await self.run_parser(join_error=InviteHashExpired())
        text = msg.status.edit_text.call_args.args[0]
        self.assertIn('приглашение отозвано или истекло', text)
        self.assertIn('<code>скампарс чат', text)

    async def run_parser(self, members=(), history=(), hidden=False, visible=True, error=None, counts=None,
                         search_error=None, history_error=None, join_error=None, own_status=enums.ChatMemberStatus.MEMBER,
                         username=None, invite_link=None, edit_error=None):
        async def member_stream(*args, **kwargs):
            for user_id in members:
                yield SimpleNamespace(user=SimpleNamespace(id=user_id))
            if error:
                raise error

        async def history_stream(*args, **kwargs):
            for item in history:
                if kwargs.get('offset_id') and item.id >= kwargs['offset_id']:
                    continue
                yield item
                if history_error and not kwargs.get('offset_id'):
                    raise history_error

        async def search_count(chat_id, from_user):
            nonlocal search_error
            if search_error:
                error, search_error = search_error, None
                raise error
            return (counts or {}).get(from_user, 2)

        chat = SimpleNamespace(id=-1001, title='<group>', is_members_hidden=hidden,
                               can_view_participants=visible, username=username, invite_link=invite_link)
        client = SimpleNamespace(
            get_chat_member=AsyncMock(return_value=SimpleNamespace(status=own_status)),
            get_chat=AsyncMock(return_value=chat), join_chat=AsyncMock(side_effect=join_error), leave_chat=AsyncMock(),
            get_chat_members=Mock(side_effect=member_stream),
            get_chat_history=Mock(side_effect=history_stream),
            search_messages_count=AsyncMock(side_effect=search_count),
        )
        status = SimpleNamespace(edit_text=AsyncMock(side_effect=edit_error), delete=AsyncMock())
        msg = SimpleNamespace(from_user=SimpleNamespace(id=1),
                              text='скампарс чат 10 https://t.me/group',
                              answer=AsyncMock(return_value=status), answer_document=AsyncMock(), status=status)
        repo = SimpleNamespace(get_scamdb_admins=AsyncMock(return_value=[]))
        await load_handler()(msg, None, client, repo)
        if join_error:
            client.leave_chat.assert_not_awaited()
        else:
            client.leave_chat.assert_awaited_once_with(chat.id, delete=True)
        return msg, client

    async def test_public_chat_title_links_to_username(self):
        msg, _ = await self.run_parser(members=[222], username='example_chat', invite_link='https://t.me/+invite')
        self.assertIn('<a href="https://t.me/example_chat">&lt;group&gt;</a>',
                      msg.status.edit_text.call_args.args[0])

    async def test_private_chat_title_uses_invite_link(self):
        msg, _ = await self.run_parser(members=[222], invite_link='https://t.me/+example')
        self.assertIn('<a href="https://t.me/+example">&lt;group&gt;</a>',
                      msg.status.edit_text.call_args.args[0])

    async def test_private_chat_title_falls_back_to_internal_link(self):
        msg, _ = await self.run_parser(hidden=True, visible=False, history=[message(uid) for uid in range(444, 434, -1)])
        updates = [call.args[0] for call in msg.status.edit_text.await_args_list]
        self.assertTrue(any('Парсю сообщения' in text and 'href="https://t.me/c/1"' in text for text in updates))

    async def test_history_has_only_three_progress_updates_then_result(self):
        msg, _ = await self.run_parser(hidden=True, visible=False,
            history=[message(uid) for uid in range(1000, 990, -1)])
        updates = [call.args[0] for call in msg.status.edit_text.await_args_list]
        self.assertEqual(len(updates), 4)
        for percentage, text in zip((25, 50, 75), updates):
            self.assertIn(f'({percentage}%)', text)
        self.assertIn('Всего: 10', updates[-1])

    async def test_bot_api_rate_limit_waits_and_retries_same_status(self):
        error = TelegramRetryAfter(method=EditMessageText(chat_id=1, message_id=1, text='test'),
                                   message='Too Many Requests', retry_after=24)
        msg, _ = await self.run_parser(members=[], edit_error=[error, None])
        self.assertEqual(msg.status.edit_text.await_count, 2)
        self.assertEqual(msg.status.edit_text.await_args_list[0], msg.status.edit_text.await_args_list[1])
        self.assertIn('Всего: 0', msg.status.edit_text.call_args.args[0])

    async def test_join_request_is_pending_not_parser_failure(self):
        msg, client = await self.run_parser(join_error=InviteRequestSent())
        client.get_chat_members.assert_not_called()
        client.get_chat_history.assert_not_called()
        text = msg.status.edit_text.call_args.args[0]
        self.assertIn('Заявка на вступление отправлена', text)
        self.assertNotIn('Парсинг остановлен', text)
        self.assertNotIn('InviteRequestSent', text)

    async def test_visible_members_ignore_message_limit_and_deduplicate(self):
        msg, client = await self.run_parser(members=list(range(100, 125)) + [100])
        client.get_chat_members.assert_called_once_with(-1001)
        client.get_chat_history.assert_not_called()
        result = msg.status.edit_text.call_args.args[0]
        self.assertIn('Список скамеров', result)
        self.assertIn('участники группы', result)
        self.assertIn('Всего: 25', result)
        self.assertIn('124', result)
        self.assertIn('&lt;group&gt;', result)
        self.assertEqual(client.search_messages_count.await_count, 25)
        client.search_messages_count.assert_any_await(-1001, from_user=100)

    async def test_members_with_at_most_one_message_are_excluded(self):
        msg, client = await self.run_parser(members=[222, 333, 444, 555],
                                            counts={222: 0, 333: 1, 444: 2, 555: 100})
        result = msg.status.edit_text.call_args.args[0]
        self.assertNotIn('222', result)
        self.assertNotIn('333', result)
        self.assertIn('444', result)
        self.assertIn('555', result)
        self.assertIn('Всего: 2', result)
        self.assertEqual(client.search_messages_count.await_count, 4)
        client.get_chat_history.assert_not_called()

    async def test_all_members_filtered_does_not_fall_back_to_history(self):
        msg, client = await self.run_parser(members=[222, 333], counts={222: 0, 333: 1},
                                            history=[message(444)])
        self.assertIn('Всего: 0', msg.status.edit_text.call_args.args[0])
        self.assertIn('участники группы', msg.status.edit_text.call_args.args[0])
        client.get_chat_history.assert_not_called()

    async def test_hidden_members_use_history_without_service_messages(self):
        msg, client = await self.run_parser(hidden=True, visible=False, history=[
            message(222, service='new_chat_members'), message(333, service='left_chat_member'),
            message(444), message(444), message(None),
        ])
        client.get_chat_members.assert_not_called()
        client.search_messages_count.assert_not_awaited()
        client.get_chat_history.assert_called_once_with(-1001, limit=10)
        result = msg.status.edit_text.call_args.args[0]
        self.assertIn('444', result)
        self.assertNotIn('222', result)
        self.assertNotIn('333', result)
        self.assertIn('Всего: 1', result)
        self.assertIn('авторы сообщений', result)

    async def test_hidden_members_admin_can_use_full_members(self):
        msg, client = await self.run_parser(hidden=True, visible=True, members=[222], history=[message(444)],
                                                  own_status=enums.ChatMemberStatus.ADMINISTRATOR)
        client.get_chat_members.assert_called_once_with(-1001)
        client.get_chat_history.assert_not_called()
        self.assertIn('222', msg.status.edit_text.call_args.args[0])

    async def test_hidden_list_non_admin_with_can_view_still_uses_history(self):
        msg, client = await self.run_parser(hidden=True, visible=True, members=[222], history=[message(444)])
        client.get_chat_members.assert_not_called()
        client.get_chat_history.assert_called_once()
        self.assertIn('авторы сообщений', msg.status.edit_text.call_args.args[0])

    async def test_visible_members_are_probed_despite_negative_access_flag(self):
        msg, client = await self.run_parser(visible=False, members=[222], history=[message(444)])
        client.get_chat_members.assert_called_once_with(-1001)
        client.get_chat_history.assert_not_called()
        self.assertIn('222', msg.status.edit_text.call_args.args[0])

    async def test_permission_error_discards_partial_members(self):
        for error in (ChatAdminRequired(), ChannelPrivate()):
            with self.subTest(error=type(error).__name__):
                msg, client = await self.run_parser(members=[222], error=error, history=[message(444)])
                client.search_messages_count.assert_not_awaited()
                self.assertNotIn('222', msg.status.edit_text.call_args.args[0])
                self.assertIn('444', msg.status.edit_text.call_args.args[0])

    async def test_empty_members_do_not_imply_access_denied(self):
        msg, client = await self.run_parser(history=[message(444)])
        client.get_chat_history.assert_not_called()
        client.search_messages_count.assert_not_awaited()
        self.assertIn('Всего: 0', msg.status.edit_text.call_args.args[0])
        self.assertIn('участники группы', msg.status.edit_text.call_args.args[0])

    async def test_large_members_list_sent_as_file(self):
        members = list(range(1000000000, 1000000400))
        msg, _ = await self.run_parser(members=members)
        file = msg.answer_document.call_args.args[0]
        self.assertEqual(file.data.decode().splitlines(), [str(uid) for uid in members] + ['Всего: 400'])
        self.assertIn('Список скамеров', msg.answer_document.call_args.kwargs['caption'])
        self.assertIn('участники группы', msg.answer_document.call_args.kwargs['caption'])

    async def test_unexpected_error_is_reported_in_same_status(self):
        msg, client = await self.run_parser(error=RuntimeError('network failure'))
        client.get_chat_history.assert_not_called()
        msg.answer.assert_awaited_once()
        self.assertIn('<blockquote>', msg.status.edit_text.call_args.args[0])
        self.assertIn('RuntimeError', msg.status.edit_text.call_args.args[0])

    async def test_repeated_flood_wait_is_visible_and_bounded(self):
        msg, client = await self.run_parser(error=FloodWait(125))
        client.get_chat_history.assert_not_called()
        msg.answer.assert_awaited_once()
        updates = [call.args[0] for call in msg.status.edit_text.await_args_list]
        self.assertTrue(any('2 мин 5 сек' in text and '<blockquote>' in text for text in updates))
        self.assertIn('Парсинг остановлен', updates[-1])
        self.assertEqual(client.get_chat_members.call_count, 4)

    async def test_search_resumes_after_flood_wait(self):
        msg, client = await self.run_parser(members=[222], search_error=FloodWait(25))
        self.assertEqual(client.search_messages_count.await_count, 2)
        msg.answer.assert_awaited_once()
        updates = [call.args[0] for call in msg.status.edit_text.await_args_list]
        self.assertTrue(any('25 сек' in text for text in updates))
        self.assertIn('Всего: 1', updates[-1])
        self.assertNotIn('FloodWait', updates[-1])

    async def test_history_resumes_from_last_message_after_flood_wait(self):
        msg, client = await self.run_parser(hidden=True, visible=False,
            history=[message(444), message(333)], history_error=FloodWait(5))
        self.assertEqual(client.get_chat_history.call_count, 2)
        client.get_chat_history.assert_called_with(-1001, limit=9, offset_id=444)
        self.assertIn('Всего: 2', msg.status.edit_text.call_args.args[0])



if __name__ == '__main__':
    unittest.main()
