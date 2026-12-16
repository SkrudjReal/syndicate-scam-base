import base64
import os
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from core.service import daily_stats_image as art


def row(uid, messages, reports, name=None):
    return dict(user_id=uid, msg_count=messages, add_scammers_count=reports, full_name=name or f'Example {uid}')


class DailyArtworkTests(unittest.IsolatedAsyncioTestCase):
    def test_leader_matches_report_filter_and_order_including_ties(self):
        rows = [row(1, 100, 4), row(2, 80, 3), row(3, 80, 3), row(4, 80, 2)]
        self.assertEqual([x['user_id'] for x in art.first_place(rows, {2, 3, 4})], [2, 3])
        self.assertEqual(art.first_place([row(1, 0, 0)]), [])

    def test_names_are_literal_and_scene_stable_within_day(self):
        prompt = art.build_prompt('05-12-2026', [row(1, 1, 1, '{date} "example"')])
        self.assertIn('{date}', prompt)
        self.assertIn('05-12-2026', prompt)
        self.assertEqual(prompt, art.build_prompt('05-12-2026', [row(1, 1, 1, '{date} "example"')]))

    def test_art_direction_varies_across_days(self):
        prompts = [art.build_prompt(f'{day:02d}-12-2026', [row(1, 1, 1)]) for day in range(1, 8)]
        self.assertGreater(len(set(prompts)), 1)
        for prompt in prompts:
            self.assertNotIn('{direction}', prompt)
            self.assertNotIn('She has flowing silver hair', prompt)
            self.assertNotIn('level-up chevron emblem', prompt)

    def test_entire_catalogue_and_miku_are_in_prompt(self):
        import json
        catalogue = json.loads(art.CHARACTERS_FILE.read_text())['characters']
        prompt = art.build_prompt('05-12-2026', [row(1, 1, 1, 'Example winner')])
        for game, characters in catalogue.items():
            self.assertIn(game, prompt)
            self.assertEqual(len(characters), len(set(characters)))
            for name in characters:
                self.assertIn(json.dumps(name, ensure_ascii=False), prompt)
        self.assertIn('Hatsune Miku', prompt)
        self.assertIn('Example winner', prompt)
        self.assertNotIn('{character}', prompt)
        self.assertNotIn('{character_catalog}', prompt)
        self.assertNotIn('Do not imitate any reference image, specific franchise', prompt)

    def test_model_receives_full_catalogue_without_forced_character(self):
        prompt = art.build_prompt('05-12-2026', [row(1, 1, 1)])
        self.assertIn('select ONE character yourself from the full catalogue', prompt)
        self.assertIn('Hatsune Miku', prompt)
        self.assertNotIn('Selected subject for this image:', prompt)

    def test_category_choice_is_uniform_before_variants(self):
        from unittest.mock import Mock
        self.assertEqual(set(art.ART_CATEGORIES), {'memes', 'anime', 'cosplay', 'cats'})
        for category in art.ART_CATEGORIES:
            rng = Mock()
            rng.choice.side_effect = lambda options: category if options == tuple(art.ART_CATEGORIES) else options[0]
            with patch.object(art.random, 'Random', return_value=rng):
                prompt = art.build_prompt('05-12-2026', [row(1, 2, 1)])
            self.assertEqual(rng.choice.call_args_list[0].args[0], tuple(art.ART_CATEGORIES))
            self.assertEqual(rng.choice.call_args_list[1].args[0], art.ART_CATEGORIES[category])
            self.assertIn(f'MANDATORY category selected by the application: "{category}"', prompt)
            self.assertNotIn('{category}', prompt)

    async def test_real_request_uses_exact_model_medium_quality_complexity_portrait(self):
        response = AsyncMock()
        response.status = 200
        response.json.return_value = {'data': [{'b64_json': base64.b64encode(b'image').decode()}]}
        context = AsyncMock()
        context.__aenter__.return_value = response
        session = SimpleNamespace(post=lambda *args, **kwargs: context)
        session_context = AsyncMock()
        session_context.__aenter__.return_value = session
        from unittest.mock import Mock
        session.post = Mock(return_value=context)
        with patch.object(art.aiohttp, 'ClientSession', return_value=session_context):
            self.assertEqual(await art.generate_image('prompt', 'test-key'), b'image')
        payload = session.post.call_args.kwargs['json']
        self.assertEqual(payload['model'], 'gpt-image-2.6-sunburst')
        self.assertEqual((payload['quality'], payload['complexity'], payload['size']), ('medium', 'medium', '1024x1536'))

    async def test_cache_avoids_second_paid_request(self):
        with tempfile.TemporaryDirectory() as root, patch.object(art, 'ROOT', Path(root)), \
             patch.dict(os.environ, {'DAILY_STATS_OPENAI_API_KEY': 'test-key'}), \
             patch.object(art, 'generate_image', AsyncMock(return_value=b'image')) as generate:
            leaders = [row(1, 4, 2)]
            self.assertEqual(await art.daily_image('05-12-2026', leaders), b'image')
            self.assertEqual(await art.daily_image('05-12-2026', leaders), b'image')
            generate.assert_awaited_once()

    async def test_generation_failure_does_not_prevent_text_report(self):
        bot = SimpleNamespace(send_message=AsyncMock(), send_photo=AsyncMock())
        with patch.object(art, 'daily_image', AsyncMock(return_value=None)):
            await art.send_daily_report(bot, 1, '<b>Full stats</b>', [row(1, 2, 1)], '05-12-2026')
        bot.send_photo.assert_not_awaited()
        bot.send_message.assert_awaited_once()

    async def test_photo_failure_preserves_full_report(self):
        bot = SimpleNamespace(send_message=AsyncMock(), send_photo=AsyncMock(side_effect=RuntimeError('transport')))
        with patch.object(art, 'daily_image', AsyncMock(return_value=b'image')):
            await art.send_daily_report(bot, 1, '<b>Full stats</b>', [row(1, 2, 1, '<example>')], '05-12-2026')
        bot.send_message.assert_awaited_once()
        self.assertEqual('<b>Full stats</b>', bot.send_photo.call_args.kwargs['caption'])

    async def test_photo_and_statistics_are_one_message(self):
        bot = SimpleNamespace(send_message=AsyncMock(), send_photo=AsyncMock())
        with patch.object(art, 'daily_image', AsyncMock(return_value=b'image')):
            await art.send_daily_report(bot, 1, '<b>Full stats</b>', [row(1, 2, 1)], '05-12-2026')
        bot.send_photo.assert_awaited_once()
        bot.send_message.assert_not_awaited()
        self.assertEqual(bot.send_photo.call_args.kwargs['caption'], '<b>Full stats</b>')

    def test_long_caption_is_valid_and_honest_about_omitted_rows(self):
        rows = [row(i, 1000-i, 2, '<name>😀' * 15) for i in range(1, 80)]
        caption = art.report_caption('too long ' * 600, rows, '05-12-2026')
        self.assertLessEqual(art.caption_length(caption), 1024)
        self.assertIn('из 79', caption)
        self.assertIn('скам стата 1', caption)
        self.assertIn('&lt;name&gt;', caption)
        self.assertIn('999 смс / 2 внес.', caption)

    def test_meme_styles_are_part_of_daily_rotation(self):
        prompts = [art.build_prompt(f'{day:02d}-12-2026', [row(1, 2, 1)]) for day in range(1, 25)]
        styles = {next(line for line in prompt.splitlines() if line.startswith('MANDATORY art style')) for prompt in prompts}
        self.assertTrue(any('meme' in style for style in styles))
        self.assertTrue(any('anime RPG' in style for style in styles))

    async def test_scheduled_report_releases_database_before_generation(self):
        import ast
        import __future__
        from datetime import datetime
        from datetime import timezone
        tree = ast.parse((art.ROOT / 'core/service/loop_task.py').read_text())
        function = next(n for n in tree.body if isinstance(n, ast.AsyncFunctionDef) and n.name == 'daily_report')
        cur = AsyncMock()
        cur.get_admin_stats.return_value = [row(1, 10, 2)]
        cursor_context = AsyncMock()
        cursor_context.__aenter__.return_value = cur
        connection = SimpleNamespace(cursor=lambda *args: cursor_context)
        context = AsyncMock()
        context.__aenter__.return_value = connection
        pool = SimpleNamespace(acquire=lambda: context)
        helpers = ast.parse((art.ROOT / 'core/func.py').read_text())
        nodes = [node for node in helpers.body if isinstance(node, ast.AsyncFunctionDef)
                 and node.name in {'publish_daily_stats', 'daily_report_get'}]
        ns = dict(RequestsRepoUser=lambda cursor: cursor, datetime=datetime, moscow_tz=timezone.utc, DictCursor=object, ADMIN_CHAT=123,
                  get_admin_chat_member_ids=AsyncMock(return_value={1}),
                  admin_stats_text=AsyncMock(return_value='full report'))
        exec(compile(ast.Module(body=[function, *nodes], type_ignores=[]), '<daily-report>', 'exec',
                     flags=__future__.annotations.compiler_flag), ns)
        async def send(*args, **kwargs):
            context.__aexit__.assert_awaited_once()
            self.assertEqual(args[2], 'full report')
            self.assertEqual(args[3][0]['user_id'], 1)
        with patch.object(art, 'send_daily_report', AsyncMock(side_effect=send)) as sender:
            bot = object()
            await ns['daily_report'](pool, bot, None)
            sender.assert_awaited_once()
            scheduled = sender.await_args
            msg = SimpleNamespace(chat=SimpleNamespace(id=123), message_thread_id=None)
            await ns['daily_report_get'](cur, bot, msg)
            self.assertEqual(sender.await_count, 2)
            self.assertEqual(sender.await_args, scheduled)
            self.assertEqual(cur.get_admin_stats.await_count, 2)
            self.assertEqual(*cur.get_admin_stats.await_args_list)
