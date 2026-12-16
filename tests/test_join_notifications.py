import ast
import asyncio
import unittest
import logging
from time import monotonic
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from cachetools import TTLCache
from aiogram import html
from pyrogram import enums, raw, utils
from pyrogram.errors import UserNotParticipant, ChannelPrivate, FloodWait


def load_handler():
    path = Path(__file__).resolve().parents[1] / 'core/service/join_notifications.py'
    tree = ast.parse(path.read_text())
    nodes = [n for n in tree.body if isinstance(n, ast.ClassDef)
             or isinstance(n, ast.Assign) and any(isinstance(t, ast.Name) and t.id == '_ACTIVE_MEMBER_STATUSES' for t in n.targets)]
    namespace = dict(TTLCache=TTLCache, monotonic=monotonic, html=html, enums=enums, raw=raw, utils=utils,
                     UserNotParticipant=UserNotParticipant, ChannelPrivate=ChannelPrivate,
                     FloodWait=FloodWait, ADMIN_CHAT=-100999, logger=logging.getLogger(__name__))
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(path), 'exec',
                 flags=__import__('__future__').annotations.compiler_flag), namespace)
    return namespace['JoinNotificationHandler']


class JoinNotificationsTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.bot = SimpleNamespace(send_message=AsyncMock())
        self.handler = load_handler()(self.bot, 123)
        self.chat = SimpleNamespace(id=-1000000000456, title='<group>')
        self.handler.track_request(self.chat)
        self.app = SimpleNamespace(get_chat_member=AsyncMock(return_value=SimpleNamespace(
            status=enums.ChatMemberStatus.MEMBER)))

    async def test_poll_detects_approval_without_service_message(self):
        await self.handler.check_pending(self.app)
        self.bot.send_message.assert_awaited_once()
        self.assertIn('&lt;group&gt;', self.bot.send_message.call_args.args[1])
        self.assertNotIn(self.chat.id, self.handler.pending_chats)
        await self.handler.check_pending(self.app)
        self.bot.send_message.assert_awaited_once()

    async def test_pending_request_does_not_notify(self):
        self.app.get_chat_member.side_effect = UserNotParticipant()
        await self.handler.check_pending(self.app)
        self.bot.send_message.assert_not_awaited()
        self.assertIn(self.chat.id, self.handler.pending_chats)

    async def test_raw_channel_update_detects_approval(self):
        await self.handler.on_raw_update(self.app, raw.types.UpdateChannel(channel_id=456), {}, {})
        self.bot.send_message.assert_awaited_once()

    async def test_failed_notification_remains_pending_for_retry(self):
        self.bot.send_message.side_effect = RuntimeError('send failed')
        with self.assertLogs(__name__, level='ERROR'):
            await self.handler.check_pending(self.app)
        self.assertIn(self.chat.id, self.handler.pending_chats)
        self.bot.send_message.side_effect = None
        self.assertNotIn(self.chat.id, self.handler._notifying)
        await self.handler.check_pending(self.app)
        self.assertNotIn(self.chat.id, self.handler.pending_chats)

    async def test_flood_wait_keeps_request_for_next_poll(self):
        self.app.get_chat_member.side_effect = FloodWait(30)
        await self.handler.check_pending(self.app)
        self.bot.send_message.assert_not_awaited()
        self.assertIn(self.chat.id, self.handler.pending_chats)

    async def test_service_event_and_poll_do_not_duplicate(self):
        await self.handler._notify(self.chat)
        await self.handler.check_pending(self.app)
        await self.handler._notify(self.chat)
        self.bot.send_message.assert_awaited_once()

    async def test_original_command_and_invite_link_survive_service_event(self):
        command = '.скампарс чат 500 https://t.me/+example'
        self.handler.track_request(self.chat, command=command, chat_link='https://t.me/+example')
        event_chat = SimpleNamespace(id=self.chat.id, title='GUALA & CHAT')
        await self.handler.on_new_chat_members(None, SimpleNamespace(
            chat=event_chat, new_chat_members=[SimpleNamespace(id=123)]))
        text = self.bot.send_message.call_args.args[1]
        self.assertIn('<a href="https://t.me/+example"><b>GUALA &amp; CHAT</b></a>', text)
        self.assertIn('<blockquote><code>' + command + '</code></blockquote>', text)
        self.assertNotIn(self.chat.id, self.handler._request_context)

    async def test_command_is_escaped_and_retained_after_failed_notification(self):
        self.handler.track_request(self.chat, command='скампарс чат <test>', chat_link='https://t.me/example')
        self.bot.send_message.side_effect = RuntimeError('send failed')
        with self.assertLogs(__name__, level='ERROR'):
            await self.handler.check_pending(self.app)
        self.bot.send_message.side_effect = None
        await self.handler.check_pending(self.app)
        self.assertIn('<code>скампарс чат &lt;test&gt;</code>', self.bot.send_message.call_args.args[1])

    async def test_untracked_join_has_chat_link_without_invented_command(self):
        await self.handler._notify(SimpleNamespace(id=-100123, title='Public', username='example'))
        text = self.bot.send_message.call_args.args[1]
        self.assertIn('href="https://t.me/example"', text)
        self.assertNotIn('<code>', text)

    async def test_invite_preview_without_id_keeps_previous_limit_and_link(self):
        self.handler.pending_chats.clear()
        command = 'скампарс чат 500 https://t.me/+example'
        preview = SimpleNamespace(id=None, title='Test')
        self.handler.track_request(preview, command=command, chat_link='https://t.me/+example')
        self.app.get_chat = AsyncMock(return_value=self.chat)
        await self.handler.check_pending(self.app)
        self.app.get_chat_member.assert_awaited_with(self.chat.id, 123)
        text = self.bot.send_message.call_args.args[1]
        self.assertIn('<blockquote><code>' + command + '</code></blockquote>', text)
        self.assertNotIn('https://t.me/+example', self.handler.pending_chats)

    async def test_join_event_before_request_sent_response_keeps_command(self):
        command = 'скампарс чат 1 https://t.me/+example'
        preview = SimpleNamespace(id=None, title='Test')
        self.handler.remember_command(preview, command=command, chat_link='https://t.me/+example')
        self.app.get_chat = AsyncMock(return_value=self.chat)
        await self.handler.on_new_chat_members(self.app, SimpleNamespace(
            chat=self.chat, new_chat_members=[SimpleNamespace(id=123)]))
        text = self.bot.send_message.call_args.args[1]
        self.assertIn('<blockquote><code>' + command + '</code></blockquote>', text)

    async def test_concurrent_service_and_participant_events_send_one_notification(self):
        self.handler.pending_chats.clear()
        command = 'скампарс чат 1 https://t.me/+example'
        self.handler.track_request(SimpleNamespace(id=None, title='Test'),
                                   command=command, chat_link='https://t.me/+example')
        async def resolve(_link):
            await asyncio.sleep(0)
            return self.chat
        async def send(*args, **kwargs):
            await asyncio.sleep(0)
        self.app.get_chat = AsyncMock(side_effect=resolve)
        self.bot.send_message.side_effect = send
        service = SimpleNamespace(chat=self.chat, new_chat_members=[SimpleNamespace(id=123)])
        participant = SimpleNamespace(chat=self.chat, old_chat_member=None,
            new_chat_member=SimpleNamespace(user=SimpleNamespace(id=123), status=enums.ChatMemberStatus.MEMBER))
        await asyncio.gather(self.handler.on_new_chat_members(self.app, service),
                             self.handler.on_chat_member_updated(self.app, participant),
                             self.handler.check_pending(self.app))
        self.bot.send_message.assert_awaited_once()
        self.assertIn('<blockquote><code>' + command + '</code></blockquote>', self.bot.send_message.call_args.args[1])

    async def test_lookup_failure_releases_notification_reservation(self):
        self.handler.pending_chats.clear()
        command = 'скампарс чат 1 https://t.me/+example'
        self.handler.track_request(SimpleNamespace(id=None, title='Test'),
                                   command=command, chat_link='https://t.me/+example')
        self.app.get_chat = AsyncMock(side_effect=RuntimeError('lookup failed'))
        with self.assertRaises(RuntimeError):
            await self.handler._notify(self.chat, client=self.app)
        self.assertNotIn(self.chat.id, self.handler._notifying)
        self.bot.send_message.assert_not_awaited()
        self.app.get_chat.side_effect = None
        self.app.get_chat.return_value = self.chat
        await self.handler._notify(self.chat, client=self.app)
        self.bot.send_message.assert_awaited_once()
