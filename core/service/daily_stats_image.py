"""Daily leaderboard artwork. No Telegram account access; one cached image per report."""
import asyncio
import base64
import hashlib
import json
import logging
import os
import random
import re
from html import unescape
from pathlib import Path

import aiohttp
from aiogram import html
from aiogram.exceptions import TelegramNetworkError
from aiogram.types import BufferedInputFile

logger = logging.getLogger(__name__)
MODEL = 'gpt-image-2.6-sunburst'
ROOT = Path(__file__).resolve().parents[2]
PROMPT_FILE = ROOT / 'core/data/prompts/daily_stats_image.txt'
CHARACTERS_FILE = ROOT / 'core/data/prompts/daily_stats_characters.json'
# Choose the category uniformly FIRST; variants do not change its 25% chance.
ART_CATEGORIES = {
    'memes': (
        'a celebratory internet meme poster featuring Doge or a confident cartoon frog',
        'an absurd photomontage meme starring a triumphant capybara',
        'a retro pixel-art meme with a tiny victorious hero and oversized rewards',
        'a funny comic-book meme starring a comically serious office worker celebrating a tiny victory',
    ),
    'anime': ('anime RPG fan art, selecting a character from the catalogue',),
    'cosplay': ('a cinematic adult cosplayer portrait, selecting a costume from the character catalogue',),
    'cats': (
        'a cute photorealistic kitten celebrating a victory with playful props, no human or anime protagonist',
        'a fluffy cat in a whimsical illustrated fantasy adventure, cat protagonist only',
        'a funny expressive cat reaction poster with a comically majestic feline hero',
        'a charming 3D clay kitten with tiny celebratory accessories',
    ),
}
SCENES = (
    'a neon rain-soaked futuristic city, one skybridge and distant holographic towers',
    'a jade floating-island fantasy country, one ornate pavilion above a sea of clouds',
    'a distant ice planet, one crystalline spire beneath a violet aurora',
    'an orbital garden city, one curved observation deck overlooking a spiral galaxy',
    'a warm coastal fantasy country, one white stone lighthouse above turquoise water',
    'a red desert moon, one abandoned futuristic arch under twin suns',
    'a bamboo mountain wilderness, one shrine gate under a vast star-filled sky',
    'an industrial frontier planet, one sleek research tower in a luminous forest',
    'a retro urban district, one neon arcade entrance in a quiet evening street',
    'an otherworldly galaxy, one floating stone terrace above golden nebula clouds',
)
POSES = (
    'a confident standing victory pose, coat moving in the wind',
    'walking through an illuminated portal, looking back with a smile',
    'seated on an observation ledge overlooking the landscape',
    'a dynamic midair turning pose surrounded by luminous trails',
    'reaching toward a floating constellation with an open hand',
    'a calm three-quarter portrait with an expansive scenic background',
)
CAMERAS = ('eye-level wide shot', 'high-angle diagonal composition',
           'side-profile panoramic perspective in portrait framing',
           'cinematic three-quarter medium shot', 'low-angle full-body shot')
PALETTES = ('emerald and gold', 'deep blue and electric pink', 'warm amber and scarlet',
            'pearl white and turquoise', 'violet and sunset orange')
EFFECTS = ('sweeping aurora ribbons, luminous particles and volumetric light shafts',
           'spiraling magical petals, glowing water reflections and sparkling mist',
           'celestial dust streams, orbiting fragments and radiant nebula light',
           'electric arcs, holographic environmental patterns and rain reflections',
           'flowing energy waves, glowing runes and cinematic atmospheric bloom')
_lock = asyncio.Lock()


def first_place(stats, member_ids=None):
    """Keep the report's existing ordering and eligibility rules, including tied leaders."""
    eligible = [row for row in stats
                if (member_ids is None or row['user_id'] in member_ids)
                and (row['msg_count'] or row['add_scammers_count'])]
    if not eligible:
        return []
    score = (eligible[0]['msg_count'], eligible[0]['add_scammers_count'])
    return [row for row in eligible if (row['msg_count'], row['add_scammers_count']) == score]


