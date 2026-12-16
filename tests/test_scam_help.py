import ast
from xml.etree import ElementTree
import __future__
import runpy
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from aiogram import F, Router

ROOT = Path(__file__).resolve().parents[1]
TRIGGERS = SimpleNamespace(**runpy.run_path(str(ROOT / 'core/data/texttriggers.py')))
TRICKS = runpy.run_path(str(ROOT / 'core/data/tricks/tricks.py'))['tricks']


class ScamHelpTests(unittest.IsolatedAsyncioTestCase):
    async def test_aliases_route_to_help_and_return_the_command_catalogue(self):
        tree = ast.parse((ROOT / 'core/handlers/admin/addions.py').read_text())
        nodes = [node for node in tree.body if isinstance(node, ast.AsyncFunctionDef)
                 and node.name == 'cmd_help']
        namespace = dict(router=Router(), F=F, trg=TRIGGERS, tricks=TRICKS)
        exec(compile(ast.Module(body=nodes, type_ignores=[]), 'cmd_help', 'exec',
                     flags=__future__.annotations.compiler_flag), namespace)
        aliases = (
            'Хелп', '!скам помощь', 'помощь', '.помощь', '/help', 'скам хелп',
            '/scam_help', 'скам помощь', 'скам команды',
            '/help@scambasenft_bot', '/scam_help@scambasenft_bot',
            '/scam_help@syndicat_scam_db_bot', '.СКАМ ХЕЛП', 'помощь  ',
        )
        for alias in aliases:
            with self.subTest(alias=alias):
                msg = SimpleNamespace(text=alias, answer=AsyncMock())
                matched, _ = await namespace['router'].message.handlers[0].check(msg)
                self.assertTrue(matched)
                await namespace['cmd_help'](msg, None, None, None)
                text = TRICKS['addions']['cmd_help']
                msg.answer.assert_awaited_once_with(text, disable_web_page_preview=True)
                self.assertLessEqual(len(text.encode('utf-16-le')) // 2, 4096)
                markup = text.replace('<blockquote expandable>', '<blockquote>')
                root = ElementTree.fromstring(f'<root>{markup}</root>')
                self.assertEqual(len(root.findall('blockquote')), 6)
                for removed in ('!гаранты', '/anti_crash', 'поддержка', '/status', '/info', '/start'):
                    self.assertNotIn(removed, text.lower())

    async def test_regular_text_and_commands_for_other_bots_do_not_match(self):
        for text in ('нужна помощь', '/help@another_bot', 'скам хелп текст', '/helper'):
            with self.subTest(text=text):
                self.assertIsNone(TRIGGERS.help_cmd.fullmatch(text))
