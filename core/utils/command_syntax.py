"""Usage validation shared by message/caption commands before external calls."""
import re
from aiogram import html
from core.data import texttriggers as trg

PARSER_USAGE = ('скампарс чат https://t.me/example_chat\n'
                'скампарс чат 5000 https://t.me/+invite_hash\n'
                'Лимит: 1–1000000, указывается перед ссылкой.')


def usage_message(usage):
    return '⚠️ Неверный формат команды. Используйте:\n\n<blockquote><code>' + html.quote(usage) + '</code></blockquote>'


# Longest command heads come first so +скам аи/list never fall into +скам.
RULES = [
    (r'[!./]?скам\s+аи', re.compile(r'[!./]?скам\s+аи\s*', re.I), 'скам аи (ответом на медиа)\n/ai_check (ответом на медиа)'),
    (r'[!./+]?скампарс(?:\s+чат)?', trg.chat_scammers_pars, PARSER_USAGE),
    (r'\+(?:скам|скм)\s+аи', trg.add_scam_ai, '+скам аи @username [контекст]\nИли ответьте командой +скам аи на сообщение.'),
    (r'\+(?:скам|скм)\s+список', trg.add_scam_list, '+скам список\nПричина (ответом на список)'),
    (r'-(?:скам|скм)\s+список', trg.remove_scam_list, '-скам список (ответом на список)'),
    (r'[+-](?:скам|скм)\s+искл', trg.addrm_exclusion_user, '+скам искл @username\n-скам искл @username\nИли ответом на сообщение.'),
    (r'\+(?:скам|скм)\s+(?:сотрудник|сотруд)', trg.add_scam_partnership, '+скам сотрудник @username\nПричина'),
    (r'-(?:скам|скм)\s+(?:сотрудник|сотруд)', trg.remove_scam_partnership, '-скам сотрудник @username (или ответом)'),
    (r'\+(?:скам|скм)\s+(?:подозрительный|подозрительная|подозр)', trg.add_suspicious_user, '+скам подозр @username\nПричина'),
    (r'-(?:скам|скм)\s+(?:подозрительный|подозрительная|подозр)', trg.remove_suspicious_user, '-скам подозр @username (или ответом)'),
    (r'\+синди\s+партнер', trg.add_syndi_partner, '+синди партнер @username (или ответом)'),
    (r'-синди\s+партнер', trg.remove_syndi_partner, '-синди партнер @username (или ответом)'),
    (r'\+стафф\s+аватар', trg.set_staff_avatar, '+стафф аватар (с фото или ответом на фото)'),
    (r'-стафф\s+аватар', trg.remove_staff_avatar, '-стафф аватар'),
    (r'\+стафф\s+текст', trg.set_staff_text, '+стафф текст\nТекст профиля'),
    (r'-стафф\s+текст', trg.remove_staff_text, '-стафф текст'),
    (r'\+(?:скам|скм)', trg.add_scam, '+скам @username\nПричина\nИли ответом на сообщение.'),
    (r'-(?:скам|скм)', trg.remove_scam, '-скам @username (или ответом)'),
    (r'[+-]админ', trg.add_admin, '+админ @username\n-админ @username\nИли ответом на сообщение.'),
    (r'[!./]?скам\s+логи', trg.scam_admin_logs, 'скам логи @username (или ответом)'),
    (r'[!./]?скам\s+заявки', trg.scam_reports_list_cmd, 'скам заявки'),
    (r'[!./]?(?:помощь|хелп|скам\s+(?:хелп|помощь|команды))|/(?:help|scam_help)', trg.help_cmd, '/scam_help'),
    (r'[!./]?скамлист', trg.scamlist, 'скамлист'),
    (r'[!./]?админлист', trg.admin_list, 'админлист'),
    (r'[!./]?(?:скам|чек)|/check', trg.check_scam, 'чек @username (или ответом)\n/check @username'),
    (r'[!./]?(?:глобан|бан)|/ban', trg.auto_scam, 'бан @username\nПричина'),
]
RULES.insert(2, (r'[!./]?скам\s+стата', re.compile(r'[!./]?скам стата(?:\s+(?:неделя|[1-9]\d{0,2}))?', re.I), 'скам стата\nскам стата неделя\nскам стата 3'))
RULES += [
    (r'[.!/]?анбан', re.compile(r'[.!/]?анбан\s+(?:@[A-Za-z0-9_]{4,32}|\d{1,20})',re.I), 'анбан @username\nанбан 123456789'),
    (r'\.апрув', re.compile(r'\.апрув\s+@[A-Za-z0-9_]{4,32}',re.I), '.апрув @username'),
    (r'\.пересыл', re.compile(r'\.пересыл\s+@[A-Za-z0-9_]{4,32}',re.I), '.пересыл @username (ответом на сообщение)'),
    (r'\.текст', re.compile(r'\.текст\s+\S[\s\S]*',re.I), '.текст Текст сообщения'),
    (r'\.линк', re.compile(r'\.линк',re.I), '.линк'),
    (r'\.спин', re.compile(r'\.спин',re.I), '.спин (ответом на сообщение)'),
    (r'\.сдел', re.compile(r'\.сдел',re.I), '.сдел (ответом на сообщение)'),
    (r'!рестарт', re.compile(r'!рестарт',re.I), '!рестарт'),
    (r'[!./]гаранты', re.compile(r'[!./]гаранты[\s\S]*',re.I), '!гаранты [описание сделки]'),
    (r'[!./]?(?:скам|мику|бот)\s+лс', re.compile(r'[!./]?(?:скам|мику|бот) лс',re.I), 'скам лс'),
    (r'ид', re.compile(r'ид',re.I), 'ид (можно ответом на сообщение)'),
    (r'статус', re.compile(r'статус(?:  👤)?',re.I), 'статус\n/status'),
    (r'мику\s+хатсуне', re.compile(r'мику хатсуне',re.I), 'мику хатсуне'),
]


