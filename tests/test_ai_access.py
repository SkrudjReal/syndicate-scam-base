import ast
import __future__
import importlib.util
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from core.utils.ai_access import require_ai_access

ROOT=Path(__file__).resolve().parents[1]


def actor():
    return SimpleNamespace(from_user=SimpleNamespace(id=1,is_bot=False),sender_chat=None,answer=AsyncMock())


class AiAccessTests(unittest.IsolatedAsyncioTestCase):
    async def test_only_current_chat_members_can_use_general_ai(self):
        for status,is_member,expected in [('member',False,True),('administrator',False,True),
            ('creator',False,True),('restricted',True,True),('restricted',False,False),
            ('left',False,False),('kicked',False,False)]:
            with self.subTest(status=status,is_member=is_member):
                bot=SimpleNamespace(get_chat_member=AsyncMock(return_value=SimpleNamespace(status=status,is_member=is_member)))
                msg=actor()
                self.assertEqual(await require_ai_access(msg,bot,admin_chat_id=-100123),expected)
                bot.get_chat_member.assert_awaited_once_with(-100123,1)

    async def test_chat_membership_errors_fail_closed(self):
        bot=SimpleNamespace(get_chat_member=AsyncMock(side_effect=RuntimeError('private response')))
        msg=actor()
        self.assertFalse(await require_ai_access(msg,bot,admin_chat_id=123))
        self.assertNotIn('private response',msg.answer.call_args.args[0])

    async def test_scam_alias_requires_database_admin_not_just_chat_member(self):
        for rows,expected in [([],False),([{'user_id':2}],False),([{'user_id':1}],True)]:
            repo=SimpleNamespace(get_scamdb_admins=AsyncMock(return_value=rows))
            bot=SimpleNamespace(get_chat_member=AsyncMock(return_value=SimpleNamespace(status='member')))
            self.assertEqual(await require_ai_access(actor(),bot,repo,scam_admin=True),expected)
            bot.get_chat_member.assert_not_awaited()

    async def test_missing_user_channel_and_bot_cannot_use_ai(self):
        for msg in [SimpleNamespace(from_user=None),
                    SimpleNamespace(from_user=SimpleNamespace(id=1,is_bot=True)),
                    SimpleNamespace(from_user=SimpleNamespace(id=1),sender_chat=object())]:
            bot=SimpleNamespace(get_chat_member=AsyncMock())
            self.assertFalse(await require_ai_access(msg,bot,admin_chat_id=123))
            bot.get_chat_member.assert_not_awaited()

    async def test_ai_and_image_handlers_reject_before_analysis_or_generation(self):
        tree=ast.parse((ROOT/'core/handlers/admin/addions.py').read_text())
        nodes=[n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name in {'ai_chat_reply','ai_generate_image'}]
        for node in nodes:node.decorator_list=[]
        analysis=AsyncMock();generation=AsyncMock()
        ns={'handle_scam_ai':analysis,'MikuImageGenerator':SimpleNamespace(generate=generation)}
        exec(compile(ast.Module(body=nodes,type_ignores=[]),'ai_handlers','exec',flags=__future__.annotations.compiler_flag),ns)
        with patch('core.utils.ai_access.require_ai_access',AsyncMock(return_value=False)):
            msg=actor()
            await ns['ai_chat_reply'](msg,object(),object(),object())
            await ns['ai_generate_image'](msg,object(),object())
        msg.answer.assert_not_awaited()
        analysis.assert_not_awaited()
        generation.assert_not_awaited()

    async def test_metadata_alias_and_slash_both_require_admin_chat_membership(self):
        spec=importlib.util.spec_from_file_location('access_metadata_adapter',ROOT/'core/handlers/admin/ai_check.py')
        module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
        for text in ('/ai_check','скам аи','.скам аи','/скам аи'):
            msg=actor();msg.text=text;msg.caption=None
            bot=SimpleNamespace(download=AsyncMock())
            repo=object()
            with patch.object(module,'require_ai_access',AsyncMock(return_value=False)) as access, \
                 patch.object(module,'verify_provenance',AsyncMock()) as verify:
                await module.ai_check(msg,bot,repo_users=repo)
                access.assert_awaited_once_with(msg,bot,repo)
                verify.assert_not_awaited()
            bot.download.assert_not_awaited()
            msg.answer.assert_not_awaited()
