"""OpenAI Content Provenance API: original bytes, not a generic AI classifier."""
import asyncio
import os
import aiohttp
from aiogram import html

API_URL = 'https://api.openai.com/v1/content_provenance_checks'
SUPPORTED = {'image/png','image/jpeg','image/webp','image/gif','audio/mpeg','audio/ogg',
             'audio/aac','audio/flac','audio/wav','audio/pcm','application/pdf'}


def result_lines(payload, mime=None):
    results = payload.get('results')
    if not isinstance(results,list) or not 1<=len(results)<=2:
        raise ValueError('Missing provenance results')
    lines=[]
    ai_detected=False
    processed_pdf=False
    for item in results:
        kind=item.get('type')
        if kind not in {'synthid','c2pa'} or item.get('outcome') not in {'detected','not_detected'}:
            raise ValueError('Invalid provenance result')
        detected=item['outcome']=='detected'
        if kind=='synthid' and detected:
            ai_detected=True
        if kind=='c2pa' and detected and item.get('validation_state') in {'trusted','valid'}:
            if mime and mime.startswith('image/'):
                ai_detected=True
            elif mime=='application/pdf':
                processed_pdf=True
        label='SynthID' if kind=='synthid' else 'C2PA OpenAI'
        status='обнаружен' if item['outcome']=='detected' else 'не обнаружен'
        lines.append(f'<b>{label}:</b> {status}')
        for field,title in [('validation_state','Проверка подписи'),('issuer','Издатель'),
                            ('model','Модель'),('generated_at','Создано')]:
            if item.get(field):
                lines.append(f'{title}: <code>{html.quote(str(item[field])[:200])}</code>')
    if ai_detected:
        lines.insert(0,'🤖 <b>Итог: это AI-контент.</b>')
    else:
        if processed_pdf:
            lines.insert(0,'<b>Итог: PDF обработан инструментом OpenAI; генерация его содержимого ИИ не установлена.</b>')
        else:
            lines.insert(0,'<b>Итог: генерация ИИ по проверенным сигналам не подтверждена.</b>')
        lines.append('Отсутствие сигнала не доказывает, что файл создан без ИИ; проверяются поддерживаемые сигналы OpenAI.')
    return lines


async def verify_provenance(data, name, mime, *, duration=None, session=None):
    if mime not in SUPPORTED:
        return ['SynthID/C2PA: этот тип файла не поддерживается API OpenAI (видео напрямую не проверяется).']
    if mime.startswith('audio/') and duration is not None and duration > 60:
        return ['SynthID: не проверено — аудио длиннее лимита API 60 секунд.']
    if len(data)>50*1024*1024:
        return ['SynthID/C2PA: не проверено — файл больше лимита API 50 МиБ.']
    key=os.getenv('SCAM_AI_API_KEY') or os.getenv('OPENAI_API_KEY')
    if not key:
        return ['SynthID/C2PA: не проверено — OpenAI API key не настроен.']
    owned=session is None
    if owned:
        session=aiohttp.ClientSession(timeout=aiohttp.ClientTimeout(total=90))
    try:
        for attempt in range(2):
            form=aiohttp.FormData()
            form.add_field('file',data,filename=name,content_type=mime)
            async with session.post(API_URL,headers={'Authorization':'Bearer '+key},data=form) as response:
                if response.status in (429,500,502,503,504) and attempt==0:
                    try:delay=max(1,float(response.headers.get('Retry-After','1')))
                    except ValueError:delay=1
                    if delay <= 60:
                        await asyncio.sleep(delay)
                        continue
                if response.status==404:
                    return ['SynthID/C2PA: не проверено — Content Provenance API недоступен для этой организации (HTTP 404).']
                if response.status!=200:
                    return [f'SynthID/C2PA: проверка не выполнена (HTTP {response.status}); результат не определён.']
                return result_lines(await response.json(), mime=mime)
    except (aiohttp.ClientError,asyncio.TimeoutError,ValueError,TypeError,AttributeError):
        return ['SynthID/C2PA: проверка недоступна или API вернул некорректный ответ; результат не определён.']
    finally:
        if owned:await session.close()
