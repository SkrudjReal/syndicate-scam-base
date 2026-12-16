"""Aiogram adapter for i-execute's MetaDataDumper and OpenAI provenance."""
import asyncio
import json
import logging
import re
import secrets
import subprocess
import sys
import tempfile
from io import BytesIO
from pathlib import Path

from aiogram import Router, F, html
from aiogram.filters import Command
from aiogram.types import InlineKeyboardButton, InlineKeyboardMarkup
from aiogram.exceptions import TelegramBadRequest
from cachetools import TTLCache

from core.utils.content_provenance import verify_provenance
from core.utils.ai_access import require_ai_access

router=Router(name=__name__)
logger=logging.getLogger(__name__)
MAX_BYTES=40*1024*1024
ROOT=Path(__file__).resolve().parents[3]
REPORTS=TTLCache(maxsize=32,ttl=600)
BUSY=set()
SLOTS=asyncio.Semaphore(2)
LABELS={'summary':'Сводка','telegram':'Telegram','tech':'Контейнер','tags':'Теги','exiftool':'ExifTool'}


class LimitedBuffer(BytesIO):
    def write(self,data):
        if self.tell()+len(data)>MAX_BYTES:
            raise ValueError('Файл больше 40 МиБ.')
        return super().write(data)


def select_media(source):
    for attr in ('document','video','video_note','audio','voice','animation','sticker'):
        item=getattr(source,attr,None)
        if item:return item,attr
    photos=getattr(source,'photo',None)
    if photos:return (photos[-1] if isinstance(photos,(list,tuple)) else photos),'photo'
    raise ValueError('Ответьте на фото, видео, аудио или файл; можно приложить медиа к команде.')


def file_mime(data,declared):
    # Provenance uploads use the actual container, not the user-controlled filename.
    if data.startswith(b'\x89PNG\r\n\x1a\n'):return 'image/png'
    if data.startswith(b'\xff\xd8'):return 'image/jpeg'
    if data.startswith((b'GIF87a',b'GIF89a')):return 'image/gif'
    if data.startswith(b'%PDF-'):return 'application/pdf'
    if data.startswith(b'RIFF') and data[8:12]==b'WEBP':return 'image/webp'
    if data.startswith(b'RIFF') and data[8:12]==b'WAVE':return 'audio/wav'
    if data.startswith(b'OggS') and b'OpusHead' in data[:512]:return 'audio/ogg'
    if data.startswith(b'fLaC'):return 'audio/flac'
    if data.startswith(b'ID3') or data[:2] in (b'\xff\xfb',b'\xff\xf3',b'\xff\xf2'):return 'audio/mpeg'
    if data[:2] in (b'\xff\xf1',b'\xff\xf9'):return 'audio/aac'
    return 'application/octet-stream'


def local_report(data,metadata):
    with tempfile.TemporaryDirectory(prefix='syndicate_metadata_') as directory:
        path=Path(directory)/'input.bin'
        path.write_bytes(data)
        meta=Path(directory)/'input.json'
        meta.write_text(json.dumps(metadata,ensure_ascii=False,default=str))
        with open(Path(directory)/'result.json','wb') as output:
            result=subprocess.run([sys.executable,'-m','core.utils.metadata_worker',str(path),str(meta)],
                                  cwd=ROOT,stdout=output,stderr=subprocess.DEVNULL,timeout=35)
        if result.returncode:
            raise ValueError('Не удалось разобрать метаданные: файл повреждён или превышен лимит ресурсов.')
        return json.loads((Path(directory)/'result.json').read_text())['pages']


def keyboard(token,pages,section='summary',index=0):
    buttons=[InlineKeyboardButton(text=LABELS[k],callback_data=f'mdd:{token}:{k}:0') for k in pages]
    rows=[buttons[i:i+3] for i in range(0,len(buttons),3)]
    count=len(pages[section])
    if count>1:
        rows.append([InlineKeyboardButton(text='‹',callback_data=f'mdd:{token}:{section}:{(index-1)%count}'),
                     InlineKeyboardButton(text=f'{index+1}/{count}',callback_data=f'mdd:{token}:{section}:{index}'),
                     InlineKeyboardButton(text='›',callback_data=f'mdd:{token}:{section}:{(index+1)%count}')])
    rows.append([InlineKeyboardButton(text='Закрыть',callback_data=f'mdd:{token}:close:0')])
    return InlineKeyboardMarkup(inline_keyboard=rows)


