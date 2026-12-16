import re

deep_links = {
    'tag': '@',
    'link': 'https://t.me/',
    'mention': 'tg://openmessage?user_id=',
    'mention_click': 'tg://user?id='
}

re_pref = r'([!./]|)'
re_pref_ = r'[!./]'
re_pref_minus = r'([!./]|-|)'
refp = r'[!./]'
re_link_sup = r'(http(|s)://t\.me/|tg://openmessage\?user_id=|@)(\d{6,14}|[\w\d]{4,32})'

add_scam = re.compile(r'\+(скам|скм)( ' + re_link_sup + r'|)' + r'((\s+|)\n.+|)', re.IGNORECASE)
add_scam_ai = re.compile(
    r'\+(?:скам|скм)[ \t]+аи(?:[ \t]+(?P<target>@?-?\d{1,14}|@?[a-zA-Z][a-zA-Z0-9_]{3,31}|https?://t\.me/[a-zA-Z0-9_]{4,32})(?=[ \t\r\n]|$))?'
    r'(?:[ \t\r\n]+(?P<operator_context>[\s\S]*))?[ \t]*',
    re.IGNORECASE,
)
addrm_exclusion_user = re.compile(r'(\+|-)(скам|скм) искл( ' + re_link_sup + r'|)', re.IGNORECASE)
add_scam_partnership = re.compile(r'\+(скам|скм) (сотрудник|сотруд)( ' + re_link_sup + r'|)' + r'(\s+|)\n.+', re.IGNORECASE)
add_syndi_partner = re.compile(r'\+синди партнер( ' + re_link_sup + r'|)', re.IGNORECASE)
add_suspicious_user = re.compile(r'\+(скам|скм) (подозр|подозрительный|подозрительная)( ' + re_link_sup + r'|)' + r'((\s+|)\n.+|)', re.IGNORECASE)
remove_suspicious_user = re.compile(r'-(скам|скм) (подозр|подозрительный|подозрительная)( ' + re_link_sup + r'|)', re.IGNORECASE)
remove_scam_partnership = re.compile(r'-(скам|скм) (сотрудник|сотруд)( ' + re_link_sup + r'|)', re.IGNORECASE)
remove_syndi_partner = re.compile(r'-синди партнер( ' + re_link_sup + r'|)', re.IGNORECASE)
set_staff_avatar = re.compile(r'\+стафф аватар( ' + re_link_sup + r'|)', re.IGNORECASE)
set_staff_text = re.compile(r'\+стафф текст( ' + re_link_sup + r'|)(\s+|)\n[\s\S]+', re.IGNORECASE)
remove_staff_avatar = re.compile(r'-стафф аватар( ' + re_link_sup + r'|)', re.IGNORECASE)
remove_staff_text = re.compile(r'-стафф текст( ' + re_link_sup + r'|)', re.IGNORECASE)
add_scam_list = re.compile(r'\+(скам список|скм список)(\s+|)\n.+', re.IGNORECASE)
remove_scam_list = re.compile(r'-(скам список|скм список)\s*', re.IGNORECASE)
remove_scam = re.compile(r'-(скам|скм)( ' + re_link_sup + r'|)', re.IGNORECASE)
scamlist = re.compile(re_pref + r'скамлист', re.IGNORECASE)
check_scam = re.compile(re_pref + r'(скам|чек|/check|/check@syndicat_scam_db_bot|/check@scambasenft_bot)( ' + re_link_sup + '|)', re.IGNORECASE)
scam_admin_logs = re.compile(re_pref + r'скам логи( .+|)', re.IGNORECASE)
add_admin = re.compile(r'(\+|-)админ( ' + re_link_sup + r'|)', re.IGNORECASE)
admin_list = re.compile(re_pref + r'админлист', re.IGNORECASE)
chat_scammers_pars = re.compile(
    r'[!./+]?скампарс[ \t]+чат[ \t]+'
    r'(?:(?P<limit>[1-9]\d{0,6})[ \t]+)?'
    r'(?P<chat_link>https://t\.me/(?:\+[A-Za-z0-9_-]+|joinchat/[A-Za-z0-9_-]+|[A-Za-z][A-Za-z0-9_]{3,31}))'
    r'[ \t]*', re.IGNORECASE,
)

auto_scam = re.compile(re_pref + r'(глобан|бан|/ban)( ' + re_link_sup + r'|)(\s+|)\n[\s\S\d\w]+', re.IGNORECASE)

help_cmd = re.compile(
    re_pref + r'(помощь|хелп|скам\s+(помощь|команды|хелп)|/(scam_help|help)(@(syndicat_scam_db_bot|scambasenft_bot))?)\s*',
    re.IGNORECASE,
)
scam_reports_list_cmd = re.compile(re_pref + r'скам\s+заявки\s*', re.IGNORECASE)
