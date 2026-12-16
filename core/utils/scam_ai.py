"""Direct vision analysis for /ai. Does not read or write scam database records."""
import asyncio
import base64
import json
import logging
import os
import re
from io import BytesIO
from html.parser import HTMLParser
from pathlib import Path

from aiogram import html
from openai import AsyncOpenAI
from PIL import Image, ImageOps
from core.utils.scam_media import build_collage, extract_video_collages, extract_video_audio, MAX_VIDEO_BYTES
from core.utils.scam_amounts import money_mentions, reported_amounts, retain_reason_amounts

logger = logging.getLogger(__name__)
PROMPT_PATH = Path(__file__).resolve().parents[1] / 'data/prompts/scam_analysis.txt'
ADD_PROMPT_PATH = PROMPT_PATH.with_name('scam_add_reason.txt')
CONTEXT_PROMPT_PATH = PROMPT_PATH.with_name('scam_context.txt')
ADMIN_REASON_FALLBACK = 'внос по решению админа'
MAX_IMAGES = 10
MAX_COLLAGES = 21
MAX_IMAGE_BYTES = 20 * 1024 * 1024
MAX_TEXT = 120000
MAX_TEXT_FILES = 5
MAX_TEXT_FILE_BYTES = 2 * 1024 * 1024
IMAGE_MIMES = {'image/jpeg', 'image/png', 'image/webp'}
SCHEMA = {
    'type': 'object', 'additionalProperties': False,
    'properties': {
        'verdict': {'type': 'string', 'enum': ['supports_scam', 'suspicious', 'insufficient']},
        'reason': {'type': ['string', 'null']},
        'facts': {'type': 'array', 'items': {'type': 'string'}},
        'missing': {'type': 'array', 'items': {'type': 'string'}},
        'loss_amounts': {'type': 'array', 'items': {'type': 'string'}},
    },
    'required': ['verdict', 'reason', 'facts', 'missing', 'loss_amounts'],
}


def prepare_image(data):
    if not data or len(data) > MAX_IMAGE_BYTES:
        raise ValueError('Некорректный размер изображения (максимум 20 МБ).')
    with Image.open(BytesIO(data)) as source:
        if source.width * source.height > 32_000_000:
            raise ValueError('Уменьшите разрешение изображения.')
        if source.format not in {'JPEG', 'PNG', 'WEBP'} or getattr(source, 'n_frames', 1) != 1:
            raise ValueError('Поддерживаются только статичные JPEG, PNG и WebP.')
        image = ImageOps.exif_transpose(source).convert('RGB')
        image.thumbnail((2048, 4096))
        output = BytesIO()
        image.save(output, format='JPEG', quality=90)
    return output.getvalue()


def validate_analysis(data, *, for_insertion=False):
    if not isinstance(data, dict) or data.get('verdict') not in SCHEMA['properties']['verdict']['enum']:
        raise ValueError('Invalid analysis verdict')
    if not isinstance(data.get('facts'), list) or not isinstance(data.get('missing'), list):
        raise ValueError('Invalid analysis evidence')
    if not all(isinstance(item, str) for item in data['facts'] + data['missing']):
        raise ValueError('Invalid analysis evidence items')
    reason = data.get('reason')
    amounts = data.get('loss_amounts', [])
    if not isinstance(amounts, list) or not all(isinstance(item, str) and len(item) <= 40 and list(money_mentions(item)) for item in amounts):
        raise ValueError('Invalid loss amounts')
    if data['verdict'] == 'insufficient' and not for_insertion:
        reason = None
    elif reason is None and data['verdict'] == 'suspicious' and not for_insertion:
        pass
    elif not isinstance(reason, str) or not reason.strip() or len(reason.strip()) > 150:
        raise ValueError('Invalid reason')
    def short_item(item):
        if len(item) <= 160:
            return item
        return item[:157].rsplit(' ', 1)[0] + '…'
    return {'verdict': data['verdict'], 'reason': reason.strip() if reason else None,
            'facts': [short_item(item) for item in data['facts'][:5]],
            'missing': [short_item(item) for item in data['missing'][:4]], 'loss_amounts': amounts}


