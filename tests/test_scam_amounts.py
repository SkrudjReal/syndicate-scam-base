import json
import unittest
from io import BytesIO
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from PIL import Image
from core.utils import scam_ai as ai
from core.utils.scam_amounts import reported_amounts, retain_reason_amounts


class ReportedAmountsTests(unittest.TestCase):
    def test_caption_keeps_two_reported_losses_without_summing(self):
        payload = {'submitted_message': {'caption': '@example_user\nscam 750$ 1200$'}}
        amounts = reported_amounts(payload)
        self.assertEqual([x['amount'] for x in amounts], ['750$', '1200$'])
        result = retain_reason_amounts({'reason': 'скам на аккаунтах'}, amounts)
        self.assertEqual(result['reason'], 'скам на аккаунтах (750$, 1200$)')
        self.assertNotIn('1950', result['reason'])

    def test_operator_text_title_filename_and_album_caption_are_sources(self):
        payload = {'operator_request': 'чек на 212 рублей есть',
                   'submitted_message': {'title': 'scam 750$'},
                   'album_captions': [{'caption': 'scam 1200$'}],
                   'visual_sources': [{'file_name': 'scam_500$.png'}],
                   'attachments': [{'title': 'скам на 99 EUR'}]}
        amounts = reported_amounts(payload)
        self.assertEqual([x['amount'] for x in amounts], ['212 рублей', '750$', '1200$', '500$', '99 EUR'])

    def test_price_is_not_mechanically_treated_as_loss(self):
        amounts = reported_amounts({'operator_request': 'цена 2,7 TON, чек на 212 рублей есть'})
        self.assertEqual([x['amount'] for x in amounts], ['212 рублей'])

    def test_duplicate_currency_forms_do_not_repeat_amount(self):
        payload = {'operator_request': 'чек $750', 'submitted_message': {'caption': 'scam 750 долларов'}}
        amounts = reported_amounts(payload)
        self.assertEqual(len(amounts), 1)
        result = retain_reason_amounts({'reason': 'скам на 750 долларов'}, amounts)
        self.assertEqual(result['reason'], 'скам на 750 долларов')

    def test_decimal_and_thousands_formats_keep_the_same_value(self):
        amounts = reported_amounts({'operator_request': 'чек $1,200.50 и 1 200,50 USD'})
        self.assertEqual(len(amounts), 1)
        result = retain_reason_amounts({'reason': 'скам на 1200,50 долларов'}, amounts)
        self.assertEqual(result['reason'], 'скам на 1200,50 долларов')

    def test_non_monetary_ids_and_dates_are_not_amounts(self):
        self.assertEqual(reported_amounts({'operator_request': '@example_777 ID 777000, 06.12.2026'}), [])

    def test_receipt_amounts_from_model_are_kept_even_if_base_reason_omits_them(self):
        result = retain_reason_amounts({'reason': 'скам через фейк гаранта', 'loss_amounts': ['212 ₽']}, [])
        self.assertIn('212 ₽', result['reason'])

    def test_reason_length_is_reserved_for_amounts_first(self):
        result = retain_reason_amounts({'reason': 'скам на аккаунтах ' * 8},
                                       [{'amount': '750$'}, {'amount': '1200$'}])
        self.assertLessEqual(len(result['reason']), 150)
        self.assertIn('750$', result['reason'])
        self.assertIn('1200$', result['reason'])

    def test_empty_analysis_reason_does_not_become_an_accusation(self):
        result = retain_reason_amounts({'reason': None, 'loss_amounts': ['212 ₽']}, [{'amount': '750$'}])
        self.assertIsNone(result['reason'])


class AmountRequestTests(unittest.IsolatedAsyncioTestCase):
    async def test_amounts_from_another_album_item_caption_are_not_lost(self):
        out = BytesIO()
        Image.new('RGB', (100, 100), 'white').save(out, 'PNG')
        first = SimpleNamespace(id=10, photo=SimpleNamespace(file_id='first'), caption='@example_user\nscam 750$ 1200$')
        selected = SimpleNamespace(id=20, photo=SimpleNamespace(file_id='selected'), caption=None)
        reply = SimpleNamespace(photo=[SimpleNamespace(file_id='selected')], text=None, caption=None,
                                document=None, media_group_id='album', message_id=20, chat=SimpleNamespace(id=1))
        msg = SimpleNamespace(text='/ai', caption=None, reply_to_message=reply, photo=None, document=None,
                              media_group_id=None, message_id=30)
        app = SimpleNamespace(get_media_group=AsyncMock(return_value=[first, selected]),
                              download_media=AsyncMock(side_effect=lambda *a, **k: BytesIO(out.getvalue())))
        with patch.object(ai, 'analyze_scam', AsyncMock(return_value={})) as analyze:
            await ai.analyze_message(msg, SimpleNamespace(), app)
        payload = json.loads(analyze.call_args.args[0])
        self.assertEqual(payload['album_captions'][0]['caption'], first.caption)
        self.assertEqual([x['amount'] for x in payload['reported_amounts']], ['750$', '1200$'])

    async def test_real_request_corrects_model_that_dropped_caption_amounts(self):
        response = {'verdict': 'supports_scam', 'reason': 'скам на аккаунтах',
                    'facts': [], 'missing': [], 'loss_amounts': []}
        create = AsyncMock(return_value=SimpleNamespace(status='completed', output_text=json.dumps(response)))
        client = SimpleNamespace(responses=SimpleNamespace(create=create))
        result = await ai.analyze_scam(json.dumps({'submitted_message': {'caption': 'scam 750$ 1200$'}}),
                                       [], client=client, for_insertion=True)
        self.assertEqual(result['reason'], 'скам на аккаунтах (750$, 1200$)')
        self.assertIn('loss_amounts', create.call_args.kwargs['text']['format']['schema']['required'])

    async def test_html_title_and_video_filename_reach_model_context(self):
        html = b'<html><head><title>scam 750$ 1200$</title></head><body>Proofs</body></html>'
        file = SimpleNamespace(file_id='html', file_name='messages.html', mime_type='text/html')
        reply = SimpleNamespace(text=None, caption=None, title='scam 200 EUR', document=file,
                                photo=None, media_group_id=None, message_id=1)
        msg = SimpleNamespace(text='/ai', caption=None, title=None, reply_to_message=reply,
                              photo=None, document=None, media_group_id=None, message_id=2)
        bot = SimpleNamespace(download=AsyncMock(return_value=BytesIO(html)))
        with patch.object(ai, 'analyze_scam', AsyncMock(return_value={})) as analyze:
            await ai.analyze_message(msg, bot)
        payload = json.loads(analyze.call_args.args[0])
        self.assertEqual(payload['attachments'][0]['title'], 'scam 750$ 1200$')
        self.assertEqual(payload['submitted_message']['title'], 'scam 200 EUR')
        self.assertEqual([x['amount'] for x in payload['reported_amounts']], ['200 EUR', '750$', '1200$'])
