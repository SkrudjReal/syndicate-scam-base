from cachetools import TTLCache
from time import monotonic
from aiogram import Bot, html
from pyrogram import Client, enums, filters, raw, utils
from pyrogram.errors import UserNotParticipant, ChannelPrivate, FloodWait
from pyrogram.handlers import ChatMemberUpdatedHandler, MessageHandler, RawUpdateHandler
from pyrogram.types import ChatMemberUpdated, Message

from core.settings import ADMIN_CHAT, logger


_ACTIVE_MEMBER_STATUSES = {
    enums.ChatMemberStatus.MEMBER,
    enums.ChatMemberStatus.ADMINISTRATOR,
    enums.ChatMemberStatus.OWNER,
}


class JoinNotificationHandler:
    """Sends an admin-chat notification when the user account joins a chat."""

    def __init__(self, bot: Bot, account_id: int) -> None:
        self.bot = bot
        self.account_id = account_id
        # A join can arrive as both a service message and a participant update.
        self._notified_chats = TTLCache(maxsize=1024, ttl=10)
        self._notifying = set()
        self.pending_chats = {}
        self._request_context = {}
        self._checking = set()
        self._retry_after = 0

    def remember_command(self, chat, *, command, chat_link) -> None:
        key = chat.id or chat_link
        self._request_context[key] = {'command': command, 'chat_link': chat_link}

    def track_request(self, chat, *, command=None, chat_link=None) -> None:
        key = chat.id or chat_link
        if key is None:
            return
        self.pending_chats[key] = chat
        if command:
            self.remember_command(chat, command=command, chat_link=chat_link)

    async def check_pending(self, app: Client, chat_id=None) -> None:
        if monotonic() < self._retry_after:
            return
        for target in list(self.pending_chats):
            if chat_id is not None and isinstance(target, int) and target != chat_id:
                continue
            if target in self._checking:
                continue
            self._checking.add(target)
            try:
                chat = self.pending_chats[target]
                if chat.id is None:
                    chat = await app.get_chat(target)
                    if chat.id is None:
                        continue
                if chat_id is not None and chat.id != chat_id:
                    continue
                member = await app.get_chat_member(chat.id, self.account_id)
                if self._is_active_member(member):
                    await self._notify(chat, request_key=target)
            except (UserNotParticipant, ChannelPrivate):
                pass  # The request is still pending or access was refused.
            except FloodWait as error:
                self._retry_after = monotonic() + max(1, int(error.value))
                return
            except Exception:
                logger.exception('Не удалось проверить заявку в чат %s', target)
            finally:
                self._checking.discard(target)

    async def on_raw_update(self, client, update, _users, _chats):
        if isinstance(update, raw.types.UpdateChannel):
            await self.check_pending(client, utils.get_channel_id(update.channel_id))

    @staticmethod
    def _chat_title(chat) -> str:
        return getattr(chat, "title", None) or getattr(chat, "username", None) or str(chat.id)

    @staticmethod
    def _is_active_member(member) -> bool:
        if member is None:
            return False

        if member.status in _ACTIVE_MEMBER_STATUSES:
            return True

        return (
            member.status == enums.ChatMemberStatus.RESTRICTED
            and member.is_member is True
        )

    async def _notify(self, chat, *, request_key=None, client=None) -> None:
        chat_id = getattr(chat, "id", None)
        if chat_id is None or chat_id in self._notified_chats or chat_id in self._notifying:
            return
        # Reserve synchronously, before resolving invite links or sending.
        self._notifying.add(chat_id)
        try:
            await self._send_notification(chat, request_key=request_key, client=client)
        finally:
            self._notifying.discard(chat_id)

    async def _send_notification(self, chat, *, request_key=None, client=None) -> None:
        chat_id = chat.id

        # Invite previews may have no chat ID. Resolve their original links when
        # the service update supplies the ID, rather than losing the command.
        if request_key is None:
            request_key = chat_id
            if client and chat_id not in self._request_context:
                for key in list(self._request_context):
                    if not isinstance(key, str):
                        continue
                    try:
                        resolved = await client.get_chat(key)
                    except (UserNotParticipant, ChannelPrivate):
                        continue
                    if resolved.id == chat_id:
                        request_key = key
                        break
        self._notified_chats[chat_id] = True
        title = html.quote(self._chat_title(chat))
        context = self._request_context.get(request_key, {})
        username = getattr(chat, 'username', None)
        link = context.get('chat_link') or (
            f'https://t.me/{username}' if username else getattr(chat, 'invite_link', None)
        )
        if not link:
            link = (f'https://t.me/c/{str(chat_id)[4:]}' if str(chat_id).startswith('-100')
                    else f'tg://openmessage?chat_id={chat_id}')
        mention = f'<a href="{html.quote(link)}"><b>{title}</b></a>'
        text = f"✅ Заявка на вступление в скам-тиму «{mention}» одобрена!"
        if context.get('command'):
            text += '\n\n<blockquote><code>' + html.quote(context['command']) + '</code></blockquote>'

        try:
            # The notification must be sent by the aiogram bot, not by the user account.
            await self.bot.send_message(
                ADMIN_CHAT,
                text,
                disable_web_page_preview=True,
            )
            self.pending_chats.pop(request_key, None)
            self._request_context.pop(request_key, None)
        except Exception:
            self._notified_chats.pop(chat_id, None)
            logger.exception("Не удалось отправить уведомление о входе в чат %s", chat_id)

    async def on_new_chat_members(self, _client: Client, message: Message) -> None:
        if not any(
            getattr(member, "id", None) == self.account_id
            for member in (message.new_chat_members or [])
        ):
            return

        await self._notify(message.chat, client=_client)

    async def on_chat_member_updated(
        self,
        _client: Client,
        update: ChatMemberUpdated,
    ) -> None:
        new_member = update.new_chat_member
        new_user = getattr(new_member, "user", None)

        if not new_user or new_user.id != self.account_id:
            return
        if not self._is_active_member(new_member):
            return
        if self._is_active_member(update.old_chat_member):
            return

        await self._notify(update.chat, client=_client)

    def register(self, app: Client) -> None:
        app.add_handler(
            MessageHandler(self.on_new_chat_members, filters.new_chat_members)
        )
        app.add_handler(ChatMemberUpdatedHandler(self.on_chat_member_updated))
        app.add_handler(RawUpdateHandler(self.on_raw_update), group=1)


async def register_join_notification_handler(app: Client, bot: Bot) -> None:
    account = await app.get_me()
    handler = JoinNotificationHandler(bot, account.id)
    app.join_notifications = handler
    handler.register(app)
    logger.info("Обработчик входа аккаунта в чаты зарегистрирован для %s", account.id)