async def analyze_scam(text, images, *, client=None, for_insertion=False):
    if not text.strip() and not images:
        raise ValueError('Нет материалов для анализа.')
    if len(text) > MAX_TEXT or len(images) > MAX_COLLAGES:
        raise ValueError('Слишком много материалов для одного запроса.')
    content = [{'type': 'input_text', 'text': text or 'Проанализируй скриншоты и предложи причину, если есть основания.'}]
    content.extend({'type': 'input_image', 'detail': 'high',
                    'image_url': 'data:image/jpeg;base64,' + base64.b64encode(image).decode()}
                   for image in images)
    owned = client is None
    if owned:
        client = AsyncOpenAI(api_key=os.getenv('SCAM_AI_API_KEY') or os.getenv('OPENAI_API_KEY'),
                             timeout=90, max_retries=1)
    try:
        response = await client.responses.create(
            model=os.getenv('SCAM_AI_MODEL', 'gpt-6-luna'),
            instructions=CONTEXT_PROMPT_PATH.read_text(encoding='utf-8') + '\n\n' +
                         (ADD_PROMPT_PATH if for_insertion else PROMPT_PATH).read_text(encoding='utf-8'),
            input=[{'role': 'user', 'content': content}],
            reasoning={'effort': 'medium'}, max_output_tokens=2400, store=False,
            text={'format': {'type': 'json_schema', 'name': 'scam_analysis',
                             'strict': True, 'schema': SCHEMA}},
        )
        if getattr(response, 'status', 'completed') != 'completed' or not response.output_text:
            raise ValueError('Analysis did not complete')
        result = validate_analysis(json.loads(response.output_text), for_insertion=for_insertion)
        try:
            payload = json.loads(text)
        except (ValueError, TypeError):
            payload = {}
        return retain_reason_amounts(result, reported_amounts(payload) if isinstance(payload, dict) else [])
    finally:
        if owned:
            await client.close()


async def transcribe_audio(audio, *, client=None):
    if not audio or len(audio) > 25_000_000:
        raise ValueError('Invalid Whisper audio size')
    owned = client is None
    if owned:
        client = AsyncOpenAI(api_key=os.getenv('SCAM_AI_API_KEY') or os.getenv('OPENAI_API_KEY'),
                             timeout=90, max_retries=1)
    try:
        response = await client.audio.transcriptions.create(
            model='whisper-1', file=('video-audio.mp3', audio, 'audio/mpeg'),
            response_format='verbose_json', timestamp_granularities=['segment'], temperature=0,
        )
        segments = getattr(response, 'segments', None)
        if segments is None:
            text = (getattr(response, 'text', '') or '').strip()
        else:
            lines = []
            for segment in segments:
                if (getattr(segment, 'no_speech_prob', 0) or 0) >= .6:
                    continue
                speech = segment.text.strip()
                if speech:
                    start, end = max(0, int(segment.start * 1000)), max(0, int(segment.end * 1000))
                    stamp = lambda ms: f'{ms // 60000:02d}:{ms // 1000 % 60:02d}.{ms % 1000:03d}'
                    lines.append(f'[{stamp(start)}–{stamp(end)}] {speech}')
            text = '\n'.join(lines)
        if len(text) > MAX_TEXT:
            raise ValueError('Whisper transcript exceeds text limit')
        return text
    finally:
        if owned:
            await client.close()


def format_analysis(result):
    labels = {'supports_scam': 'Есть конкретные признаки скама в материалах',
              'suspicious': 'Есть подозрения, доказательств недостаточно',
              'insufficient': 'Оснований для причины вноса недостаточно'}
    text = f'🔎 <b>Анализ материалов</b>\n\n<b>Вывод:</b> {labels[result["verdict"]]}'
    if result['reason']:
        text += '\n\n<b>Вариант причины:</b>\n<code>' + html.quote(result['reason']) + '</code>'
    if result['facts']:
        text += '\n\n<b>Что видно:</b>\n<blockquote expandable>' + '\n'.join('• ' + html.quote(item) for item in result['facts']) + '</blockquote>'
    if result['missing']:
        text += '\n\n<b>Что не подтверждено:</b>\n<blockquote expandable>' + '\n'.join('• ' + html.quote(item) for item in result['missing']) + '</blockquote>'
    return text + '\n\n<i>Черновик для проверки администратором.</i>'


def text_document_kind(document):
    suffix = Path(getattr(document, 'file_name', '') or '').suffix.lower()
    mime = (getattr(document, 'mime_type', '') or '').split(';', 1)[0].lower()
    if suffix in {'.html', '.htm'} or (not suffix and mime in {'text/html', 'application/xhtml+xml'}):
        return 'html'
    if suffix == '.txt' or (not suffix and mime == 'text/plain'):
        return 'txt'
    return None


