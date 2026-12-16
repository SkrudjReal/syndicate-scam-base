from textwrap import dedent
from typing import Any

_m = '<tg-emoji emoji-id="{}">{}</tg-emoji>'

class Emoji:
    syndi_heart = _m.format('6136304347996229631', '💙')
    syndi_heart_red = _m.format('6136645776421426803', '❤️')
    syndi_heart_orange = _m.format('6136330530116867116', '💛')
    yes_scam_book = _m.format('5348442887317122089', '📖')
    no_scam_book = _m.format('5350727663889708002', '📖')
    proofs = _m.format('5258500400918587241', '✍️')
    magnifier = _m.format('5231012545799666522', '🔍')
    syndi_diamond = _m.format('5316598530905753046', '💎')
    kick_like = _m.format('5454350746407419714', '❌')
    notify_heart_blue = _m.format('5348558911563655592', '🩵')
    yes_scam_book_red = _m.format('5348449183739180542', '📖')
    proofs_is_scam_red = _m.format('5348039246290644036', '📁')
    yes_scam_book_orange = _m.format('5348465225442028247', '📖')
    proofs_is_scam_orange = _m.format('5350660864263350280', '📁')


EMOJI_MAP = {
    "syndi_heart": Emoji.syndi_heart,
    "syndi_heart_red": Emoji.syndi_heart_red,
    "syndi_heart_orange": Emoji.syndi_heart_orange,
    "yes_scam_book": Emoji.yes_scam_book,
    "no_scam_book": Emoji.no_scam_book,
    "proofs": Emoji.proofs,
    "magnifier": Emoji.magnifier,
    "syndi_diamond": Emoji.syndi_diamond,
    "kick_like": Emoji.kick_like,
    "notify_heart_blue": Emoji.notify_heart_blue,
    "yes_scam_book_red": Emoji.yes_scam_book_red,
    "proofs_is_scam_red": Emoji.proofs_is_scam_red,
    "yes_scam_book_orange": Emoji.yes_scam_book_orange,
    "proofs_is_scam_orange": Emoji.proofs_is_scam_orange,
}


from typing import overload

@overload
def _inject_emoji_placeholders(value: dict) -> dict: ...
@overload
def _inject_emoji_placeholders(value: list) -> list: ...
@overload
def _inject_emoji_placeholders(value: tuple) -> tuple: ...
@overload
def _inject_emoji_placeholders(value: str) -> str: ...
@overload
def _inject_emoji_placeholders(value: Any) -> Any: ...

