"""Local, bounded video sampling and numbered contact sheets for vision input."""
import json
import math
import shutil
import subprocess
from io import BytesIO
from pathlib import Path
from tempfile import TemporaryDirectory

from PIL import Image, ImageDraw, ImageFont

MAX_VIDEO_BYTES = 100 * 1024 * 1024
MAX_VIDEO_SECONDS = 300
FRAMES_PER_SHEET = 30


def extract_video_audio(data):
    """Return mono MP3 for Whisper, or None when no audio stream exists."""
    if not data or len(data) > MAX_VIDEO_BYTES:
        raise ValueError('Видео пусто или больше 100 МБ.')
    ffmpeg, ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:
        raise ValueError('Для извлечения звука нужны ffmpeg и ffprobe.')
    try:
        with TemporaryDirectory(prefix='scam-audio-') as folder:
            source, audio = Path(folder) / 'source.video', Path(folder) / 'audio.mp3'
            source.write_bytes(data)
            result = subprocess.run(
                [ffprobe, '-v', 'error', '-protocol_whitelist', 'file,pipe', '-select_streams', 'a:0',
                 '-show_entries', 'stream=index:format=duration', '-of', 'json', str(source)],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=15,
            )
            metadata = json.loads(result.stdout)
            if not metadata.get('streams'):
                return None
            duration = float(metadata.get('format', {}).get('duration') or 0)
            if not math.isfinite(duration) or not 0 < duration <= MAX_VIDEO_SECONDS:
                raise ValueError('Звуковая дорожка превышает лимит 5 минут или её длительность неизвестна.')
            subprocess.run(
                [ffmpeg, '-nostdin', '-v', 'error', '-protocol_whitelist', 'file,pipe',
                 '-threads', '2', '-i', str(source), '-map', '0:a:0', '-vn', '-sn',
                 '-ac', '1', '-ar', '16000', '-c:a', 'libmp3lame', '-b:a', '64k', str(audio)],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=60,
            )
            if not 0 < audio.stat().st_size <= 25_000_000:
                raise ValueError('Звуковая дорожка пуста или превышает лимит Whisper 25 МБ.')
            return audio.read_bytes()
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError) as error:
        raise ValueError('Не удалось извлечь звуковую дорожку.') from error


def build_collage(images, labels, *, video=False):
    if not images or len(images) != len(labels) or len(images) > FRAMES_PER_SHEET:
        raise ValueError('В коллаже должно быть от 1 до 30 подписанных изображений.')
    width, height = (384, 640) if video else (768, 1024)
    header = 28
    columns = math.ceil(math.sqrt(len(images)))
    rows = math.ceil(len(images) / columns)
    sheet = Image.new('RGB', (columns * width, rows * (height + header)), '#171b22')
    draw = ImageDraw.Draw(sheet)
    font = ImageFont.load_default(size=20)
    for index, (data, label) in enumerate(zip(images, labels)):
        x, y = index % columns * width, index // columns * (height + header)
        draw.text((x + 5, y + 3), label, font=font, fill='white')
        with Image.open(BytesIO(data)) as source:
            image = source.convert('RGB')
            image.thumbnail((width, height))
            sheet.paste(image, (x + (width - image.width) // 2, y + header + (height - image.height) // 2))
    output = BytesIO()
    sheet.save(output, 'JPEG', quality=90)
    return output.getvalue()


def extract_video_collages(data, number=1):
    if not data or len(data) > MAX_VIDEO_BYTES:
        raise ValueError('Видео пусто или больше 100 МБ.')
    ffmpeg, ffprobe = shutil.which('ffmpeg'), shutil.which('ffprobe')
    if not ffmpeg or not ffprobe:
        raise ValueError('Для обработки видео на сервере нужны ffmpeg и ffprobe.')
    try:
        with TemporaryDirectory(prefix='scam-video-') as folder:
            root = Path(folder)
            source = root / 'source.video'
            source.write_bytes(data)
            result = subprocess.run(
                [ffprobe, '-v', 'error', '-protocol_whitelist', 'file,pipe', '-show_format',
                 '-show_streams', '-of', 'json', str(source)],
                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, check=True, timeout=15,
            )
            metadata = json.loads(result.stdout)
            streams = [s for s in metadata.get('streams', []) if s.get('codec_type') == 'video']
            if not streams:
                raise ValueError('В файле нет видеодорожки.')
            stream = streams[0]
            duration = float(metadata.get('format', {}).get('duration') or stream.get('duration') or 0)
            if not math.isfinite(duration) or not 0 < duration <= MAX_VIDEO_SECONDS:
                raise ValueError('Поддерживаются видео длительностью до 5 минут; обрезания нет.')
            if int(stream.get('width', 0)) * int(stream.get('height', 0)) > 32_000_000:
                raise ValueError('Уменьшите разрешение видео.')
            subprocess.run(
                [ffmpeg, '-nostdin', '-v', 'error', '-protocol_whitelist', 'file,pipe',
                 '-threads', '2', '-i', str(source), '-map', '0:v:0',
                 '-vf', 'fps=2:start_time=0:round=up,scale=768:1280:force_original_aspect_ratio=decrease',
                 '-frames:v', '601', '-an', '-sn', '-threads', '2', '-q:v', '3',
                 str(root / 'frame-%04d.jpg')],
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=60,
            )
            frames = sorted(root.glob('frame-*.jpg'))
            if not frames or len(frames) > 600:
                raise ValueError('Не удалось получить кадры в пределах лимита 5 минут.')
            sheets = []
            for offset in range(0, len(frames), FRAMES_PER_SHEET):
                batch = frames[offset:offset + FRAMES_PER_SHEET]
                labels = []
                for index in range(offset, offset + len(batch)):
                    milliseconds = index * 500
                    labels.append(f'V{number} {milliseconds // 60000:02d}:{milliseconds // 1000 % 60:02d}.{milliseconds % 1000:03d}')
                sheets.append(build_collage([p.read_bytes() for p in batch], labels, video=True))
            return sheets, len(frames)
    except (subprocess.SubprocessError, OSError, json.JSONDecodeError) as error:
        raise ValueError('Не удалось прочитать видео или превышено время обработки.') from error