def command_syntax_error(message):
    text = message.text or message.caption or ''
    if not text or getattr(message, 'forward_origin', None) or getattr(message, 'sender_chat', None):
        return None
    # Commands addressed to another bot are outside this bot's validation scope.
    slash = re.match(r'^/([a-z_]+)(?:@([a-z0-9_]+))?(?=\s|$)', text, re.I)
    if slash and slash[2] and slash[2].lower() not in {'scambasenft_bot','syndicat_scam_db_bot'}:
        return None
    candidates = []
    for head, pattern, usage in RULES:
        head_match = re.match(r'^(?:' + head + r')(?=\s|$|@)', text, re.I)
        if head_match:
            candidates.append((head_match.end(), pattern, usage))
    for _, pattern, usage in sorted(candidates, key=lambda item: item[0], reverse=True):
        match = pattern.fullmatch(text)
        if not match:
            return usage_message(usage)
        if pattern is trg.chat_scammers_pars and int(match['limit'] or 5000) > 1000000:
            return usage_message(usage)
        if pattern is trg.add_scam_ai:
            if not match['target'] and not getattr(message, 'reply_to_message', None):
                return usage_message(usage)
            if not match['target'] and re.match(r'\+(?:скам|скм)\s+аи\s+(?:@|https?://|\d)', text, re.I):
                return usage_message(usage)
        if pattern is trg.add_scam and not '\n' in text:
            return usage_message(usage)
        if pattern in (trg.add_scam_list, trg.remove_scam_list) and not getattr(message, 'reply_to_message', None):
            return usage_message(usage)
        if pattern in (trg.add_scam, trg.remove_scam, trg.add_admin, trg.check_scam,
                       trg.addrm_exclusion_user, trg.add_syndi_partner, trg.remove_syndi_partner,
                       trg.add_suspicious_user, trg.remove_suspicious_user,
                       trg.add_scam_partnership, trg.remove_scam_partnership):
            if not getattr(message, 'reply_to_message', None) and not re.search(trg.re_link_sup, text.splitlines()[0]):
                return usage_message(usage)
        return None
    if slash:
        command = slash[1].lower()
        if command in {'ai','start'}:
            return None  # Free-form analysis/context and deep links.
        if command == 'status':
            if not re.fullmatch(r'/status(?:@(?:scambasenft_bot|syndicat_scam_db_bot))?(?:\s+\d{1,20})?', text, re.I):
                return usage_message('/status\n/status 123456789')
            return None
        if command in {'dev','developer','info','ai_img','ai_check','anti_crash'}:
            if text.split(maxsplit=1)[0] != text.strip():
                return usage_message('/'+command)
            return None
        return usage_message('/scam_help')
    return None
