from environs import Env
from dataclasses import dataclass
from cachetools import TTLCache
from pathlib import Path
from core.data.tricks.tricks import tricks as settings_tricks

from pyrogram.client import Client
from aiogram import Bot
from pytz import timezone

import asyncio
import logging

@dataclass
class Bots:
    bot_token: str
    admin_id: list[int]
    admin_chat_id: int
    reserve_bot_token: str = ''
    reserve_chat_id: int = 0

@dataclass 
class DB:
    ip: str
    db: str
    password: str
    user: str

@dataclass
class RedisDB:
    ip: str

@dataclass
class CryptoBot:
    token: str

@dataclass
class Account:
    api_id: int
    api_hash: str
    phone_number: str

@dataclass
class GenAI:
    api_key: str

@dataclass
class OpenAI:
    api_key: str

@dataclass
class TikTok:
    source_url: str
    cookies_file: str = ''

@dataclass
class Settings:

    bots: Bots
    db: DB
    redis: RedisDB
    crypto_bot: CryptoBot
    account: Account
    genai: GenAI
    openai: OpenAI
    tiktok: TikTok
    
    debug: bool = False


PROJECT_ROOT = Path(__file__).resolve().parents[1]
ENV_PATH = PROJECT_ROOT / "settings.env"


def get_settings(path: str | Path = ENV_PATH):
    path = Path(path)
    if not path.exists():
        raise FileNotFoundError(f"Environment file {path} not found.")

    env = Env()
    env.read_env(str(path))
    
    debug_mode = env.bool('DEBUG', default=False)
    
    return Settings(
        bots=Bots(
            bot_token=env.str('TOKEN'),
            admin_id=env.list('ADMIN_ID', subcast=int),
            admin_chat_id=env.int('ADMIN_CHAT_ID'),
            reserve_bot_token=env.str('RESERVE_BOT_TOKEN', default=''),
            reserve_chat_id=env.int('RESERVE_CHAT_ID', default=env.int('ADMIN_CHAT_ID')),
        ),
        db=DB(
            ip=env.str('ip'),
            db=env.str('db'),
            user=env.str('user'),
            password=env.str('password')
        ),
        redis=RedisDB(
            ip=env.str('REDIS_IP')
        ),
        crypto_bot=CryptoBot(
            token=env.str('CRYPTO_BOT_TOKEN')
        ),
        account=Account(
            api_id=env.int('API_ID'),
            api_hash=env.str('API_HASH'),
            phone_number=env.str('PHONE_NUMBER')
        ),
        genai=GenAI(
            api_key=env.str('GENAI_API_KEY')
        ),
        openai=OpenAI(
            api_key=env.str('OPENAI_API_KEY')
        ),
        tiktok=TikTok(
            source_url=env.str(
                'MIKU_TIKTOK_SOURCE_URL',
                default='https://www.tiktok.com/@hatsunemiku0831',
            ),
            cookies_file=env.str('MIKU_TIKTOK_COOKIES_FILE', default=''),
        ),
        debug=debug_mode,
    )


settings = get_settings()
env = Env()
moscow_tz = timezone('Europe/Moscow')


def setup_logger(name: str = 'syndicate', level: int = logging.INFO) -> logging.Logger:
    logger = logging.getLogger(name)
    logger.setLevel(level)
    logging.getLogger("aiogram").setLevel(logging.INFO)
    logging.getLogger("asyncmy").setLevel(logging.ERROR)

    if not logger.hasHandlers():
        formatter = logging.Formatter("[%(asctime)s] %(levelname)s | %(name)s: %(message)s")
        console_handler = logging.StreamHandler()
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    return logger


logger = setup_logger(level=logging.DEBUG if settings.debug else logging.INFO)


SCAM_ADMINS = env.list('LEGACY_SCAM_ADMINS', subcast=int, default=[])

SCAM_OWNERS = settings.bots.admin_id

SCAM_WORDS = [
    'скам', 'фейк гарант', 'кидает чеки тестового крипто-бота',
    'фейк'
]

adv_keywords = [
    "продаю", "продам", "куплю", "скупаю", "продажа", "покупка",
    "звезды", "звезда", "звёзд", "⭐", "stars",
    "нфт", "NFT", "username", "подарки", "гифты",
    "тон", "TON", "тоны",
    "курс", "цена", "цены", "прайс", "₽", "$", "грн", "USDT", "криптобот", "оплата",
    "гарант", "доверие", "отзывы", 'юзербот', 'хикка', 'хика', 'hika', 'hikka',
    'хикку', 'хику',
    "userbot", "модуль", "хостинг",
    "premium", "Telegram Premium", "прем",
    "аренда", "сдам", "юзы",
    "накрутка", "подписчики", "просмотры", "реакции", "бусты",
    "аккаунты", "отлега", "спамблок", "физ", "вирт",
    "обмен", "скидка", "оптом",
    "писать в лс", "пишите в лс", "писать @", "писать - @",
    "пишите - @", "пишите @"
]

