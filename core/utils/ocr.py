import pytesseract
from PIL import Image
from io import BytesIO


async def extract_text_from_image(image_bytes: bytes) -> str | None:
    """Извлекает текст из изображения через Tesseract OCR."""
    try:
        img = Image.open(BytesIO(image_bytes))

        # Конвертируем в grayscale для лучшей точности и меньшего потребления RAM
        img = img.convert('L')

        # Ресайз если слишком большое (экономия RAM/CPU на слабом сервере)
        max_width = 1024
        if img.width > max_width:
            ratio = max_width / img.width
            img = img.resize((max_width, int(img.height * ratio)), Image.LANCZOS)

        text = pytesseract.image_to_string(img, lang='rus+eng')
        text = text.strip()
        return text if text else None
    except Exception:
        return None
