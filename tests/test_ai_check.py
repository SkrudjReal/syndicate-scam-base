import asyncio
import importlib.util
import json
import os
import unittest
from datetime import datetime, timezone
from contextlib import contextmanager
from io import BytesIO
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

from PIL import Image, PngImagePlugin
from aiogram.types import Message, Chat, User
from core.utils import content_provenance as provenance
from core.utils.command_syntax import command_syntax_error

ROOT=Path(__file__).resolve().parents[1]
spec=importlib.util.spec_from_file_location('metadata_adapter',ROOT/'core/handlers/admin/ai_check.py')
check=importlib.util.module_from_spec(spec);spec.loader.exec_module(check)


def png(with_tags=False):
    out=BytesIO();info=PngImagePlugin.PngInfo()
    if with_tags:info.add_text('parameters','cat\nSteps: 20, Sampler: Euler, CFG scale: 7, Seed: 1')
    Image.new('RGB',(16,16),'blue').save(out,'PNG',pnginfo=info)
    return out.getvalue()


class Response:
    def __init__(self,status,payload=None,headers=None):
        self.status=status;self.payload=payload;self.headers=headers or {}
    async def __aenter__(self):return self
    async def __aexit__(self,*args):pass
    async def json(self):return self.payload


class Session:
    def __init__(self,responses):self.responses=iter(responses);self.calls=[]
    def post(self,*args,**kwargs):
        self.calls.append((args,kwargs));return next(self.responses)


class ProvenanceTests(unittest.IsolatedAsyncioTestCase):
    async def test_real_multipart_contract_and_distinct_signals(self):
        payload={'results':[{'type':'synthid','outcome':'detected','model':'example-model'},
                            {'type':'c2pa','outcome':'not_detected','validation_state':'not_present'}]}
        session=Session([Response(200,payload)])
        data=png()
        with patch.dict(os.environ,{'SCAM_AI_API_KEY':'unit-test-key'}):
            lines=await provenance.verify_provenance(data,'test.png','image/png',session=session)
        text='\n'.join(lines)
        self.assertIn('SynthID:</b> обнаружен',text)
        self.assertIn('C2PA OpenAI:</b> не обнаружен',text)
        self.assertIn('Итог: это AI-контент',lines[0])
        self.assertNotIn('Отсутствие сигнала',text)
        args,kw=session.calls[0]
        self.assertEqual(args[0],'https://api.openai.com/v1/content_provenance_checks')
        self.assertEqual(kw['headers']['Authorization'],'Bearer unit-test-key')
        self.assertEqual(kw['data']._fields[0][2],data)
        self.assertNotIn('Content-Type',kw['headers'])

    def test_valid_openai_image_c2pa_is_ai_even_without_synthid(self):
        for state in ('trusted','valid'):
            lines=provenance.result_lines({'results':[
                {'type':'c2pa','outcome':'detected','validation_state':state,'issuer':'OpenAI'},
                {'type':'synthid','outcome':'not_detected'}]},mime='image/png')
            self.assertIn('Итог: это AI-контент',lines[0])
            self.assertNotIn('Отсутствие сигнала',' '.join(lines))

    def test_pdf_processing_and_invalid_or_third_party_c2pa_are_not_ai_generation(self):
        cases=[('application/pdf','detected','trusted'),('image/png','not_detected','valid'),
               ('image/png','detected','invalid'),('image/png','not_detected','not_present')]
        for mime,outcome,state in cases:
            with self.subTest(mime=mime,outcome=outcome,state=state):
                lines=provenance.result_lines({'results':[
                    {'type':'c2pa','outcome':outcome,'validation_state':state}]},mime=mime)
                self.assertNotIn('Итог: это AI-контент',' '.join(lines))
                if mime=='application/pdf':self.assertIn('PDF обработан',lines[0])

    def test_detected_audio_synthid_has_immediate_ai_verdict(self):
        lines=provenance.result_lines({'results':[{'type':'synthid','outcome':'detected'}]},mime='audio/ogg')
        self.assertIn('Итог: это AI-контент',lines[0])

    async def test_unavailable_access_is_not_negative_result(self):
        for status in (400,401,403,404,429,500):
            with self.subTest(status=status),patch.dict(os.environ,{'SCAM_AI_API_KEY':'test'}):
                session=Session([Response(status,headers={'Retry-After':'120'})])
                text=' '.join(await provenance.verify_provenance(png(),'test.png','image/png',session=session))
                self.assertNotIn('не обнаружен',text)
                self.assertIn(str(status),text)

    async def test_retry_after_is_respected_once(self):
        session=Session([Response(429,headers={'Retry-After':'2'}),Response(200,{'results':[{'type':'synthid','outcome':'not_detected'}]})])
        with patch.dict(os.environ,{'SCAM_AI_API_KEY':'test'}),patch.object(provenance.asyncio,'sleep',AsyncMock()) as sleep:
            text=' '.join(await provenance.verify_provenance(png(),'test.png','image/png',session=session))
        sleep.assert_awaited_once_with(2)
        self.assertEqual(len(session.calls),2)
        self.assertIn('не доказывает',text)

    async def test_unsupported_video_long_audio_and_missing_key_do_not_upload(self):
        session=Session([])
        for mime,duration in [('video/mp4',None),('audio/ogg',61)]:
            text=' '.join(await provenance.verify_provenance(b'data','test.bin',mime,duration=duration,session=session))
            self.assertNotIn('не обнаружен',text)
        with patch.dict(os.environ,{},clear=True):
            text=' '.join(await provenance.verify_provenance(png(),'test.png','image/png',session=session))
            self.assertIn('не настроен',text)
        self.assertFalse(session.calls)

    async def test_malformed_provider_data_and_html_are_handled(self):
        with self.assertRaises(ValueError):provenance.result_lines({'results':[]})
        with patch.dict(os.environ,{'SCAM_AI_API_KEY':'test'}):
            lines=await provenance.verify_provenance(png(),'test.png','image/png',session=Session([Response(200,{'results':[{'type':'unknown'}]})]))
            self.assertIn('результат не определён',' '.join(lines))
        lines=provenance.result_lines({'results':[{'type':'synthid','outcome':'detected','model':'<script>'}]})
        self.assertIn('&lt;script&gt;',' '.join(lines))


