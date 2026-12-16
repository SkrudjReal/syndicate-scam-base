import ast
import __future__
import html
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

ROOT = Path(__file__).resolve().parents[1]


def load_function(ids):
    tree = ast.parse((ROOT / 'core/func.py').read_text())
    node = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'tracked_chats_block')
    namespace = dict(SYNDICATE_CHATS=ids, html=SimpleNamespace(quote=html.escape))
    exec(compile(ast.Module(body=[node], type_ignores=[]), '<tracked-chats>', 'exec',
                 flags=__future__.annotations.compiler_flag), namespace)
    return namespace['tracked_chats_block']


class TrackedChatLinkTests(unittest.IsolatedAsyncioTestCase):
    async def test_aiogram_username_link_is_preferred(self):
        bot = SimpleNamespace(get_chat=AsyncMock(return_value=SimpleNamespace(
            title='<Group>', username='example_chat', invite_link='https://t.me/+invite')))
        app = SimpleNamespace(get_chat=AsyncMock())
        result = await load_function([-100123])(bot, app)
        self.assertIn('<a href="https://t.me/example_chat">&lt;Group&gt;</a>', result)
        bot.get_chat.assert_awaited_once_with(-100123)
        app.get_chat.assert_not_awaited()

    async def test_private_chat_uses_existing_invite(self):
        bot = SimpleNamespace(get_chat=AsyncMock(return_value=SimpleNamespace(
            title='Private', username=None, invite_link='https://t.me/+invite')))
        result = await load_function([-100123])(bot)
        self.assertIn('href="https://t.me/+invite"', result)

    async def test_private_chat_without_invite_uses_internal_link(self):
        bot = SimpleNamespace(get_chat=AsyncMock(return_value=SimpleNamespace(
            title='Private', username=None, invite_link=None)))
        result = await load_function([-100123])(bot)
        self.assertIn('href="https://t.me/c/123"', result)

    async def test_failed_metadata_still_has_id_link(self):
        bot = SimpleNamespace(get_chat=AsyncMock(side_effect=RuntimeError('unavailable')))
        result = await load_function([-100123])(bot)
        self.assertIn('<a href="https://t.me/c/123">-100123</a>', result)

    def test_removed_chats_are_not_tracked(self):
        tree = ast.parse((ROOT / 'core/settings.py').read_text())
        assignment = next(n for n in tree.body if isinstance(n, ast.Assign)
                          and any(isinstance(t, ast.Name) and t.id == 'SYNDICATE_CHATS' for t in n.targets))
        constants = [node for node in tree.body if isinstance(node, ast.Assign)
                     and any(isinstance(target, ast.Name) and target.id == 'SYNDICATE_CHAT_GARANT'
                             for target in node.targets)]
        from environs import Env
        from unittest.mock import patch
        namespace = {"env": Env()}
        values = {"LEGACY_SYNDICATE_CHAT_GARANT": "-11", "LEGACY_SYNDICATE_CHATS": "-12,-13,-14,-15,-16"}
        with patch.dict("os.environ", values):
            exec(compile(ast.Module(body=constants + [assignment], type_ignores=[]), '<tracked-settings>', 'exec'), namespace)
        ids = namespace['SYNDICATE_CHATS']
        self.assertIn(namespace['SYNDICATE_CHAT_GARANT'], ids)
        self.assertEqual(ids, [-11, -12, -13, -14, -15, -16])
        self.assertEqual(len(ids), 6)