class _HTMLText(HTMLParser):
    """Extract visible text locally; never execute markup or fetch linked resources."""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0
        self.in_title = False
        self.title_parts = []

    def handle_starttag(self, tag, attrs):
        if tag == 'title':
            self.in_title = True
        if tag in {'head', 'script', 'style', 'iframe', 'object'}:
            self.hidden += 1
        if not self.hidden and tag in {'br', 'p', 'div', 'li', 'tr', 'td', 'blockquote', 'pre'}:
            self.parts.append('\n')
        if self.hidden:
            return
        attrs = dict(attrs)
        classes = set((attrs.get('class') or '').split())
        if tag == 'div' and 'message' in classes:
            self.parts.append(f'\n[Сообщение {attrs.get("id") or "без номера"}]\n')
            if 'joined' in classes:
                self.parts.append('[Продолжение предыдущего автора]\n')
        if 'forwarded' in classes:
            self.parts.append('\n[Пересланное сообщение]\n')
        if 'from_name' in classes:
            self.parts.append('Автор: ')
        if 'reply_to' in classes:
            self.parts.append('Ответ на: ')
        if tag == 'div' and 'text' in classes:
            self.parts.append('Текст сообщения:\n')
        if 'date' in classes and attrs.get('title'):
            self.parts.append(f'Дата: {attrs["title"]}\n')
        if tag == 'a' and attrs.get('href'):
            href = attrs['href']
            if href.startswith('#'):
                self.parts.append(f'[Ссылка на сообщение: {href}] ')
            elif any(cls.startswith(('photo_wrap', 'video_file_wrap', 'media')) for cls in classes):
                self.parts.append(f'[Вложение: {href}; содержимое по ссылке не загружалось] ')
            elif href.startswith(('https://t.me/', 'http://t.me/', 'tg://')):
                self.parts.append(f'[Ссылка: {href}] ')

    def handle_endtag(self, tag):
        if tag == 'title':
            self.in_title = False
        if tag in {'head', 'script', 'style', 'iframe', 'object'}:
            self.hidden = max(0, self.hidden - 1)
        if not self.hidden and tag in {'p', 'div', 'li', 'tr', 'td', 'blockquote', 'pre'}:
            self.parts.append('\n')

    def handle_data(self, data):
        if self.in_title:
            self.title_parts.append(data)
        if not self.hidden:
            self.parts.append(data)


def read_text_document(data, kind, *, with_title=False):
    if not data or len(data) > MAX_TEXT_FILE_BYTES:
        raise ScamMaterialsError('Текстовый файл пуст или больше 2 МБ.')
    if data.startswith((b'\xff\xfe', b'\xfe\xff')):
        text = data.decode('utf-16')
    else:
        try:
            text = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            text = data.decode('cp1251')
    if any(ord(char) < 32 and char not in '\n\r\t' for char in text):
        raise ScamMaterialsError('Файл содержит двоичные данные вместо текста.')
    title = ''
    if kind == 'html':
        parser = _HTMLText()
        parser.feed(text)
        parser.close()
        text = ''.join(parser.parts)
        title = ''.join(parser.title_parts).strip()
    text = '\n'.join(line.strip() for line in text.splitlines() if line.strip())
    if not text and not title:
        raise ScamMaterialsError('В файле нет текста для анализа.')
    return (text, title) if with_title else text


def media_file(message):
    video = video_file(message)
    if video:
        return video
    if getattr(message, 'photo', None):
        photo = message.photo
        return photo[-1] if isinstance(photo, (list, tuple)) else photo
    document = getattr(message, 'document', None)
    if document and (getattr(document, 'mime_type', None) in IMAGE_MIMES or text_document_kind(document)):
        return document
    return None


def video_file(message):
    for attr in ('video', 'video_note'):
        if getattr(message, attr, None):
            return getattr(message, attr)
    document = getattr(message, 'document', None)
    if document:
        mime = getattr(document, 'mime_type', '') or ''
        suffix = Path(getattr(document, 'file_name', '') or '').suffix.lower()
        if mime.startswith('video/') or suffix in {'.mp4', '.mov', '.mkv', '.webm', '.avi'}:
            return document
    return None


def ignored_media(message):
    document = getattr(message, 'document', None)
    mime = getattr(document, 'mime_type', '') or ''
    return (any(getattr(message, attr, None) for attr in ('animation', 'sticker', 'audio', 'voice'))
            or mime.startswith('audio/') or mime == 'image/gif')


