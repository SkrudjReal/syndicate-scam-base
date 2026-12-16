import aiohttp
import asyncio
import os
import random
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from yt_dlp import YoutubeDL

from core.settings import settings


MIKU_PROMPTS = [
    # Промпт 1 — Концерт
    "Hatsune Miku performing on a futuristic stage, vibrant colors, glowing musical notes surrounding her, crowd cheering in excitement, anime style, high quality",

    # Промпт 2 — Портрет
    "A close-up portrait of Hatsune Miku, turquoise twintails flowing, bright blue eyes sparkling, a gentle smile on her face, anime art, detailed",

    # Промпт 3 — Сад
    "Hatsune Miku sitting in a serene garden, surrounded by blooming cherry blossom trees, strumming a soft tune on her guitar, peaceful anime scenery",

    # Промпт 4 — Город
    "Hatsune Miku in a bustling city street, neon lights reflecting in her eyes, singing a lively song to the passerby, cyberpunk anime style",

    # Промпт 5 — Школа
    "Hatsune Miku in a school uniform, carrying a bag filled with music sheets, walking down a hallway filled with lockers, slice of life anime style",

    # Промпт 6 — Кимоно
    "Hatsune Miku in a traditional Japanese kimono, standing near a tranquil koi pond, playing a soothing melody on a shamisen, beautiful anime art",

    # Промпт 7 — Sci-fi
    "Hatsune Miku in a sci-fi setting, surrounded by holographic interfaces, composing a new song on a futuristic instrument, detailed digital art",

    # Промпт 8 — Танец
    "A dynamic action shot of Hatsune Miku, performing a high-energy dance routine on a brightly lit stage, fans waving glow sticks in the crowd, concert anime art",

    # Универсальные
    "Hatsune Miku floating in a starry night sky, surrounded by glowing constellations shaped like musical notes, her turquoise hair trailing like a comet, dreamy anime illustration",

    "Hatsune Miku standing on a rooftop at sunset, headphones around her neck, wind blowing her twintails, city skyline behind her, aesthetic anime wallpaper",

    "Hatsune Miku in a cozy room full of synthesizers and screens, composing music late at night, soft lamp light, lo-fi anime aesthetic",

    "Hatsune Miku as a magical girl, glowing turquoise wand, sparkles and ribbons swirling around her, dynamic pose, mahou shoujo anime style",

    "Hatsune Miku sitting on a crescent moon, singing softly, stars twinkling around her, fantasy anime art, ethereal lighting",

    # Мемные / смешные с русским текстом
    "Hatsune Miku making a funny surprised face, holding a sign that says 'СКАМ' in bold red letters, chibi anime style, comedic",

    "Chibi Hatsune Miku sitting at a huge desk buried under paperwork, exhausted expression, a coffee cup that says 'НЕ ТРОГАТЬ', funny anime meme style",

    "Hatsune Miku in a detective outfit with magnifying glass, investigating something suspicious, text bubble saying 'ПОДОЗРИТЕЛЬНО...', chibi detective anime meme",

    "Hatsune Miku trying to cook but the kitchen is on fire, panicked chibi expression, a burnt leek in her hand, comedic anime meme style",

    "Chibi Hatsune Miku flexing muscles with sunglasses, text overlay 'СИНДИКАТ СИЛА', funny anime meme, bold colors",
]


class MikuImageGenerator:
    API_URL = "https://gateway.pixazo.ai/flux-1-schnell/v1/getData"
    HEADERS = {
        "Content-Type": "application/json",
        "Cache-Control": "no-cache",
    }

    @staticmethod
    def _download_random_tiktok_edit() -> bytes | None:
        source_url = settings.tiktok.source_url.strip()
        if not source_url:
            return None

        with TemporaryDirectory(prefix='miku_tiktok_') as temp_dir:
            output_template = str(Path(temp_dir) / 'miku_edit.%(ext)s')
            options = {
                'quiet': True,
                'no_warnings': True,
                'noprogress': True,
                'ignoreerrors': True,
                'extract_flat': 'in_playlist',
                'playlistend': 30,
                'socket_timeout': 20,
                'retries': 2,
                'format': 'best[ext=mp4][height<=1920]/best[ext=mp4]/best',
                'outtmpl': output_template,
                'merge_output_format': 'mp4',
                'max_filesize': 49 * 1024 * 1024,
            }
            if settings.tiktok.cookies_file:
                options['cookiefile'] = settings.tiktok.cookies_file

            try:
                with YoutubeDL(options) as ydl:
                    source_info = ydl.extract_info(source_url, download=False)
                    if not source_info:
                        return None

                    entries = [entry for entry in (source_info.get('entries') or []) if entry]
                    if entries:
                        entry = random.choice(entries)
                        video_url = (
                            entry.get('webpage_url')
                            or entry.get('original_url')
                            or entry.get('url')
                        )
                    else:
                        video_url = source_info.get('webpage_url') or source_url

                    if not video_url:
                        return None

                    ydl.params['extract_flat'] = False
                    ydl.params['noplaylist'] = True
                    ydl.extract_info(video_url, download=True)

                downloaded_files = [
                    path for path in Path(temp_dir).iterdir()
                    if path.is_file() and path.suffix.lower() in {'.mp4', '.mov', '.mkv', '.webm'}
                ]
                if not downloaded_files:
                    return None

                video_path = downloaded_files[0]
                if video_path.stat().st_size > 49 * 1024 * 1024:
                    return None
                return video_path.read_bytes()
            except Exception:
                return None

    @staticmethod
    async def get_random_tiktok_edit() -> bytes | None:
        """Скачать случайный TikTok-ролик с Miku для публикации в стате."""
        return await asyncio.to_thread(MikuImageGenerator._download_random_tiktok_edit)

    @staticmethod
    async def generate(prompt: str = None) -> bytes | None:
        """Генерирует изображение по промпту. Возвращает bytes картинки или None при ошибке."""
        api_key = os.getenv("PIXAZO_API_KEY", "").strip()
        if not api_key:
            return None
        if not prompt:
            prompt = random.choice(MIKU_PROMPTS)

        data = {
            "prompt": prompt,
            "num_steps": 8,
            "seed": random.randint(1, 999999),
            "height": 1024,
            "width": 1024,
        }

        try:
            async with aiohttp.ClientSession() as session:
                async with session.post(
                    MikuImageGenerator.API_URL,
                    json=data,
                    headers={**MikuImageGenerator.HEADERS, "Ocp-Apim-Subscription-Key": api_key},
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as resp:
                    result = await resp.json()

                if "output" not in result:
                    return None

                async with session.get(
                    result["output"],
                    timeout=aiohttp.ClientTimeout(total=30),
                ) as img_resp:
                    if img_resp.status != 200:
                        return None
                    return await img_resp.read()
        except Exception:
            return None
