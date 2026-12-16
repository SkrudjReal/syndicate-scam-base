import ast
import __future__
import re
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from pyrogram import enums

ROOT = Path(__file__).resolve().parents[1]


def functions(path, names, namespace):
    tree = ast.parse((ROOT / path).read_text())
    nodes = [n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name in names]
    exec(compile(ast.Module(body=nodes, type_ignores=[]), path, 'exec',
                 flags=__future__.annotations.compiler_flag), namespace)
    return namespace


class ChannelTargetTests(unittest.IsolatedAsyncioTestCase):
    async def test_channel_username_and_url_resolve_without_parsing(self):
        funcs = functions('core/func.py', {'get_user', 'link_getter'}, {'re': re, 'enums': enums})
        for link in ['@example_channel', 'https://t.me/example_channel', 'example_channel']:
            with self.subTest(link=link):
                repo = SimpleNamespace(get_user=AsyncMock(return_value=None), add_data_user=AsyncMock())
                app = SimpleNamespace(get_users=AsyncMock(side_effect=ValueError('not a user')),
                                      get_chat=AsyncMock(return_value=SimpleNamespace(
                                          id=-1001234567890, title='Example channel', username='example_channel',
                                          type=enums.ChatType.CHANNEL)),
                                      join_chat=AsyncMock(), get_chat_members=AsyncMock(), get_chat_history=AsyncMock())
                target = await funcs['get_user'](repo, app, link)
                self.assertEqual(target['type'], 'channel')
                self.assertEqual(target['id'], -1001234567890)
                repo.add_data_user.assert_awaited_once_with(-1001234567890, 'Example channel', 'example_channel')
                app.join_chat.assert_not_awaited()
                app.get_chat_members.assert_not_awaited()
                app.get_chat_history.assert_not_awaited()

    async def test_cached_channel_keeps_negative_id_and_type(self):
        funcs = functions('core/func.py', {'get_user', 'link_getter'}, {'re': re, 'enums': enums})
        repo = SimpleNamespace(get_user=AsyncMock(return_value={
            'id': -1001234567890, 'full_name': 'Example channel', 'username': 'example_channel'}))
        target = await funcs['get_user'](repo, None, '-1001234567890')
        repo.get_user.assert_awaited_once_with(-1001234567890)
        self.assertEqual(target['type'], 'channel')

    async def test_negative_id_lookup_uses_id_column(self):
        tree = ast.parse((ROOT / 'core/utils/db_api/repo_users.py').read_text())
        cls = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == 'RequestsRepoUser')
        method = next(n for n in cls.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'get_user')
        ns = {}
        exec(compile(ast.Module(body=[method], type_ignores=[]), 'repo_users.py', 'exec',
                     flags=__future__.annotations.compiler_flag), ns)
        repo = SimpleNamespace(select_all=AsyncMock())
        await ns['get_user'](repo, -1001234567890)
        repo.select_all.assert_awaited_once_with('SELECT * FROM Users WHERE id=%s', (-1001234567890,))
        repo.select_all.reset_mock()
        await ns['get_user'](repo, 'Example_User')
        repo.select_all.assert_awaited_once_with('SELECT * FROM Users WHERE LOWER(username)=%s', ('example_user',))

    async def test_command_patterns_accept_channel_username(self):
        ns = {}
        exec((ROOT / 'core/data/texttriggers.py').read_text(), ns)
        for command, pattern in [('+скам', 'add_scam'), ('+скам подозр', 'add_suspicious_user'),
                                 ('+скам сотрудник', 'add_scam_partnership')]:
            for target in ['@example_channel', 'https://t.me/example_channel']:
                self.assertIsNotNone(ns[pattern].fullmatch(f'{command} {target}\nПричина'))