def message_id(message):
    return getattr(message, 'message_id', None) or getattr(message, 'id', None)


class ScamMaterialsError(ValueError):
    """Safe user-facing input errors, never provider response bodies."""


async def analyze_message(msg, bot, app=None, *, user_text=None, context=None, for_insertion=False):
    if user_text is None:
        user_text = re.sub(r'^/ai(?:@[A-Za-z0-9_]+)?(?:\s+|$)', '', msg.text or msg.caption or '', count=1, flags=re.I).strip()
    sources = []
    reply = msg.reply_to_message
    if reply:
        sources.append(reply)
    sources.append(msg)
    payload = {
        'operator_request': user_text,
        'operator_title': getattr(msg, 'title', None) or '',
        'case_context': context or '',
        'submitted_message': {
            'text': (getattr(reply, 'text', None) or '') if reply and not ignored_media(reply) else '',
            'caption': (getattr(reply, 'caption', None) or '') if reply and not ignored_media(reply) else '',
            'title': getattr(reply, 'title', None) or '',
        },
        'album_captions': [],
        'attachments': [],
        'visual_sources': [],
        'video_transcripts': [],
    }
    has_material_text = any(payload['submitted_message'].values())
    if len(json.dumps(payload, ensure_ascii=False)) > MAX_TEXT:
        raise ScamMaterialsError('Слишком длинный текст. Оставьте до 120 000 символов.')
    files, seen, seen_captions, notes = [], set(), set(), []
    image_count = text_file_count = video_count = 0
    for source in sources:
        group = [source]
        from_app = False
        if getattr(source, 'media_group_id', None):
            try:
                if app is None:
                    raise ScamMaterialsError('Нет сессии для чтения альбома.')
                group = await app.get_media_group(source.chat.id, message_id(source))
                from_app = True
            except Exception:
                notes.append('Альбом недоступен целиком: обработано только выбранное изображение.')
        for item in group:
            if ignored_media(item):
                notes.append('Анимации, аудио и стикеры пропущены: их содержимое не отправлялось в API.')
                continue
            caption = getattr(item, 'caption', None) or ''
            own_message = item is msg or (message_id(item) is not None and message_id(item) == message_id(msg))
            if caption and not own_message and caption not in seen_captions:
                seen_captions.add(caption)
                if caption != payload['submitted_message']['caption']:
                    payload['album_captions'].append({'caption': caption})
                    has_material_text = True
            file = media_file(item)
            if file and file.file_id not in seen:
                kind = 'video' if video_file(item) else text_document_kind(file) or 'image'
                if kind == 'image':
                    image_count += 1
                    if image_count > MAX_IMAGES:
                        raise ScamMaterialsError('Отправьте не более 10 изображений за один запрос.')
                elif kind == 'video':
                    video_count += 1
                    if video_count > 3:
                        raise ScamMaterialsError('Отправьте не более 3 видео за один запрос.')
                else:
                    text_file_count += 1
                    if text_file_count > MAX_TEXT_FILES:
                        raise ScamMaterialsError('Отправьте не более 5 текстовых файлов за один запрос.')
                limit = MAX_VIDEO_BYTES if kind == 'video' else MAX_IMAGE_BYTES if kind == 'image' else MAX_TEXT_FILE_BYTES
                if (getattr(file, 'file_size', None) or 0) > limit:
                    raise ScamMaterialsError('Лимит файла: видео 100 МБ, изображение 20 МБ, текст 2 МБ.')
                if kind == 'video' and not from_app and (getattr(file, 'file_size', None) or 0) > MAX_IMAGE_BYTES:
                    if app is None:
                        raise ScamMaterialsError('Для загрузки видео больше 20 МБ нужна сессия помощника.')
                    item = await app.get_messages(source.chat.id, message_id(source))
                    from_app = True
                seen.add(file.file_id)
                files.append((file, item if from_app else None, kind, caption if not own_message else '',
                              getattr(item, 'title', None) or getattr(file, 'title', None) or ''))
    if not files and not user_text.strip() and not has_material_text:
        raise ScamMaterialsError('Приложите фото, видео, .txt, .html или ответьте на материалы.')
    images, photos = [], []
    video_number = 0
    for file, app_message, kind, caption, title in files:
        # MTProto file IDs belong to the helper session, not the Bot API bot.
        downloaded = (await app.download_media(app_message, in_memory=True)
                      if app_message is not None else await bot.download(file.file_id))
        downloaded.seek(0)
        data = downloaded.read()
        if kind == 'image':
            photos.append(await asyncio.to_thread(prepare_image, data))
            payload['visual_sources'].append({'label': f'Photo {len(photos)}', 'caption': caption,
                                              'file_name': getattr(file, 'file_name', None), 'title': title})
        elif kind == 'video':
            video_number += 1
            try:
                sheets, frame_count = await asyncio.to_thread(extract_video_collages, data, video_number)
            except ValueError as error:
                raise ScamMaterialsError(str(error)) from error
            images.extend(sheets)
            payload['visual_sources'].append({'label': f'V{video_number}', 'caption': caption,
                                              'frames': frame_count, 'sheets': len(sheets), 'interval_ms': 500,
                                              'title': title, 'file_name': getattr(file, 'file_name', None)})
            notes.append(f'Видео {video_number}: обработано {frame_count} кадров с шагом 500 мс.')
            try:
                audio = await asyncio.to_thread(extract_video_audio, data)
                if audio is None:
                    audio_status = 'Звуковая дорожка отсутствует.'
                else:
                    transcript = await transcribe_audio(audio)
                    if len(json.dumps(payload, ensure_ascii=False)) + len(transcript) > MAX_TEXT:
                        raise ValueError('Combined transcript exceeds text limit')
                    payload['video_transcripts'].append({'video': f'V{video_number}', 'text': transcript})
                    audio_status = 'Речь распознана через Whisper.' if transcript else 'Разборчивая речь не распознана.'
            except Exception as error:
                logger.warning('Video audio transcription failed: %s', type(error).__name__)
                audio_status = 'Распознавание звука недоступно; проанализированы только кадры.'
            payload['video_transcripts'].append({'video': f'V{video_number}', 'status': audio_status})
            notes.append(f'Видео {video_number}: {audio_status}')
        else:
            content, document_title = await asyncio.to_thread(read_text_document, data, kind, with_title=True)
            name = Path(getattr(file, 'file_name', '') or f'material.{kind}').name
            payload['attachments'].append({'file_name': name, 'kind': kind, 'caption': caption,
                                           'title': document_title or title, 'text': content})
            if len(json.dumps(payload, ensure_ascii=False)) > MAX_TEXT:
                raise ScamMaterialsError('Суммарный текст материалов превышает 120 000 символов.')
        if len(images) + bool(photos) > MAX_COLLAGES:
            raise ScamMaterialsError('Получилось больше 21 коллажа. Отправьте видео отдельными запросами.')
        if sum(map(len, images + photos)) > 30 * 1024 * 1024:
            raise ScamMaterialsError('Уменьшите суммарный размер изображений.')
    if photos:
        collage = (photos[0] if len(photos) == 1 else
                   await asyncio.to_thread(build_collage, photos, [f'Photo {i + 1}' for i in range(len(photos))]))
        images.insert(0, collage)
    if sum(map(len, images)) > 30 * 1024 * 1024:
        raise ScamMaterialsError('Уменьшите суммарный размер коллажей.')
    payload['reported_amounts'] = reported_amounts(payload)
    text = json.dumps(payload, ensure_ascii=False)
    if len(text) > MAX_TEXT:
        raise ScamMaterialsError('Суммарный текст материалов превышает 120 000 символов.')
    return await analyze_scam(text, images, for_insertion=for_insertion), list(dict.fromkeys(notes))


async def handle_scam_ai(msg, bot, app=None):
    try:
        result, notes = await analyze_message(msg, bot, app)
        output = format_analysis(result)
        if notes:
            output += '\n\n' + '\n'.join('ℹ️ ' + html.quote(note) for note in dict.fromkeys(notes))
        return await msg.answer(output, reply_to_message_id=message_id(msg.reply_to_message or msg),
                                disable_web_page_preview=True)
    except ScamMaterialsError as error:
        return await msg.answer(str(error))
    except ValueError as error:
        # Only known local validation messages are exposed; provider response bodies stay private.
        logger.warning('/ai validation failed: %s', type(error).__name__)
        return await msg.answer('Не удалось обработать материалы. Проверьте изображения и повторите запрос.')
    except Exception as error:
        logger.warning('/ai analysis failed: %s', type(error).__name__)
        return await msg.answer('Не удалось получить анализ GPT. Попробуйте позже; материалы в базу не внесены.')
