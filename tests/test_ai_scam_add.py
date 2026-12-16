"""Exercise the real handler with isolated DB/API/Telegram boundaries."""
import ast
import __future__
import logging
import random
import re
import runpy
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from aiogram import F, Router, html
from core.utils.scam_ai import media_file, ADMIN_REASON_FALLBACK

ROOT = Path(__file__).resolve().parents[1]
TRIGGERS = SimpleNamespace(**runpy.run_path(str(ROOT / 'core/data/texttriggers.py')))
TRICKS = runpy.run_path(str(ROOT / 'core/data/tricks/tricks.py'))['tricks']


def load_handler():
    tree = ast.parse((ROOT / 'core/handlers/admin/addions.py').read_text())
    nodes = [node for node in tree.body if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
             and node.name in {'add_scam', '_msg_command_text'}]
    namespace = dict(
        router=Router(), F=F, trg=TRIGGERS, tricks=TRICKS, html=html, re=re,
        logging=logging, random=random, asyncio=SimpleNamespace(sleep=AsyncMock()),
        SYNDICATE_ADMINS_CHAT={'admins': []}, SYNDICATE_SYNDIBASE=-10099,
        GLOBAN_GIVE_CHAT=-10088, COMMAND_LOG_CHAT_ID=-10077,
        settings=SimpleNamespace(bots=SimpleNamespace(reserve_chat_id=-10066)),
        ADMIN_REASON_FALLBACK=ADMIN_REASON_FALLBACK,
        media_file=media_file, _log_admin_action=AsyncMock(),
        analyze_message=AsyncMock(return_value=({'verdict': 'supports_scam',
            'reason': 'После оплаты отказался передать NFT', 'facts': ['Отказ после оплаты'], 'missing': []},
            ['Видео 1: обработано 19 кадров с шагом 500 мс.', 'Видео 1: Речь распознана через Whisper.'])),
        func=SimpleNamespace(
            is_scam_admin=AsyncMock(return_value=True),
            get_user=AsyncMock(return_value={'id': 42, 'full_name': 'Target', 'username': 'example_user'}),
            link_getter=Mock(return_value='example_user'),
            entity_create=Mock(side_effect=lambda uid, name: str(name)),
            entity_create_consider_username=Mock(return_value='Target'),
            send_reserve_proofs=AsyncMock(return_value='reserved proofs'),
            send_admin_command_log=AsyncMock(),
        ),
    )
    exec(compile(ast.Module(body=nodes, type_ignores=[]), str(ROOT / 'core/handlers/admin/addions.py'),
                 'exec', flags=__future__.annotations.compiler_flag), namespace)
    return namespace


def message(text='+скам аи @example_user', *, caption=None, reply=None):
    return SimpleNamespace(
        from_user=SimpleNamespace(id=1, full_name='Admin'), sender_chat=None,
        text=text, caption=caption, chat=SimpleNamespace(id=5), message_id=10,
        reply_to_message=reply, photo=None, document=None,
        media_group_id=None,
        get_url=Mock(return_value='https://t.me/example_chat/10'), answer=AsyncMock(),
    )


def repo():
    return SimpleNamespace(
        get_scamdb_admins=AsyncMock(return_value=[{'user_id':1}]),
        get_partnership=AsyncMock(return_value=None), get_exclusion_user=AsyncMock(return_value=None),
        get_scam_partnership=AsyncMock(return_value=None), get_scamlist=AsyncMock(return_value=[]),
        check_scam=AsyncMock(return_value=None), add_scam_report=AsyncMock(),
        update_admin_score=AsyncMock(), add_data_scammer_stats=AsyncMock(),
        mark_scam_reports_checked_for_user=AsyncMock(),
    )