def build_prompt(day, leaders):
    # JSON separates display values from instructions; never interpolate names as templates.
    names = ', '.join(str(row['full_name']) for row in leaders)
    rng = random.Random(str(day))
    category = rng.choice(tuple(ART_CATEGORIES))
    style = rng.choice(ART_CATEGORIES[category])
    scene = rng.choice(SCENES)
    catalogue = json.loads(CHARACTERS_FILE.read_text(encoding='utf-8'))['characters']
    direction = '; '.join(rng.choice(options) for options in
                          (POSES, CAMERAS, PALETTES, EFFECTS))
    prompt = PROMPT_FILE.read_text(encoding='utf-8')
    values = {'category': category, 'style': style, 'scene': scene, 'direction': direction, 'date': str(day), 'leaders': names,
              'character_catalog': catalogue}
    return re.sub(r'\{(category|style|scene|direction|date|leaders|character_catalog)\}',
                  lambda match: json.dumps(values[match[1]], ensure_ascii=False), prompt)


async def generate_image(prompt, key):
    """No automatic POST retry: a timed-out generation may already have been billed."""
    timeout = aiohttp.ClientTimeout(total=180)
    async with aiohttp.ClientSession(timeout=timeout) as session:
        async with session.post('https://api.openai.com/v1/images/generations',
                                headers={'Authorization': f'Bearer {key}'}, json={
                                    'model': MODEL, 'prompt': prompt, 'n': 1,
                                    'size': '1024x1536', 'quality': 'medium', 'complexity': 'medium',
                                    'output_format': 'jpeg',
                                }) as response:
            if response.status != 200:
                # Never log response bodies: they may contain prompt data or credentials.
                raise RuntimeError(f'Image API HTTP {response.status}')
            result = await response.json()
    return base64.b64decode(result['data'][0]['b64_json'], validate=True)


async def daily_image(day, leaders):
    key = os.getenv('DAILY_STATS_OPENAI_API_KEY') or os.getenv('OPENAI_API_KEY')
    if not key or not leaders:
        return None
    prompt = build_prompt(day, leaders)
    fingerprint = hashlib.sha256((MODEL + prompt + 'medium-medium-1024x1536-v1').encode()).hexdigest()
    cache = ROOT / '.cache/daily-stats'
    target = cache / f'{fingerprint}.jpg'
    async with _lock:
        if target.exists():
            return target.read_bytes()
        try:
            image = await generate_image(prompt, key)
            if not image:
                return None
            cache.mkdir(parents=True, exist_ok=True)
            temp = target.with_suffix('.tmp')
            temp.write_bytes(image)
            temp.replace(target)
            return image
        except Exception as error:
            logger.warning('Daily image unavailable: %s', type(error).__name__)
            return None


def caption_length(text):
    visible = unescape(re.sub(r'<[^>]+>', '', text))
    return len(visible.encode('utf-16-le')) // 2


def report_caption(text, stats, day, member_ids=None):
    if caption_length(text) <= 1024:
        return text
    eligible = [row for row in stats
                if (member_ids is None or row['user_id'] in member_ids)
                and (row['msg_count'] or row['add_scammers_count'])]
    caption = f'📊 <b>Статистика за {html.quote(str(day))}</b>\n\n'
    lines = []
    for rank, row in enumerate(eligible, 1):
        name = ' '.join(str(row['full_name']).split())
        if len(name) > 40:
            name = name[:39] + '…'
        line = (f'{rank}. <a href="tg://user?id={int(row["user_id"])}">{html.quote(name)}</a>'
                f' — {row["msg_count"]} смс / {row["add_scammers_count"]} внес.\n')
        footer = f'\nПоказано {rank} из {len(eligible)}. Полная стата: <code>скам стата 1</code>'
        if caption_length(caption + ''.join(lines) + line + footer) > 1024:
            break
        lines.append(line)
    caption += ''.join(lines)
    if len(lines) < len(eligible):
        caption += f'\nПоказано {len(lines)} из {len(eligible)}. Полная стата: <code>скам стата 1</code>'
    return caption


async def send_daily_report(bot, chat_id, text, stats, day, member_ids=None, message_thread_id=None):
    leaders = first_place(stats, member_ids)
    try:
        image = await daily_image(day, leaders)
    except Exception as error:
        logger.warning('Daily image preparation failed: %s', type(error).__name__)
        image = None
    if image:
        caption = report_caption(text, stats, day, member_ids)
        try:
            return await bot.send_photo(chat_id, BufferedInputFile(image, filename='syndicate-daily.jpg'),
                                        caption=caption, message_thread_id=message_thread_id)
        except TelegramNetworkError:
            # Delivery may already have succeeded; don't send a duplicate fallback.
            raise
        except Exception as error:
            logger.warning('Daily photo could not be sent: %s', type(error).__name__)
    await bot.send_message(chat_id, text, message_thread_id=message_thread_id,
                           disable_web_page_preview=True)