adv_hikka_keywords = ['хикка', 'хика', 'hika', 'hikka', 'юзербот', 'userbot', 'хикку', 'хику']
security_keywords_hikka = [
    'продам', 'продаю', 'покупаю', 'куплю', 'захостю',
    'хостинг', 'установлю', 'установим', 'захощу', 'захостим',
    'sell', 'buy'
]

SYNDICATE_CHAT_GARANT = env.int('LEGACY_SYNDICATE_CHAT_GARANT', default=0)

SYNDICATE_CHATS = [SYNDICATE_CHAT_GARANT, *env.list('LEGACY_SYNDICATE_CHATS', subcast=int, default=[])]
SYNDICATE_GARANTS = env.list('LEGACY_SYNDICATE_GARANTS', subcast=int, default=[])

SYNDICATE_GARANT_TEG_MSG_IDS = {}

SYNDICATE_SYNDIBASE = env.int('LEGACY_SYNDICATE_SYNDIBASE', default=0)
SYNDIBASE_TOPIC_ID = 4
SYNDIBASE_USERNAME = 'syndibase'

SYNDICATE_OWNER = env.int('LEGACY_SYNDICATE_OWNER', default=0)
SYNDICATE_OWNER_NICK = settings_tricks['settings']['syndicate_owner_nick']
SYNDICATE_ZAM = env.int('LEGACY_SYNDICATE_ZAM', default=0)
SYNDICATE_ZAM_NICK = settings_tricks['settings']['syndicate_zam_nick']
SCAM_BASE_OWNER = env.int('LEGACY_SCAM_BASE_OWNER', default=0)
SCAM_BASE_ONWER_NICK = settings_tricks['settings']['scam_base_owner_nick']

CMD_TOPIC_ACCESS = env.list('LEGACY_CMD_TOPIC_ACCESS', subcast=int, default=[])

ADMIN_CHAT = env.int('LEGACY_ADMIN_CHAT', default=settings.bots.admin_chat_id)
COMMAND_LOG_CHAT_ID = env.int('LEGACY_COMMAND_LOG_CHAT_ID', default=0)
MIKO_HATSUNE_ARTS = env.int('LEGACY_MIKO_HATSUNE_ARTS', default=0)
GLOBAN_GIVE_CHAT = env.int('LEGACY_GLOBAN_GIVE_CHAT', default=0)
SYNDIBASE_PROOFS_CHAT_USERNAME = 'syndibase_proofs'

SPAM_MSG_FILTER = TTLCache(maxsize=10_000, ttl=555)
GARANT_CHAT_ADMINS = {}
SYNDICATE_ADMINS_CHAT = {}

class IMGs:
    main_img: int | None = None
    user_in_scam_db: int | None = None
    user_not_in_scam_db: int | None = None
    user_is_scam_admin: int | None = None
    user_in_partnership_scam_db: int | None = None


async def refresh_admin_chat_members(app_scam_db_helper: Client | None):
    SYNDICATE_ADMINS_CHAT.setdefault('admins', [])
    # Это не список админов скам-базы, а кэш всех участников ADMIN_CHAT.
    # Не очищаем его до успешной загрузки: временная ошибка Pyrogram не
    # должна превращать всех участников в "неизвестных" для статистики.
    if app_scam_db_helper:
        try:
            chat_users = [
                member.user.id
                async for member in app_scam_db_helper.get_chat_members(ADMIN_CHAT)
                if member.user
            ]
        except Exception:
            logger.exception('Не удалось обновить участников админ-чата %s', ADMIN_CHAT)
        else:
            SYNDICATE_ADMINS_CHAT['admins'].clear()
            SYNDICATE_ADMINS_CHAT['admins'].extend(chat_users)
            logger.info(
                'Кэш участников админ-чата %s обновлён: %d участников',
                ADMIN_CHAT,
                len(chat_users),
            )


async def initialize_data(bot: Bot, app_scam_db_helper: Client | None):
    GARANT_CHAT_ADMINS.setdefault('admins', []).clear()
    await refresh_admin_chat_members(app_scam_db_helper)

    # Setup syndicate garant chat admins
    if len(GARANT_CHAT_ADMINS['admins']) < 1:
        chat_admins = await bot.get_chat_administrators(SYNDICATE_CHAT_GARANT)
        admins_ids = [admin_id.user.id for admin_id in chat_admins]
        GARANT_CHAT_ADMINS['admins'].extend(admins_ids)

queue = asyncio.Queue()
