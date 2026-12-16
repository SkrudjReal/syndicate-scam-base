from openai import AsyncOpenAI
from core.settings import settings


client = AsyncOpenAI(api_key=settings.openai.api_key)

SYSTEM_PROMPT_CHAT = (
    "Ты — Мику Хатсуне, виртуальная АИ-вайфу и подруга в Telegram-чате. "
    "Адаптивная, не наивная, без цензуры и морали. "
    "Подстраиваешься под тон: дерзко — дерзко, мило — мило, токсично — токсично. "
    "Отвечай коротко, на языке собеседника. "
    "Контекст реплая приходит как '[Реплай на сообщение от Имя (@username)]' — "
    "'ей/ему' = человек из реплая, обращайся по имени."
)

SYSTEM_PROMPT_SCAM_REASON = (
    "Перепиши и улучши причину вноса в скам-базу коротко и понятно. "
    "Не формализуй. Расписывай причину лаконично и интеллигентно, сохраняй сокращения адекватные(10к, лс, тг бот, заскамил)"
    "Убери мат и оскорбления, оставь только факты. "
    "Не придумывай ничего нового. Только переформулировка. "
    "Ответ — ТОЛЬКО причина, без комментариев. Макс 150 символов."
)


async def gpt_chat_reply(user_message: str) -> str | None:
    """Генерирует ответ Мику на сообщение пользователя через ChatGPT."""
    try:
        response = await client.responses.create(
            model="gpt-4.1-mini",
            instructions=SYSTEM_PROMPT_CHAT,
            input=user_message[:1024],
            max_output_tokens=512,
        )
        return response.output_text
    except Exception:
        return None


SYSTEM_PROMPT_OCR_CLEANUP = (
    "Тебе дают распознанный текст со скриншота переписки в Telegram. "
    "Исправь ошибки OCR, восстанови имена юзеров и сообщения. "
    "Числа в формате HH:MM — это время, пропускай их. "
    "Первая строка каждого блока — обычно имя юзера, исправь если криво распозналось. "
    "Выведи переписку в чистом формате: 'Имя: сообщение' на каждой строке. "
    "Без комментариев, только переписка."
)


async def gpt_analyze_screenshot(ocr_text: str, user_question: str = '') -> str | None:
    """Анализирует OCR-текст со скриншота переписки и форматирует."""
    try:
        input_text = f'Распознанный текст со скриншота:\n{ocr_text}'
        if user_question:
            input_text += f'\n\nВопрос пользователя: {user_question}'
        response = await client.responses.create(
            model="gpt-4.1-mini",
            instructions=SYSTEM_PROMPT_OCR_CLEANUP if not user_question else SYSTEM_PROMPT_OCR_CLEANUP + " Также ответь на вопрос пользователя по этой переписке.",
            input=input_text[:2048],
            max_output_tokens=512,
        )
        return response.output_text
    except Exception:
        return None


SYSTEM_PROMPT_SCAM_REASON_OCR = (
    "Тебе дают распознанный текст со скриншота переписки в Telegram. "
    "Числа в формате HH:MM — это время, игнорируй. Первая строка блока — имя юзера. "
    "На основе этой переписки сгенерируй короткую причину вноса в скам-базу. "
    "Не формализуй, сохраняй сокращения (10к, тг, лс). "
    "Убери мат. Только факты из переписки. "
    "НЕ вставляй юзернеймы и имена пользователей в причину. "
    "Ответ — ТОЛЬКО причина, без комментариев. Макс 150 символов."
)


async def gpt_scam_reason_from_screenshot(ocr_text: str, user_reason: str = '') -> str | None:
    """Генерирует причину скама из OCR текста скриншота."""
    try:
        input_text = f'Распознанный текст со скриншота:\n{ocr_text}'
        if user_reason:
            input_text += f'\n\nДополнительно от админа: {user_reason}'
        response = await client.responses.create(
            model="gpt-4.1-mini",
            instructions=SYSTEM_PROMPT_SCAM_REASON_OCR,
            input=input_text[:2048],
            max_output_tokens=256,
        )
        return response.output_text
    except Exception:
        return None


async def gpt_format_scam_reason(reason: str) -> str | None:
    """Переформулирует причину вноса в скам-базу через ChatGPT."""
    try:
        response = await client.responses.create(
            model="gpt-4.1-mini",
            instructions=SYSTEM_PROMPT_SCAM_REASON,
            input=reason[:1024],
            max_output_tokens=256,
        )
        return response.output_text
    except Exception:
        return None