class AiScamAddTests(unittest.IsolatedAsyncioTestCase):
    async def invoke(self, msg, ns=None, database=None):
        ns = ns or load_handler()
        database = database or repo()
        await ns['add_scam'](msg, SimpleNamespace(), database, SimpleNamespace(), SimpleNamespace(), SimpleNamespace())
        return ns, database

    async def test_ai_text_and_caption_route_without_overriding_manual_route(self):
        ns = load_handler()
        for msg in (message(), message(None, caption='+скам аи @example_user')):
            matches = [await handler.check(msg) for handler in ns['router'].message.handlers]
            self.assertEqual(sum(bool(ok) for ok, _ in matches), 1)
        manual = message('+скам @example_user\nРучная причина')
        matches = [await handler.check(manual) for handler in ns['router'].message.handlers]
        self.assertEqual(sum(bool(ok) for ok, _ in matches), 1)

    async def test_explicit_username_and_plain_or_prefixed_ids(self):
        for target in ('@example_user', '123456789', '@123456789', 'https://t.me/example_user'):
            msg = message('+скам аи ' + target)
            ns, database = await self.invoke(msg)
            self.assertEqual(ns['func'].get_user.call_args.args[2], target)
            self.assertEqual(database.add_scam_report.call_args.args[1], 'После оплаты отказался передать NFT')
            self.assertEqual(database.add_scam_report.call_args.args[2], 1)
            self.assertNotIn('сформирована GPT', msg.answer.call_args.args[0])
            self.assertNotIn('Видео 1:', msg.answer.call_args.args[0])
            self.assertNotIn('Whisper', msg.answer.call_args.args[0])
            ns['_log_admin_action'].assert_awaited_once()
            database.add_data_scammer_stats.assert_awaited_once_with(1)

    async def test_reply_selects_author_and_preserves_proofs(self):
        replied = message('Продавец отказывается передать NFT')
        replied.from_user.id = 42
        msg = message('+скам аи', reply=replied)
        ns, database = await self.invoke(msg)
        self.assertEqual(ns['func'].get_user.call_args.args[2], 42)
        ns['func'].send_reserve_proofs.assert_awaited_once()
        self.assertEqual(database.add_scam_report.call_args.args[4], 'reserved proofs')
        self.assertEqual(ns['analyze_message'].call_args.kwargs['user_text'], '')

    async def test_caption_photo_has_own_proof_and_reserve_source(self):
        msg = message(None, caption='+скам аи @example_user')
        msg.photo = [SimpleNamespace(file_id='photo')]
        ns, database = await self.invoke(msg)
        self.assertIs(ns['func'].send_reserve_proofs.call_args.kwargs['source_message'], msg)
        self.assertIn('https://t.me/example_chat/10', database.add_scam_report.call_args.args[3])

    async def test_non_admin_cannot_analyze_or_write(self):
        ns = load_handler()
        ns['func'].is_scam_admin.return_value = False
        _, database = await self.invoke(message(), ns)
        ns['analyze_message'].assert_not_awaited()
        ns['func'].get_user.assert_not_awaited()
        database.add_scam_report.assert_not_awaited()

    async def test_protected_targets_stop_before_api_or_write(self):
        for protection in ('admin', 'partner', 'exclusion'):
            ns, database = load_handler(), repo()
            if protection == 'admin':
                ns['SYNDICATE_ADMINS_CHAT']['admins'] = [42]
            elif protection == 'partner':
                database.get_partnership.return_value = {'id': 42}
            else:
                database.get_exclusion_user.return_value = {'id': 42}
            await self.invoke(message(), ns, database)
            ns['analyze_message'].assert_not_awaited()
            database.add_scam_report.assert_not_awaited()

    async def test_existing_record_is_not_overwritten_or_analyzed(self):
        ns, database = load_handler(), repo()
        database.get_scamlist.return_value = [{'id': 42}]
        database.check_scam.return_value = {'reason': 'Existing reason', 'proofs': 'Existing proofs'}
        await self.invoke(message(), ns, database)
        ns['analyze_message'].assert_not_awaited()
        database.add_scam_report.assert_not_awaited()

    async def test_insufficient_evidence_still_adds_admin_reason(self):
        ns = load_handler()
        ns['analyze_message'].return_value = ({'verdict': 'insufficient', 'reason': None,
            'facts': ['Только жалоба'], 'missing': ['Нет подтверждения оплаты']}, [])
        msg = message()
        _, database = await self.invoke(msg, ns)
        self.assertEqual(database.add_scam_report.call_args.args[1], ADMIN_REASON_FALLBACK)
        self.assertNotIn('Запись не добавлена', msg.answer.call_args.args[0])
        self.assertIn(ADMIN_REASON_FALLBACK, msg.answer.call_args.args[0])
        self.assertIs(ns['analyze_message'].call_args.kwargs['for_insertion'], True)

    async def test_generated_suspicion_keeps_cautious_reason(self):
        ns = load_handler()
        reason = 'Подозрение на подмену гаранта, личность не подтверждена'
        ns['analyze_message'].return_value = ({'verdict': 'suspicious', 'reason': reason, 'facts': [], 'missing': []}, [])
        _, database = await self.invoke(message(), ns)
        self.assertEqual(database.add_scam_report.call_args.args[1], reason)

    async def test_api_failure_still_adds_without_leaking_provider_body(self):
        ns = load_handler()
        ns['analyze_message'].side_effect = RuntimeError('private provider response')
        msg = message()
        _, database = await self.invoke(msg, ns)
        self.assertEqual(database.add_scam_report.call_args.args[1], ADMIN_REASON_FALLBACK)
        self.assertNotIn('private provider', msg.answer.call_args.args[0])

    async def test_insufficient_verdict_preserves_nonempty_editor_reason(self):
        ns = load_handler()
        reason = 'По заявлению: выступал гарантом, обязательства не выполнены'
        ns['analyze_message'].return_value = ({'verdict': 'insufficient', 'reason': reason, 'facts': [], 'missing': []}, [])
        _, database = await self.invoke(message(), ns)
        self.assertEqual(database.add_scam_report.call_args.args[1], reason)

    async def test_text_file_caption_has_proof_and_reserve_source(self):
        msg = message(None, caption='+скам аи @example_user')
        msg.document = SimpleNamespace(file_id='text-file', file_name='proofs.txt', mime_type='text/plain')
        ns, database = await self.invoke(msg)
        self.assertIs(ns['func'].send_reserve_proofs.call_args.kwargs['source_message'], msg)
        self.assertIn('https://t.me/example_chat/10', database.add_scam_report.call_args.args[3])

    async def test_reserve_archive_failure_does_not_cancel_admin_insertion(self):
        ns = load_handler()
        ns['func'].send_reserve_proofs.side_effect = RuntimeError('private archive response')
        msg = message(reply=message('Материалы сделки'))
        _, database = await self.invoke(msg, ns)
        args = database.add_scam_report.call_args.args
        self.assertEqual(args[3], args[4])
        self.assertIn('Резервная копия пруфов недоступна', msg.answer.call_args.args[0])
        self.assertNotIn('private archive', msg.answer.call_args.args[0])

    async def test_missing_target_is_not_accepted(self):
        msg = message('+скам аи')
        ns, database = await self.invoke(msg)
        ns['analyze_message'].assert_not_awaited()
        database.add_scam_report.assert_not_awaited()

    async def test_inline_and_multiline_context_is_passed_separately_from_target(self):
        for separator in (' ', '\n', '\r\n'):
            context = 'чек на 212 рублей есть\nфейк гарант @escrow_case'
            msg = message('+скам аи @example_user' + separator + context)
            ns, database = await self.invoke(msg)
            self.assertEqual(ns['func'].get_user.call_args.args[2], '@example_user')
            self.assertEqual(ns['analyze_message'].call_args.kwargs['user_text'], context)
            self.assertEqual(database.add_scam_report.call_args.args[1], 'После оплаты отказался передать NFT')
            matches = [await handler.check(msg) for handler in ns['router'].message.handlers]
            self.assertEqual(sum(bool(ok) for ok, _ in matches), 1)

    async def test_context_after_id_and_in_media_caption(self):
        for target in ('123456789', '@123456789', 'https://t.me/example_user'):
            msg = message(None, caption='+скам аи ' + target + '\nчек на 212 рублей есть')
            msg.photo = [SimpleNamespace(file_id='photo')]
            ns, database = await self.invoke(msg)
            self.assertEqual(ns['func'].get_user.call_args.args[2], target)
            self.assertEqual(ns['analyze_message'].call_args.kwargs['user_text'], 'чек на 212 рублей есть')
            database.add_scam_report.assert_awaited_once()

    async def test_reply_context_without_explicit_target_uses_reply_author(self):
        replied = message('Пруфы')
        replied.from_user.id = 42
        msg = message('+скам аи\nчек есть, сумма 212 рублей', reply=replied)
        ns, database = await self.invoke(msg)
        self.assertEqual(ns['func'].get_user.call_args.args[2], 42)
        self.assertEqual(ns['analyze_message'].call_args.kwargs['user_text'], 'чек есть, сумма 212 рублей')
        database.add_scam_report.assert_awaited_once()

    async def test_invalid_explicit_target_cannot_fall_back_to_reply_author(self):
        for target in ('@abc', '@' + 'x' * 33, '123456789012345', 'https://t.me/@invalid'):
            msg = message('+скам аи ' + target + ' чек есть', reply=message('Пруфы'))
            ns, database = await self.invoke(msg)
            ns['func'].get_user.assert_not_awaited()
            ns['analyze_message'].assert_not_awaited()
            database.add_scam_report.assert_not_awaited()
            self.assertIn('Некорректная цель', msg.answer.call_args.args[0])

    async def test_manual_reason_uses_existing_flow_without_gpt(self):
        msg = message('+скам @example_user\nРучная причина')
        ns, database = await self.invoke(msg)
        ns['analyze_message'].assert_not_awaited()
        self.assertEqual(database.add_scam_report.call_args.args[1], 'Ручная причина')

    async def test_caption_album_is_archived_in_full_using_source_message(self):
        tree = ast.parse((ROOT / 'core/func.py').read_text())
        function = next(node for node in tree.body if isinstance(node, ast.AsyncFunctionDef)
                        and node.name == 'send_reserve_proofs')
        namespace = dict(html=html, asyncio=SimpleNamespace(sleep=AsyncMock()),
                         entity_create=lambda uid, name: name,
                         build_message_link=lambda chat, mid: f'https://t.me/{chat}/{mid}',
                         SYNDIBASE_PROOFS_CHAT_USERNAME='example_proofs')
        exec(compile(ast.Module(body=[function], type_ignores=[]), str(ROOT / 'core/func.py'),
                     'exec', flags=__future__.annotations.compiler_flag), namespace)
        msg = message(None, caption='+скам аи @example_user')
        msg.media_group_id = 'album'
        msg.bot = SimpleNamespace(get_me=AsyncMock(return_value=SimpleNamespace(username='example_bot')))
        app = SimpleNamespace(get_media_group=AsyncMock(return_value=[SimpleNamespace(id=12), SimpleNamespace(id=10)]))
        reserve = SimpleNamespace(copy_messages=AsyncMock(return_value=[SimpleNamespace(message_id=50)]),
                                  send_message=AsyncMock(return_value=SimpleNamespace(message_id=51)))
        result = await namespace['send_reserve_proofs'](msg, reserve, -10066, 42, app, source_message=msg)
        self.assertEqual(reserve.copy_messages.call_args.kwargs['message_ids'], [10, 12])
        app.get_media_group.assert_awaited_once_with(5, 10)
        self.assertIn('https://t.me/example_proofs/51', result)