def _inject_emoji_placeholders(value):
    if isinstance(value, str):
        for key, emoji in EMOJI_MAP.items():
            value = value.replace(f"%({key})s", emoji)
        return value
    if isinstance(value, dict):
        return {k: _inject_emoji_placeholders(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_inject_emoji_placeholders(v) for v in value]
    if isinstance(value, tuple):
        return tuple(_inject_emoji_placeholders(v) for v in value)
    return value

tricks = {
    
    "start": {
        "welcome_text": dedent("""
        <i>%(syndi_diamond)s Добро пожаловать в СКАМ-БАЗУ от проекта SYNDICATE.%(yes_scam_book)s</i>

        <b>❓Что подразумевает в себе база, и что вы можете здесь найти?</b>
        • Вы можете узнать по юзеру/айди пользователя мошенник он или нет.
        • Сообщить о мошеннике можно в @syndibase.

        <b>❓👩‍🔧 Помощь по командам вы можете найти в меню <b>/scam_help</b></b>

        Если возникли трудности и вам нужна помощь, то команда <b>SYNDICATE</b> рада помочь
        """),
        "keyboard": "Клавиатура",
        "keyboard_del": "Наш чат @syndicate_chat"
    },
    
    "users": {
        "id_result": "🆔️ Пользователя {entity} равен <code>@{user_id}</code>",
        "status_scam": dedent("""
        %(magnifier)s Статус: Мошенник %(yes_scam_book)s
        Причина: {reason}
        """),
        "status_clean": "%(magnifier)s Статус: Простой пользователь ✅",
        "status_target": dedent("""
        Пользователь: @{mention}
        {status}
        <i>Данные могут быть не внесены или указаны неверно</i>
        """),
        "status_self": dedent("""
        Вы: {mention}
        {status}
        """),
    },
    
    "help_staff": {
        "spam_msg_1": dedent("""
        чат по нфт
        👇👇👇👇👇
        @nfttonbuys
        """).strip(),
        "garant_call_msg": dedent("""
        Созыв гарантов SYNDICATE{comment}
        {}
        """),
        "garant_call_msg1": dedent("""
        {comment}
        {}
        """),
        "not_syndicate_admin": "Вы не являетесь администратором Синдиката!",
    },
    
    "addions": {
        "protected_chat_member": "Действие недоступно для участника админ-чата «{mention}».",
        "scam_check_is_admin": dedent("""
        %(syndi_heart)s <b>Мику Хатсуне сообщает:</b>
        Пользователь «{mention}» является частью проекта <b>𝙎𝙔𝙉𝘿𝙄𝘾𝘼𝙏𝙀</b> %(syndi_diamond)s
        """),
        "scam_check_is_not_scam": dedent("""
        %(syndi_heart)s <b>Мику Хатсуне сообщает</b> — пользователь «{mention}» не числится в базе скамеров.
        
        <blockquote>%(notify_heart_blue)s<b> Для вашей безопасности рекомендуем использовать наших гарантов — </b>@syndicate_garant</blockquote>
        """),
        "scam_check_is_scam": dedent("""
        %(syndi_heart_red)s <b>Мику Хатсуне предупреждает</b> — пользователь «{mention}» находится в базе скамеров.
        %(yes_scam_book_red)s <b>Причина:</b> {reason}
        %(proofs_is_scam_red)s <b>Пруфы:</b> {proofs} • {proofs_reserve}
        • Кто внес(ла) {admin_mention}

        <blockquote>%(notify_heart_blue)s<b> Для вашей безопасности рекомендуем использовать наших гарантов — </b>@syndicate_garant</blockquote>
        """),
        "scam_check_is_scam_2": dedent("""
        %(syndi_heart_red)s <b>Мику Хатсуне предупреждает</b> — пользователь «{mention}» находится в базе скамеров.
        %(yes_scam_book_red)s <b>Причина:</b> {reason}
        %(proofs_is_scam_red)s <b>Пруфы:</b> {proofs} • {proofs_reserve}
        • Кто внес(ла) {admin_mention}

        <blockquote>%(notify_heart_blue)s<b> Для вашей безопасности рекомендуем использовать наших гарантов — </b>@syndicate_garant
        Как выйти со скам базы? <a href="https://t.me/syndibase/10433/191875">Нажмите тут</a></blockquote>
        """),
        "scam_check_is_partner": dedent("""
        <tg-emoji emoji-id="5195033767969839232">🚀</tg-emoji> «{mention}» <b>Партнёр проекта:</b>
        <tg-emoji emoji-id="5264842521426542874">✅</tg-emoji> Официальное сотрудничество с базой SYNDICATE
        """),
        "scam_check_is_scam_partnership": dedent("""
        %(syndi_heart_orange)s <b>Мику Хатсуне предупреждает</b> — я проверила профиль «{mention}».
        <tg-emoji emoji-id="5447644880824181073">⚠️</tg-emoji> <b>Статус:</b> Сотрудничает со скамером
        %(yes_scam_book_orange)s <b>Причина:</b> {reason}
        %(proofs_is_scam_orange)s <b>Пруфы:</b> {proofs}
        <blockquote>Решение о доверии — на вашей стороне, мы лишь предупреждаем</blockquote>

        Кто внес(ла) {admin_mention}
        """),
        "scam_check_is_suspicious": dedent("""
        %(syndi_heart_orange)s <b>Мику Хатсуне предупреждает</b> — я проверила профиль «{mention}».
        <tg-emoji emoji-id="5447644880824181073">⚠️</tg-emoji> <b>Статус:</b> Подозрительный пользователь
        %(yes_scam_book_orange)s <b>Причина:</b> {reason}
        %(proofs_is_scam_orange)s <b>Пруфы:</b> {proofs}
        • Кто внес(ла) {admin_mention}
        
        <blockquote>%(notify_heart_blue)s<b> Для вашей безопасности рекомендуем использовать наших гарантов — </b>@syndicate_garant
        <i>- Решение о доверии — на вашей стороне, мы лишь предупреждаем</i></blockquote>
        """),
        "username_not_found": dedent("""
        %(magnifier)s Юзернейм {link} не найден, используйте айди.

        <blockquote><code>.ид @{link}</code></blockquote>
        """),
        "username_not_found_auto": dedent("""
        %(magnifier)s Юзернейм {link} не найден, используйте айди добавив в скам базу самостоятельно.

        <blockquote><code>.ид @{link}</code></blockquote>
        """),
        "user_not_in_scam": "%(no_scam_book)s Пользователя «{mention}» нету в скам базе",
        "user_removed": "✅ Пользователь {mention} вынесен из скам-базы",
        "need_reply_list": "%(kick_like)s Эта команда работает только реплаем на сообщение со списком айди.",
        "need_reply_album": "Попробуйте реплайнуть сообщение по первой картинке или тексту, сообщение является альбомом..",
        "ids_not_found": "%(kick_like)s Не найдено ни одного айди в списке реплая.",
        "proofs_empty": "Нету",
        "list_too_long_suffix": dedent("""

        Слишком длинный список, юзеры добавлены но не отображены в списке.
        """),
        "add_scam_added": dedent("""
        %(yes_scam_book)s Пользователь «{target_mention}» внесен в скам базу
        <b>💬 Причина:</b> {reason}
        <b>%(proofs)s Пруфы:</b> {proofs}

        Кто внес(ла) {admin_mention}
        """),
        "add_scam_exists": dedent("""
        %(yes_scam_book)s Пользователь «{target_mention}» уже находится в скам базе
        <b>💬 Причина:</b> {reason}
        <b>%(proofs)s Пруфы:</b> {proofs}
        """),
        "add_scam_list_added": dedent("""
        %(yes_scam_book)s Пользователи списка внесены в скам базу
        <blockquote expandable>{mentions}{suffix}</blockquote>
        <b>💬 Причина:</b> {reason}
        <b>%(proofs)s Пруфы:</b> {proofs}

        Кто внес(ла) {admin_mention}
        <b>Внесено</b> {approved} / <b>перезаписаны(сущ)</b> {denied}
        """),
        "remove_scam_list_removed": dedent("""
        ✅ Пользователи списка вынесены из скам-базы
        <blockquote expandable>{mentions}{suffix}</blockquote>

        Кто вынес(ла) {admin_mention}
        <b>Вынесено</b> {approved} / <b>не найдено</b> {denied}
        """),
        "auto_scam_exists": dedent("""
        %(yes_scam_book)s Пользователь «{target_mention}» уже находится в скам базе
        <b>💬 Причина:</b> {reason}
        <b>%(proofs)s Пруфы:</b> {proofs}

        Кто внес(ла) {admin_mention}
        """),
        "auto_scam_added": dedent("""
        %(yes_scam_book)s Пользователь «{target_mention}» внесен в скам базу
        <b>💬 Причина:</b> {reason}
        <b>%(proofs)s Пруфы:</b> {proofs}

        Кто внес(ла) {admin_mention}
        """),
        "admin_added": "%(syndi_diamond)s {mention} добавлен(а) в админы",
        "admin_removed": "%(kick_like)s {mention} удален(а) из админов",
        "admin_list_title": dedent("""
        <b>%(syndi_diamond)s Список админов скам базы</b>

        <blockquote>{adminlist}</blockquote>
        """),
        "scam_list_title": dedent("""
        <b>📃 Список пользователей в скам базе</b>

        <blockquote>{scamlist}</blockquote>
        """),
        "join_chat_error": dedent("""
        %(kick_like)s Не удалось зайти в чат, проверьте ссылку на правильность.
        Если вход в чат по заявке, подождите пока админ одобрит заявку и повторите запрос.
        """),
        "pars_start": "%(magnifier)s Начинаю парсить чат «{title}», это может занять время...",
        "pars_20": dedent("""
        %(magnifier)s Продолжаю парсить чат «{title}»...
        Завершено на: 20% ({num} смс)
        """),
        "pars_50": dedent("""
        %(magnifier)s Продолжаю парсить чат «{title}»...
        Завершено на: 50% ({num} смс)
        """),
        "pars_80": dedent("""
        %(magnifier)s Продолжаю парсить чат «{title}»...
        Завершено на: 80% ({num} смс)
        """),
        "pars_file_caption": "Список скамеров чата «<b>{title}</b>» ({source})",
        "pars_text_caption": dedent("""
        📃 Список скамеров чата «<b>{title}</b>» ({source})

        <blockquote expandable>{scammers}</blockquote>
        Всего: {total}
        """),
        "cmd_help": dedent("""
        <b>⚙️ Команды SYNDICATE SCAM BASE</b>

        <b>🛡 Для админов базы</b>
        <blockquote expandable><code>+/-скам @user</code> — внести в базу или удалить. При вносе укажите причину с новой строки.
        <code>+/-скам список</code> — внести или удалить список в ответ на сообщение с ID.
        <code>+скам аи @user</code> — внести с помощью ИИ. Можно добавить контекст.
        <code>глобан @user</code>, <code>бан @user</code>, <code>/ban @user</code> — автовнос по причине с новой строки.
        <code>+/-скам сотрудник @user</code> — добавить или убрать сотрудника. При добавлении нужна причина с новой строки.
        <code>+/-скам подозр @user</code> — отметить подозрительного пользователя или снять отметку.
        <code>+/-синди партнер @user</code> — добавить или убрать партнёра.
        <code>+/-скам искл @user</code> — изменить список исключений из автовноса.
        <code>админлист</code> — админы и репутация.
        <code>скамлист</code> — записи базы.
        <code>скам заявки</code> — непроверенные заявки по 10 на странице.
        <code>скам стата</code> — за сегодня. Добавьте <code>неделя</code> или число дней.</blockquote>

        <b>🔑 Для владельцев базы</b>
        <blockquote expandable><code>+/-админ @user</code> — назначить или снять админа.
        <code>скам логи @user</code> — скачать журнал действий админа.
        <code>скампарс чат [лимит] ссылка</code> — список участников или авторов сообщений. Лимит относится к сообщениям.</blockquote>

        <b>🛠 Команды в чатах</b>
        <blockquote expandable><code>+/-стафф аватар</code> — установить фото или убрать его. Пришлите фото с командой или ответьте на него.
        <code>+/-стафф текст</code> — задать или сбросить подпись. Текст с новой строки, {mention} — упоминание.
        <code>анбан @user</code> — снять бан.
        <code>.линк</code> — получить ссылку на чат.
        <code>.апрув @user</code> — одобрить вступление.
        <code>.сдел</code> — удалить сообщение и команду.
        <code>.спин</code> — закрепить без уведомления.
        <code>.текст текст</code> — написать от имени бота.
        <code>.пересыл @user</code> — переслать сообщение в ответе.
        <code>!рестарт</code> — перезапустить бота.</blockquote>

        <b>🤖 Команды ИИ</b>
        <blockquote expandable><code>/ai_check</code> или <code>скам аи</code> — проверить метаданные и происхождение файла.
        <code>/ai текст</code> — анализ текста, фото, альбома, видео, TXT или HTML. Можно ответить на сообщение.
        <code>/ai_img</code> — создать арт Мику.
        <code>мику хатсуне</code> — случайная фраза Мику.</blockquote>

        <b>👤 Общие команды</b>
        <blockquote expandable><code>скам @user</code>, <code>чек @user</code>, <code>/check @user</code> — проверить пользователя. В личке достаточно юзернейма или ID.
        <code>ид</code> — ваш ID или ID автора сообщения в ответе.
        <code>скам лс</code>, <code>мику лс</code>, <code>бот лс</code> — открыть личку бота.
        <code>/dev</code>, <code>/developer</code> — разработчик.
        <code>/scam_help</code>, <code>/help</code>, <code>помощь</code>, <code>хелп</code>, <code>скам хелп</code>, <code>скам помощь</code>, <code>скам команды</code> — эта справка.</blockquote>

        <b>📌 Примечания</b>
        <blockquote expandable><code>@user</code> — сообщение реплаем, <code>@username</code>, <code>@777000</code>.
        <code>+/-</code> — выберите один знак. Плюс добавляет, минус убирает.
        За каждый внос админ получает +1 к репутации.
        Автовнос в отслеживаемых чатах срабатывает по словам «скам», «фейк гарант», «кидает чеки тестового крипто-бота», «фейк».</blockquote>

        <a href="https://t.me/syndibase">SYNDICATE BASE</a>
        """),

        'img_paths': {
            'user_not_in_scam_db': 'media/user_not_in_scam_db.jpg',
            'user_in_scam_db': 'media/user_in_scam_db.jpg',
            'user_in_partnership_scam_db': 'media/user_in_partnership_scam_db.jpg',
            'user_is_scam_admin': 'media/user_is_scam_admin.jpg',
        },
        
        'exclusion_user_exists': '<tg-emoji emoji-id="5350448452360758866">✏️</tg-emoji> {mention} уже есть в списке исключений',
        'exclusion_user_not_exists': '<tg-emoji emoji-id="5350448452360758866">✏️</tg-emoji> {mention} нет в списке исключений',
        'exclusion_user_added': '<tg-emoji emoji-id="6138879610386912023">✅</tg-emoji> {mention} добавлен в список исключений\n\n<blockquote>Пользователь не будет добавлен в скам базу даже если будет найден в чатах скамеров.</blockquote>',
        'exclusion_user_deleted': '<tg-emoji emoji-id="5350353688202339507">✏️</tg-emoji> {mention} удален из списка исключений',
        'scam_check_is_exclusion_user': dedent("""
            %(syndi_heart)s <b>Мику Хатсуне сообщает:</b>
            <tg-emoji emoji-id="5348069530105046198">✏️</tg-emoji> Пользователь «{mention}» находится в списке исключений, он не будет добавлен в скам базу даже если будет найден в чатах скамеров.
        """),
    },

    "partnerships": {
        "username_not_found": dedent("""
        %(magnifier)s Юзернейм {link} не найден, используйте айди.

        <blockquote><code>.ид @{link}</code></blockquote>
        """),
        "proofs_empty": "Нету",
        "scam_partnership_added": dedent("""
        %(yes_scam_book)s Скам-сотрудник «{target_mention}» добавлен в базу скам-сотрудников
        <b>💬 Причина:</b> {reason}
        <b>%(proofs)s Пруфы:</b> {proofs}

        Кто внес(ла) {admin_mention}
        """),
        "scam_partnership_updated": dedent("""
        ✏️ Скам-сотрудник «{target_mention}» уже был в базе, запись обновлена
        <b>💬 Причина:</b> {reason}
        <b>%(proofs)s Пруфы:</b> {proofs}

        Кто обновил(а) {admin_mention}
        """),
        
        "scam_check_is_partner": dedent("""
        <tg-emoji emoji-id="5195033767969839232">🚀</tg-emoji> «{mention}» <b>Партнёр проекта:</b>
        <tg-emoji emoji-id="5264842521426542874">✅</tg-emoji> Официальное сотрудничество с базой SYNDICATE
        """),
        
        "syndi_partner_added": "%(syndi_diamond)s бизнес-партнер Синдиката добавлен: {target_mention}",
        "syndi_partner_exists": '<tg-emoji emoji-id="5195033767969839232">🚀</tg-emoji> «{target_mention}» уже является партнёром проекта SYNDICATE',
        "syndi_partner_removed": "✅ Бизнес-партнер Синдиката удален: {target_mention}",
        "syndi_partner_not_found": "ℹ️ {target_mention} не найден в списке бизнес-партнеров Синдиката",
        "scam_partnership_removed": "✅ Скам-сотрудник удален из базы: {target_mention}",
        "scam_partnership_not_found": "ℹ️ {target_mention} не найден в базе скам-сотрудников",
        "already_scam_partnership_prefix": dedent("""
        %(kick_like)s Пользователь уже есть в скам базе как сотрудничающий со скамерами.

        """),
        "suspicious_user_added": dedent("""
        %(yes_scam_book)s Подозрительный пользователь «{target_mention}» добавлен в базу
        <b>💬 Причина:</b> {reason}
        <b>%(proofs)s Пруфы:</b> {proofs}

        Кто внес(ла) {admin_mention}
        """),
        "suspicious_user_updated": dedent("""
        ✏️ Подозрительный пользователь «{target_mention}» уже был в базе, запись обновлена
        <b>💬 Причина:</b> {reason}
        <b>%(proofs)s Пруфы:</b> {proofs}

        Кто внес(ла) {admin_mention}
        """),
        "suspicious_user_removed": "✅ Подозрительный пользователь удален из базы: {target_mention}",
        "suspicious_user_not_found": "ℹ️ {target_mention} не найден в базе подозрительных",
        "already_suspicious_prefix": dedent("""
        %(kick_like)s Пользователь уже есть в базе как подозрительный.

        """),
    },
    
    "settings": {
        "syndicate_owner_nick": dedent("""
        %(syndi_heart)s <b>Мику Хатсуне сообщает:</b>
        {} — Госпожа <b>𝙎𝙔𝙉𝘿𝙄𝘾𝘼𝙏𝙀</b> %(syndi_diamond)s
        """),
        "syndicate_zam_nick": dedent("""
        %(syndi_heart)s <b>Мику Хатсуне сообщает:</b>
        {} — Правая рука владычицы <b>𝙎𝙔𝙉𝘿𝙄𝘾𝘼𝙏𝙀</b> %(syndi_diamond)s
        """),
        "scam_base_owner_nick": dedent("""
        %(syndi_heart)s <b>Мику Хатсуне сообщает:</b>
        {} — Ваше высочество в <b>𝙎𝙔𝙉𝘿𝙄𝘾𝘼𝙏𝙀-SCAM-BASE</b> %(syndi_diamond)s
        """),
    },

    "admin_staffs": {
        "no_access": "%(kick_like)s Команда доступна только участникам команды Syndicate.",
        "avatar_need_photo": "%(kick_like)s Отправьте фото с командой или сделайте реплай на фото.",
        "avatar_saved": "✅ Аватар для check_scam сохранен для {target_mention} (<code>{target_id}</code>). Другие настройки профиля не изменены.",
        "avatar_removed": "✅ Аватар для check_scam удален для {target_mention}.",
        "avatar_not_set": "ℹ️ У {target_mention} не установлен кастомный аватар.",
        "text_need_body": "%(kick_like)s После команды укажите текст с новой строки.",
        "text_saved": "✅ Кастомный текст сохранен для {target_mention} (<code>{target_id}</code>). Другие настройки профиля не изменены. Можно использовать плейсхолдер {{mention}}.",
        "text_removed": "✅ Кастомный текст удален для {target_mention}.",
        "text_not_set": "ℹ️ У {target_mention} не установлен кастомный текст.",
        "miku_quotes": [
            "О мой господин {mention}, это я, Мику Хатсуне. Ваша улыбка ярче утренней звезды.",
            "{mention}, в шелесте ветра я слышу ваше имя, и сердце мое поет о вас.",
            "Мой дорогой {mention}, пусть этот день будет мягким, как мелодия под луной.",
            "{mention}, вы так красивы, что даже тишина рядом с вами становится стихом.",
            "О господин {mention}, я рядом, чтобы вдохновлять вас на великие дела.",
        ],
    },
    
    'bot_pm': {
        'bot_pm': '<tg-emoji emoji-id="5388795032775968174">👋</tg-emoji> Личка бота открыта <b><a href="https://t.me/{bot_username}">здесь</a></b>',
    }
}

tricks = _inject_emoji_placeholders(tricks)
