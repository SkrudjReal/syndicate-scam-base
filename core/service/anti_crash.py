"""Opt-in protection against users and messages from the crash emoji packs."""

import asyncio
import json
import logging
import time
from pathlib import Path
from typing import Iterable

from aiogram import BaseMiddleware
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from pyrogram.errors import FloodWait, UserAlreadyParticipant

from core.settings import SYNDICATE_CHATS


log = logging.getLogger("syndicate")

PACKS = {"tg_emoji_crash_fixture", "iiilllllliiii"}
EMOJI_IDS = {"5260615186980578434", "5255847811936725393"}
ACTIVE_MEMBER_STATUSES = {"owner", "creator", "administrator", "member"}


def _value(value):
    return getattr(value, "value", value)


def _as_int_set(values: Iterable) -> set[int]:
    result = set()
    if values is None:
        values = ()
    elif isinstance(values, (str, bytes, int)):
        values = (values,)

    try:
        iterator = iter(values)
    except TypeError:
        return result

    for value in iterator:
        try:
            result.add(int(value))
        except (TypeError, ValueError):
            continue
    return result


class AntiCrash(BaseMiddleware):
    """Middleware and scheduler for the opt-in anti-crash protection."""

    def __init__(self, bot, app, path=None):
        self.bot = bot
        self.app = app
        self.path = Path(
            path or Path(__file__).resolve().parents[2] / "anti_crash.json"
        )
        self.chats, self.blacklist, saved_known_chats = self._load_state()

        # Chats seen in updates are also targets for a global kick. Telegram
        # has no Bot API method for enumerating every chat the bot belongs to.
        self.known_chats = (
            set(SYNDICATE_CHATS) | set(self.chats) | saved_known_chats
        )
        self.emoji_cache: dict[str, tuple[bool, float]] = {}
        self._dialogs_checked_at = 0.0
        self.lock = asyncio.Lock()

    def _load_state(self) -> tuple[set[int], set[int], set[int]]:
        if not self.path.exists():
            return set(), set(), set()

        try:
            state = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError, TypeError):
            log.exception("Anti-crash: не удалось прочитать %s", self.path)
            return set(), set(), set()

        if not isinstance(state, dict):
            log.warning("Anti-crash: некорректный формат %s", self.path)
            return set(), set(), set()

        return (
            _as_int_set(state.get("chats", [])),
            _as_int_set(state.get("blacklist", [])),
            _as_int_set(state.get("known_chats", [])),
        )

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(
            json.dumps(
                {
                    "chats": sorted(self.chats),
                    "blacklist": sorted(self.blacklist),
                    "known_chats": sorted(self.known_chats),
                },
                ensure_ascii=False,
                indent=2,
            ),
            encoding="utf-8",
        )
        tmp.replace(self.path)

    @staticmethod
    def _is_group(chat) -> bool:
        return str(_value(getattr(chat, "type", ""))).lower() in {
            "group",
            "supergroup",
        }

    @staticmethod
    def _is_active_member(member) -> bool:
        if member is None:
            return False

        status = str(_value(getattr(member, "status", ""))).lower()
        if status in ACTIVE_MEMBER_STATUSES:
            return True

        return status == "restricted" and getattr(member, "is_member", False) is True

    @staticmethod
    def _active_profile_emoji_ids(user) -> tuple[str, ...]:
        emoji_status = getattr(user, "emoji_status", None)
        if not emoji_status:
            return ()

        until_date = getattr(emoji_status, "until_date", None)
        if until_date:
            try:
                if until_date.timestamp() <= time.time():
                    return ()
            except (AttributeError, TypeError, ValueError):
                pass

        ids = {
            str(value)
            for value in (
                getattr(emoji_status, "custom_emoji_id", None),
                # Kept for compatibility with newer Pyrogram releases.
                getattr(emoji_status, "pattern_custom_emoji_id", None),
            )
            if value
        }
        return tuple(ids)

    @staticmethod
    def _pack_name(value: str | None) -> str:
        value = (value or "").strip().lower().rstrip("/")
        return value.rsplit("/", 1)[-1]

    async def _has_forbidden_emoji(self, ids: Iterable) -> bool:
        normalized = {str(value) for value in ids if value}
        if not normalized:
            return False
        if normalized & EMOJI_IDS:
            return True

        now = time.monotonic()
        missing = [
            value
            for value in normalized
            if value not in self.emoji_cache or self.emoji_cache[value][1] <= now
        ]

        for offset in range(0, len(missing), 100):
            batch = missing[offset : offset + 100]
            stickers = await self.bot.get_custom_emoji_stickers(
                custom_emoji_ids=batch
            )
            sticker_by_id = {
                str(sticker.custom_emoji_id): sticker for sticker in stickers
            }
            expires_at = now + 3600
            for emoji_id in batch:
                sticker = sticker_by_id.get(emoji_id)
                self.emoji_cache[emoji_id] = (
                    bool(
                        sticker
                        and self._pack_name(getattr(sticker, "set_name", None)) in PACKS
                    ),
                    expires_at,
                )

        if len(self.emoji_cache) > 10_000:
            self.emoji_cache = {
                key: value
                for key, value in self.emoji_cache.items()
                if value[1] > now
            }

        return any(self.emoji_cache.get(value, (False, 0))[0] for value in normalized)

    async def _bot_request(self, method, chat_id: int, user_id: int) -> bool:
        for attempt in range(2):
            try:
                result = await method()
                return result is not False
            except TelegramRetryAfter as exc:
                if attempt:
                    log.warning(
                        "Anti-crash: TelegramRetryAfter chat=%s user=%s",
                        chat_id,
                        user_id,
                    )
                    return False
                await asyncio.sleep(exc.retry_after)
            except TelegramBadRequest as exc:
                # The user may already have left or been removed by another
                # handler. This is expected for the ban request.
                log.debug(
                    "Anti-crash: запрос не выполнен chat=%s user=%s: %s",
                    chat_id,
                    user_id,
                    exc,
                )
                return False
            except Exception:
                log.exception(
                    "Anti-crash: ошибка запроса chat=%s user=%s",
                    chat_id,
                    user_id,
                )
                return False

        return False

    async def _kick(self, chat_id: int, user_id: int) -> None:
        """Kick a user without leaving a permanent Telegram ban."""
        kicked = await self._bot_request(
            lambda: self.bot.ban_chat_member(chat_id, user_id),
            chat_id,
            user_id,
        )
        if not kicked:
            return

        # Bot API has no standalone kick method. unbanChatMember without
        # only_if_banned removes the user and leaves them able to rejoin.
        unbanned = await self._bot_request(
            lambda: self.bot.unban_chat_member(chat_id, user_id),
            chat_id,
            user_id,
        )
        if not unbanned:
            log.error(
                "Anti-crash: пользователь %s остался заблокирован в chat=%s "
                "после неудачного разбана",
                user_id,
                chat_id,
            )
        else:
            log.info("Anti-crash: пользователь %s кикнут из chat=%s", user_id, chat_id)

    async def _discover_app_chats(self) -> None:
        """Add group dialogs of app to the global kick target set."""
        if not self.app or time.monotonic() - self._dialogs_checked_at < 600:
            return

        self._dialogs_checked_at = time.monotonic()
        try:
            async for dialog in self.app.get_dialogs():
                chat = getattr(dialog, "chat", None)
                chat_type = str(_value(getattr(chat, "type", ""))).lower()
                if chat and chat_type in {"group", "supergroup"}:
                    self.known_chats.add(chat.id)
        except FloodWait as exc:
            log.warning(
                "Anti-crash: FloodWait при поиске чатов app (%s сек.)", exc.value
            )
        except Exception:
            log.exception("Anti-crash: не удалось получить чаты app")

    async def _kick_everywhere(self, user_id: int, current_chat_id: int | None = None):
        await self._discover_app_chats()
        targets = set(self.known_chats) | set(self.chats)
        if current_chat_id is not None:
            targets.add(current_chat_id)

        # Keep the requests sequentially: this is a global action and a burst
        # of bans across many chats is likely to hit Bot API flood limits.
        for chat_id in sorted(targets):
            await self._kick(chat_id, user_id)

    async def _blacklist_user(
        self, user_id: int, current_chat_id: int | None = None
    ) -> None:
        user_id = int(user_id)
        async with self.lock:
            is_new = user_id not in self.blacklist
            self.blacklist.add(user_id)
            if is_new:
                self.save()

        await self._kick_everywhere(user_id, current_chat_id)

    async def _inspect_profile(
        self, user_id: int, current_chat_id: int | None = None
    ) -> None:
        user_id = int(user_id)
        if user_id in self.blacklist:
            await self._kick_everywhere(user_id, current_chat_id)
            return
        if not self.app:
            return

        try:
            user = await self.app.get_users(user_id)
            if await self._has_forbidden_emoji(
                self._active_profile_emoji_ids(user)
            ):
                await self._blacklist_user(user_id, current_chat_id)
        except FloodWait as exc:
            log.warning(
                "Anti-crash: FloodWait при проверке профиля user=%s (%s сек.)",
                user_id,
                exc.value,
            )
        except Exception:
            log.exception("Anti-crash: не удалось проверить профиль user=%s", user_id)

    async def _message_has_forbidden_emoji(self, msg) -> bool:
        entities = (getattr(msg, "entities", None) or []) + (
            getattr(msg, "caption_entities", None) or []
        )
        ids = [
            entity.custom_emoji_id
            for entity in entities
            if str(_value(getattr(entity, "type", ""))).lower() == "custom_emoji"
            and getattr(entity, "custom_emoji_id", None)
        ]

        sticker = getattr(msg, "sticker", None)
        if sticker:
            if self._pack_name(getattr(sticker, "set_name", None)) in PACKS:
                return True
            if getattr(sticker, "custom_emoji_id", None):
                ids.append(sticker.custom_emoji_id)

        return await self._has_forbidden_emoji(ids)

    async def enable(self, msg) -> None:
        if getattr(msg, "sender_chat", None) or not getattr(msg, "from_user", None):
            await msg.answer(
                "Выполните /anti_crash от личного аккаунта администратора."
            )
            return

        try:
            admin = await self.bot.get_chat_member(msg.chat.id, msg.from_user.id)
            if str(_value(admin.status)).lower() not in {"creator", "administrator"}:
                await msg.answer("Команда доступна только администраторам этого чата.")
                return

            bot_member = await self.bot.get_chat_member(msg.chat.id, self.bot.id)
        except Exception:
            log.exception("Anti-crash: не удалось проверить права chat=%s", msg.chat.id)
            await msg.answer("Не удалось проверить права бота в этом чате.")
            return

        bot_status = str(_value(getattr(bot_member, "status", ""))).lower()
        is_bot_owner = bot_status in {"creator", "owner"}
        if not is_bot_owner and not getattr(bot_member, "can_restrict_members", False):
            await msg.answer(
                "Выдайте боту право «Блокировка пользователей» и повторите /anti_crash."
            )
            return
        if not is_bot_owner and not getattr(bot_member, "can_delete_messages", False):
            await msg.answer(
                "Выдайте боту право «Удаление сообщений» и повторите /anti_crash."
            )
            return
        if not self.app:
            await msg.answer("Pyrogram-сессия app не запущена. Защита не включена.")
            return

        try:
            account = await self.app.get_me()
            try:
                member = await self.app.get_chat_member(msg.chat.id, account.id)
                present = self._is_active_member(member)
            except Exception:
                present = False

            if not present:
                chat = await self.bot.get_chat(msg.chat.id)
                if getattr(chat, "username", None):
                    await self.app.join_chat(chat.username)
                else:
                    invite = await self.bot.create_chat_invite_link(
                        msg.chat.id, member_limit=1
                    )
                    try:
                        await self.app.join_chat(invite.invite_link)
                    finally:
                        await self.bot.revoke_chat_invite_link(
                            msg.chat.id, invite.invite_link
                        )
        except UserAlreadyParticipant:
            pass
        except Exception:
            log.exception("Anti-crash: app не удалось добавить в chat=%s", msg.chat.id)
            await msg.answer(
                "Не удалось добавить app в чат. Добавьте аккаунт вручную; "
                "для приватного чата боту также нужно право приглашения участников."
            )
            return

        async with self.lock:
            self.chats.add(msg.chat.id)
            self.known_chats.add(msg.chat.id)
            self.save()

        await msg.answer(
            "✅ Anti-crash включён. Проверка участников — раз в час с "
            "распределением нагрузки; входы и сообщения проверяются сразу."
        )

    async def scan(self, chat_id: int) -> None:
        async for member in self.app.get_chat_members(chat_id):
            user = getattr(member, "user", None)
            if not user:
                continue

            user_id = user.id
            if user_id in self.blacklist:
                await self._kick_everywhere(user_id, chat_id)
                continue

            if await self._has_forbidden_emoji(
                self._active_profile_emoji_ids(user)
            ):
                await self._blacklist_user(user_id, chat_id)

    async def worker(self) -> None:
        """Scan one chat at a time, with slots distributed over an hour."""
        next_scan: dict[int, float] = {}
        next_slot = 0.0

        while True:
            chats = sorted(self.chats)
            if not self.app or not chats:
                await asyncio.sleep(5)
                continue

            now = time.monotonic()
            due = [chat_id for chat_id in chats if next_scan.get(chat_id, 0) <= now]
            if not due or now < next_slot:
                if due:
                    wait_for = max(0.2, next_slot - now)
                else:
                    wait_for = max(
                        0.2,
                        min(next_scan.get(chat_id, now + 5) - now for chat_id in chats),
                    )
                await asyncio.sleep(min(wait_for, 5.0))
                continue

            chat_id = due[0]
            next_scan[chat_id] = now + 3600
            try:
                await self.scan(chat_id)
            except FloodWait as exc:
                next_scan[chat_id] = time.monotonic() + max(60, exc.value)
                log.warning(
                    "Anti-crash: FloodWait при парсе chat=%s (%s сек.)",
                    chat_id,
                    exc.value,
                )
            except Exception:
                log.exception(
                    "Anti-crash: парс участников завершился ошибкой chat=%s", chat_id
                )

            # Spread the next chat's scan over the hour. A long scan naturally
            # adds to the interval, so two chats are never parsed at once.
            next_slot = time.monotonic() + 3600 / max(len(chats), 1)

    async def __call__(self, handler, event, data):
        msg = getattr(event, "message", None) or getattr(
            event, "edited_message", None
        )

        if msg and self._is_group(getattr(msg, "chat", None)):
            chat_id = msg.chat.id
            self.known_chats.add(chat_id)

            text = getattr(msg, "text", None) or ""
            command = text.split(maxsplit=1)[0] if text else ""
            if command.lower().split("@", 1)[0] == "/anti_crash":
                await self.enable(msg)
                return

            if chat_id in self.chats:
                for user in getattr(msg, "new_chat_members", None) or []:
                    await self._inspect_profile(user.id, chat_id)

                try:
                    forbidden = await self._message_has_forbidden_emoji(msg)
                except Exception:
                    log.exception(
                        "Anti-crash: не удалось проверить сообщение chat=%s", chat_id
                    )
                    forbidden = False

                sender = getattr(msg, "from_user", None)
                if sender and sender.id in self.blacklist:
                    forbidden = True

                if forbidden:
                    try:
                        await self.bot.delete_message(chat_id, msg.message_id)
                    except TelegramBadRequest as exc:
                        log.debug(
                            "Anti-crash: сообщение уже удалено chat=%s message=%s: %s",
                            chat_id,
                            msg.message_id,
                            exc,
                        )
                    if sender and not getattr(msg, "sender_chat", None):
                        await self._blacklist_user(sender.id, chat_id)
                    return

        update = getattr(event, "chat_member", None)
        if update and self._is_group(getattr(update, "chat", None)):
            chat_id = update.chat.id
            self.known_chats.add(chat_id)
            if chat_id in self.chats:
                new_member = update.new_chat_member
                new_user = getattr(new_member, "user", None)
                if (
                    new_user
                    and self._is_active_member(new_member)
                    and not self._is_active_member(update.old_chat_member)
                ):
                    await self._inspect_profile(new_user.id, chat_id)

        return await handler(event, data)