class MetadataTests(unittest.IsolatedAsyncioTestCase):
    def test_upstream_engine_really_reads_png_tags_and_source_fingerprint(self):
        metadata={'name':'test.png','mime':'image/png','kind':'file','voice':False,
                  'media':{'width':16,'height':16},'message':{'telegram':{'Chat ID':1}}}
        pages=check.local_report(png(True),metadata)
        self.assertIn('summary',pages)
        self.assertIn('telegram',pages)
        self.assertIn('tags',pages)
        self.assertIn('Stable Diffusion',' '.join(pages['summary']))
        self.assertIn('parameters',' '.join(pages['tags']))
        self.assertTrue(all(len(page)<4096 for group in pages.values() for page in group))

    def test_file_magic_overrides_extension_and_buffer_has_limit(self):
        self.assertEqual(check.file_mime(png(),'video/mp4'),'image/png')
        self.assertEqual(check.file_mime(b'\x00\x00\x00\x18ftypisom','image/png'),'application/octet-stream')
        with patch.object(check,'MAX_BYTES',3):
            with self.assertRaises(ValueError):check.LimitedBuffer().write(b'four')

    async def test_command_routes_and_does_not_conflict_with_insertion(self):
        for text in ('/ai_check','скам аи','.скам аи'):
            msg=Message(message_id=1,date=datetime.now(timezone.utc),chat=Chat(id=1,type='private'),
                        from_user=User(id=1,is_bot=False,first_name='Example'),text=text)
            self.assertIsNone(command_syntax_error(msg))
            matched=[await handler.check(msg,bot=SimpleNamespace()) for handler in check.router.message.handlers]
            self.assertTrue(any(ok for ok,_ in matched))
        msg=msg.model_copy(update={'text':'+скам аи @example'})
        self.assertFalse(any(ok for ok,_ in [await h.check(msg,bot=SimpleNamespace()) for h in check.router.message.handlers]))

    async def test_handler_downloads_original_and_inserts_provenance_into_summary(self):
        data=png()
        media=SimpleNamespace(file_id='photo',file_size=len(data))
        status=SimpleNamespace(edit_text=AsyncMock())
        msg=SimpleNamespace(from_user=SimpleNamespace(id=1),text='/ai_check',caption=None,
            reply_to_message=None,photo=[media],document=None,chat=SimpleNamespace(id=10),
            message_id=1,date=None,media_group_id=None,answer=AsyncMock(return_value=status))
        async def download(file_id,destination):destination.write(data)
        bot=SimpleNamespace(download=AsyncMock(side_effect=download))
        with patch.object(check,'verify_provenance',AsyncMock(return_value=['SynthID: не обнаружен'])) as verify, \
             patch.object(check,'require_ai_access',AsyncMock(return_value=True)):
            await check.ai_check(msg,bot)
        self.assertEqual(verify.call_args.args[0],data)
        self.assertIn('SynthID: не обнаружен',status.edit_text.call_args.args[0])
        self.assertIsNotNone(status.edit_text.call_args.kwargs['reply_markup'])
        self.assertNotIn(1,check.BUSY)
        check.REPORTS.clear()

    async def test_buttons_require_report_owner(self):
        check.REPORTS['example']={'owner':1,'chat':10,'pages':{'summary':['summary'],'tags':['tags']}}
        call=SimpleNamespace(data='mdd:example:tags:0',from_user=SimpleNamespace(id=2),
            message=SimpleNamespace(chat=SimpleNamespace(id=10),edit_text=AsyncMock()),answer=AsyncMock())
        await check.metadata_page(call)
        call.message.edit_text.assert_not_awaited()
        self.assertTrue(call.answer.call_args.kwargs['show_alert'])
        call.from_user.id=1
        await check.metadata_page(call)
        call.message.edit_text.assert_awaited_once()
        check.REPORTS.clear()
