import unittest
import importlib.util
import re
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock
from core.data import texttriggers as trg
from core.utils.command_syntax import command_syntax_error, RULES
spec = importlib.util.spec_from_file_location('syntax_middleware', Path(__file__).resolve().parents[1] / 'core/middlewares/command_syntax.py')
module = importlib.util.module_from_spec(spec)
spec.loader.exec_module(module)
CommandSyntaxMiddleware = module.CommandSyntaxMiddleware


def message(text, reply=None):
    return SimpleNamespace(text=text, caption=None, reply_to_message=reply,
                           answer=AsyncMock(), forward_origin=None, sender_chat=None)


class CommandSyntaxTests(unittest.IsolatedAsyncioTestCase):
    def test_parser_valid_arguments(self):
        for text,limit,url in [
            ('скампарс чат https://t.me/+AbCdEfGhIjKlMnOp',None,'https://t.me/+AbCdEfGhIjKlMnOp'),
            ('скампарс чат 1 https://t.me/+AbCdEfGhIjKlMnOp','1','https://t.me/+AbCdEfGhIjKlMnOp'),
            ('+скампарс чат 500 https://t.me/example_chat','500','https://t.me/example_chat'),
            ('.скампарс чат https://t.me/joinchat/invite_hash',None,'https://t.me/joinchat/invite_hash'),
        ]:
            with self.subTest(text=text):
                match=trg.chat_scammers_pars.fullmatch(text)
                self.assertIsNotNone(match)
                self.assertEqual(match['chat_link'],url)
                self.assertEqual(match['limit'],limit)
                self.assertIsNone(command_syntax_error(message(text)))

    async def test_invalid_parser_never_reaches_external_handler(self):
        for text in ['скампарс чат https://t.me/+AbCdEfGhIjKlMnOp 1',
                     'скампарс чат 1', 'скампарс чат 1 1', 'скампарс чат',
                     'скампарс чат https://t.me/', 'скампарс чат https://t.me/123',
                     'скампарс чат https://t.me/example/123',
                     'скампарс чат https://evil.example/t.me/example',
                     'скампарс чат 0 https://t.me/example',
                     'скампарс чат 1000001 https://t.me/example',
                     'скампарс чат https://t.me/+abc extra',
                     'скампарс https://t.me/example']:
            with self.subTest(text=text):
                msg=message(text)
                handler=AsyncMock()
                await CommandSyntaxMiddleware()(handler,SimpleNamespace(message=msg),{})
                handler.assert_not_awaited()
                msg.answer.assert_awaited_once()
                output=msg.answer.call_args.args[0]
                self.assertIn('<blockquote><code>',output)
                self.assertIn('скампарс чат 5000 https://t.me/+invite_hash',output)

    def test_all_trigger_commands_have_usage_rules(self):
        patterns={id(pattern) for _,pattern,_ in RULES}
        for name,value in vars(trg).items():
            if isinstance(value, re.Pattern):
                self.assertIn(id(value),patterns,name)

    def test_malformed_commands_have_consistent_usage(self):
        for text in ['+скам @example','+скам аи @!broken','-скам 1',
                     '+скам подозр nonsense','+скам сотрудник nonsense',
                     '+синди партнер nonsense','+админ nonsense',
                     'скам стата 0','скам стата 7 rubbish','скам помощь extra',
                     '.апрув 123','.пересыл 123','.линк extra','.спин extra',
                     '.текст','.сдел extra','!рестарт extra','чек 1',
                     '+стафф текст','скам заявки extra','админлист extra',
                     '/help extra','/unknown','/ai_img extra','/anti_crash extra']:
            with self.subTest(text=text):
                result=command_syntax_error(message(text))
                self.assertIsNotNone(result)
                self.assertIn('<blockquote><code>',result)

    async def test_valid_existing_commands_free_context_and_other_bots_pass(self):
        for text in ['+скам @example\nпричина','+скам аи @example контекст\nещё контекст',
                     'скам стата 3','/help@scambasenft_bot','скам лс',
                     '.линк','.текст привет','/ai проверь чек 212 рублей',
                     '/start payload','/status 123456','/help@other_bot',
                     'обычный разговор','!mute @example','/ban@other_bot 123']:
            with self.subTest(text=text):
                msg=message(text)
                handler=AsyncMock(return_value='passed')
                result=await CommandSyntaxMiddleware()(handler,SimpleNamespace(message=msg),{})
                self.assertEqual(result,'passed')
                msg.answer.assert_not_awaited()
        self.assertIsNone(command_syntax_error(message('+скам аи\nконтекст',reply=object())))
        self.assertIsNone(command_syntax_error(message('чек',reply=object())))

    def test_forwarded_commands_are_ignored(self):
        msg=message('скампарс чат 1')
        msg.forward_origin=object()
        self.assertIsNone(command_syntax_error(msg))
