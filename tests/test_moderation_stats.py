import ast
import __future__
import html
import re
import unittest
from datetime import date
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram import BaseMiddleware
from core.utils.moderation_stats import moderation_action

ROOT = Path(__file__).resolve().parents[1]


def load_nodes(path, names, namespace):
    tree = ast.parse((ROOT / path).read_text())
    nodes = [n for n in tree.body if getattr(n, 'name', None) in names]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), path, 'exec',
                 flags=__future__.annotations.compiler_flag), namespace)
    return namespace


def message(text, **kw):
    return SimpleNamespace(text=text, caption=None, **kw)


class ModerationTests(unittest.IsolatedAsyncioTestCase):
    def test_command_boundaries(self):
        for prefix in ('', '.', '!', '/', '.  ', '!          ', '/\t  '):
            for command in ('мут', 'mute', 'МУТ'):
                self.assertEqual(moderation_action(message(prefix + command + ' @example 10м')), 'mute')
            for command in ('бан', 'ban', 'глобан', 'BAN'):
                self.assertEqual(moderation_action(message(prefix + command + '\nпричина')), 'ban')
        for text in ('банан', '.банан', '.разбан', '.unmute', 'обсудим .бан',
                     '.  банан', '!          unmute', '.\nбан'):
            self.assertIsNone(moderation_action(message(text)))
        self.assertIsNone(moderation_action(message('.бан', forward_origin=object())))
        self.assertIsNone(moderation_action(message('.бан', sender_chat=object())))
        self.assertEqual(moderation_action(SimpleNamespace(text=None, caption='!mute @example')), 'mute')
        self.assertEqual(moderation_action(message('глобан\nскамер')), 'ban')
        self.assertEqual(moderation_action(message('глобан @example\nскамер')), 'ban')
        self.assertEqual(moderation_action(message('мут 123456789\nпричина')), 'mute')

    async def test_middleware_filters_and_does_not_intercept(self):
        repo = SimpleNamespace(add_data_user=AsyncMock(), add_data_msg_stats=AsyncMock(),
                               add_moderation_stats=AsyncMock())
        cur_context = AsyncMock()
        connection = SimpleNamespace(cursor=lambda *a: cur_context)
        conn_context = AsyncMock()
        conn_context.__aenter__.return_value = connection
        pool = SimpleNamespace(acquire=lambda: conn_context)
        ns = load_nodes('core/middlewares/db.py', {'DBPoolMiddleware'}, dict(
            BaseMiddleware=BaseMiddleware, DictCursor=object, get_flag=lambda *a: False,
            RequestsRepoUser=lambda cur: repo, html=SimpleNamespace(quote=html.escape),
            settings=SimpleNamespace(debug=False), SYNDICATE_CHATS=[10,20], SYNDICATE_CHAT_GARANT=20,
            SYNDICATE_ADMINS_CHAT={'admins':[1]}, moderation_action=moderation_action))
        middleware = ns['DBPoolMiddleware'](pool, None, None, None)
        for user_id, chat_id, edited, forwarded, expected in (
            (1,10,False,False,True), (2,10,False,False,False),
            (1,11,False,False,False), (1,10,True,False,False), (1,10,False,True,False),
            (1,20,False,False,True), (2,20,False,False,False),
        ):
            repo.add_moderation_stats.reset_mock()
            repo.add_data_msg_stats.reset_mock()
            msg = message('.бан @example', forward_origin=object() if forwarded else None)
            event = SimpleNamespace(message=None if edited else msg)
            data = {'event_from_user':SimpleNamespace(id=user_id,full_name='Example',username=None,is_bot=False),
                    'event_chat':SimpleNamespace(id=chat_id)}
            handler = AsyncMock(return_value='continued')
            self.assertEqual(await middleware(handler,event,data),'continued')
            handler.assert_awaited_once()
            if expected: repo.add_moderation_stats.assert_awaited_once_with(1,'ban')
            else: repo.add_moderation_stats.assert_not_awaited()
            if chat_id == 20:
                repo.add_data_msg_stats.assert_not_awaited()
            elif user_id == 1 and chat_id == 10:
                repo.add_data_msg_stats.assert_awaited_once_with(1)

    async def test_membership_refresh_replaces_snapshot_only_on_success(self):
        cache = {'admins': [7]}
        ns = load_nodes('core/settings.py', {'refresh_admin_chat_members'}, dict(
            SYNDICATE_ADMINS_CHAT=cache, ADMIN_CHAT=123,
            logger=SimpleNamespace(info=lambda *args: None, exception=lambda *args: None)))

        async def members(chat):
            self.assertEqual(chat, 123)
            yield SimpleNamespace(user=SimpleNamespace(id=42))

        async def broken(chat):
            yield SimpleNamespace(user=SimpleNamespace(id=7))
            raise RuntimeError('interrupted')

        for fetch in (members, broken):
            await ns['refresh_admin_chat_members'](SimpleNamespace(get_chat_members=fetch))
            self.assertEqual(cache['admins'], [42])

    async def test_latest_role_change_controls_project_badge(self):
        ns = load_nodes('core/utils/db_api/repo_users.py', {'RequestsRepoUser'}, dict(
            dataclass=lambda cls: cls))
        repo = ns['RequestsRepoUser']()
        repo.select_one = AsyncMock(side_effect=[None, 'remove_scamdb_admin', 'add_scamdb_admin'])
        self.assertFalse(await repo.was_admin_removed(42))
        self.assertTrue(await repo.was_admin_removed(42))
        self.assertFalse(await repo.was_admin_removed(42))
        query, target = repo.select_one.await_args.args
        self.assertIn('ORDER BY id DESC LIMIT 1', query)
        self.assertEqual(target, 42)

    async def test_repository_uses_calendar_day_and_whitelisted_counter(self):
        ns = load_nodes('core/utils/db_api/repo_users.py', {'RequestsRepoUser'}, dict(
            dataclass=lambda cls:cls, _moscow_today=lambda:date(2026,12,11)))
        repo = ns['RequestsRepoUser']()
        repo._execute = AsyncMock()
        for action,column in [('ban','ban_count'),('mute','mute_count')]:
            await repo.add_moderation_stats(1,action)
            sql,params = repo._execute.call_args.args
            self.assertIn(f'{column}={column}+1',sql)
            self.assertEqual(params,(date(2026,12,11),1))
        with self.assertRaises(KeyError): await repo.add_moderation_stats(1,'DROP TABLE')
        repo.select_all = AsyncMock()
        await repo.get_admin_stats()
        self.assertIn('history.ban_count',repo.select_all.call_args.args[0])
        # Period query reads and sums the same daily counters.
        ns['_moscow_today'] = lambda:date(2026,12,11)
        from datetime import timedelta
        ns['timedelta'] = timedelta
        await repo.get_admin_stats_period(7)
        self.assertIn('SUM(history.mute_count)',repo.select_all.call_args.args[0])

    async def test_report_includes_moderation_only_member_and_filters_outsiders(self):
        ns = load_nodes('core/func.py', {'admin_stats_text'}, dict(
            html=SimpleNamespace(quote=html.escape), tracked_chats_block=AsyncMock(return_value='')))
        stats = [dict(user_id=1,full_name='Example',msg_count=0,add_scammers_count=0,ban_count=3,mute_count=2),
                 dict(user_id=2,full_name='Outsider',msg_count=99,add_scammers_count=0)]
        text = await ns['admin_stats_text'](stats,'Report',member_ids={1})
        self.assertIn('3 банов / 2 мутов',text)
        self.assertNotIn('Outsider',text)

    async def test_additive_schema_migration_only_adds_missing_columns(self):
        ns = load_nodes('core/utils/db_api/create_database.py', {'db_settings_up'}, {})
        for columns,expected in [([],2),([('ban_count',)],1),([('ban_count',),('mute_count',)],0)]:
            cur = AsyncMock()
            cur.fetchall.side_effect = [[('uq_report_message',)], columns]
            cursor_context = AsyncMock()
            cursor_context.__aenter__.return_value = cur
            connection = SimpleNamespace(cursor=lambda:cursor_context)
            conn_context = AsyncMock()
            conn_context.__aenter__.return_value = connection
            await ns['db_settings_up'](SimpleNamespace(acquire=lambda:conn_context))
            alters = [c.args[0] for c in cur.execute.call_args_list if c.args[0].startswith('ALTER TABLE')]
            self.assertEqual(len(alters),expected)
            self.assertTrue(all('DEFAULT 0' in sql for sql in alters))