@router.message(Command('ai_check'))
@router.message(F.text.regexp(r'^[.!/]?скам\s+аи\s*$',flags=re.I))
@router.message(F.caption.regexp(r'^[.!/]?скам\s+аи\s*$',flags=re.I))
async def ai_check(msg,bot,app=None,repo_users=None):
    if not await require_ai_access(msg,bot,repo_users):return
    user_id=msg.from_user.id
    if user_id in BUSY:return await msg.answer('⏳ Предыдущая проверка ещё выполняется.')
    source=msg.reply_to_message or msg
    try:
        media,kind=select_media(source)
        if (getattr(media,'file_size',0) or 0)>MAX_BYTES:raise ValueError('Файл больше 40 МиБ.')
    except ValueError as error:
        return await msg.answer('⚠️ <b>Проверка AI и метаданных</b>\n<blockquote>'+html.quote(str(error))+'</blockquote>')
    BUSY.add(user_id)
    status=None
    try:
        async with SLOTS:
            status=await msg.answer('🔎 Проверяю метаданные и сигналы происхождения…')
            buffer=LimitedBuffer()
            if (getattr(media,'file_size',0) or 0)>20*1024*1024:
                if not app:raise ValueError('Для загрузки файлов больше 20 МиБ нужен подключённый аккаунт-помощник.')
                original=await app.get_messages(source.chat.id,source.message_id)
                content=await app.download_media(original,in_memory=True)
                if not content:raise ValueError('Не удалось скачать файл.')
                buffer.write(content.getvalue())
            else:
                await bot.download(media.file_id,destination=buffer)
            data=buffer.getvalue()
            if not data:raise ValueError('Файл пуст.')
            mime=file_mime(data,getattr(media,'mime_type',None))
            name=Path(getattr(media,'file_name',None) or ('photo.jpg' if kind=='photo' else 'media.bin')).name
            media_meta={k:getattr(media,k,None) for k in ('width','height','duration','file_size','mime_type','file_name','performer','title')}
            metadata={'name':name,'mime':getattr(media,'mime_type',None) or mime,
                      'kind':'photo' if kind=='photo' else 'round' if kind=='video_note' else 'video' if kind in ('video','animation') else 'file',
                      'voice':kind=='voice','media':media_meta,'message':{'telegram':{
                          'Message ID':source.message_id,'Chat ID':source.chat.id,
                          'Sender ID':source.from_user.id if source.from_user else None,
                          'Date':source.date,'Caption':source.caption,'Album':source.media_group_id}}}
            pages,signals=await asyncio.gather(asyncio.to_thread(local_report,data,metadata),
                verify_provenance(data,name,mime,duration=getattr(media,'duration',None)))
            summary='<b>🔎 Проверка AI и метаданных</b>\n<blockquote>'+'\n'.join(signals)+'</blockquote>'
            summary+='\n<a href="https://github.com/SkrudjReal/syndicate-scam-base">Исходный код · MetaDataDumper / i-execute · AGPLv3</a>'
            if kind=='photo':summary+='\n<i>Telegram мог сжать фото и удалить метаданные; для точности отправьте оригинал файлом.</i>'
            if len(summary)+len(pages['summary'][0])<3900:
                pages['summary'][0]=summary+'\n\n'+pages['summary'][0]
            else:pages['summary'].insert(0,summary)
            token=secrets.token_hex(6)
            REPORTS[token]={'owner':user_id,'chat':msg.chat.id,'pages':pages}
            await status.edit_text(pages['summary'][0],reply_markup=keyboard(token,pages),disable_web_page_preview=True)
    except (ValueError,subprocess.TimeoutExpired) as error:
        text='⚠️ <b>Проверка не завершена</b>\n<blockquote>'+html.quote(str(error) if isinstance(error,ValueError) else 'Превышено время разбора файла.')+'</blockquote>'
        if status:await status.edit_text(text)
        else:await msg.answer(text)
    except Exception as error:
        logger.warning('Metadata check failed: %s',type(error).__name__)
        if status:await status.edit_text('⚠️ Не удалось завершить проверку. Попробуйте позже.')
    finally:BUSY.discard(user_id)


@router.callback_query(F.data.startswith('mdd:'))
async def metadata_page(call):
    try:
        _,token,section,raw_index=call.data.split(':')
        report=REPORTS.get(token)
        if not report:return await call.answer('Отчёт устарел. Повторите /ai_check.',show_alert=True)
        if call.from_user.id!=report['owner'] or call.message.chat.id!=report['chat']:
            return await call.answer('Этот отчёт открыт другим пользователем.',show_alert=True)
        if section=='close':
            REPORTS.pop(token,None)
            await call.message.delete()
        else:
            pages=report['pages'];index=int(raw_index)
            if section not in pages or not 0<=index<len(pages[section]):return await call.answer()
            try:
                await call.message.edit_text(pages[section][index],reply_markup=keyboard(token,pages,section,index),disable_web_page_preview=True)
            except TelegramBadRequest as error:
                if 'message is not modified' not in str(error).lower():raise
        await call.answer()
    except (ValueError,AttributeError):await call.answer('Неверная кнопка.',show_alert=True)
