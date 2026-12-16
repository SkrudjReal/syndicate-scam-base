"""Keep monetary amounts explicitly reported by an evidence author in the reason."""
import re
from decimal import Decimal, InvalidOperation

NUMBER = r'\d+(?:[ \u00a0\u202f]\d{3})*(?:[.,]\d+)*'
CURRENCY = r'USDT|USD|EUR|RUB|TON|GRAM|\$|€|₽|руб(?:лей|ля|ль|\.)?|доллар(?:ов|а)?|долл\.?|евро'
MONEY = re.compile(rf'(?<![a-zа-яё\d@])(?:(?P<prefix>[$€₽])\s*(?P<before>{NUMBER})|(?P<after>{NUMBER})\s*(?P<suffix>{CURRENCY})(?![a-zа-я]))', re.I)


def money_mentions(text):
    for match in MONEY.finditer(text or ''):
        currency = (match['prefix'] or match['suffix']).upper()
        if currency == '$' or currency.startswith(('USD', 'ДОЛ')) and currency != 'USDT':
            currency = 'USD'
        elif currency == '₽' or currency.startswith(('РУБ', 'RUB')):
            currency = 'RUB'
        elif currency in {'€', 'ЕВРО'}:
            currency = 'EUR'
        raw = re.sub(r'\s', '', match['before'] or match['after'])
        # A three-digit comma group in a USD amount commonly denotes thousands.
        if ',' in raw and '.' in raw:
            raw = (raw.replace('.', '').replace(',', '.') if raw.rfind(',') > raw.rfind('.')
                   else raw.replace(',', ''))
        elif currency == 'USD' and re.fullmatch(r'\d{1,3}(?:,\d{3})+', raw):
            raw = raw.replace(',', '')
        try:
            amount = Decimal(raw.replace(',', '.'))
        except InvalidOperation:
            continue
        yield match, (amount, currency)


def reported_amounts(payload):
    fields = [('operator_request', payload.get('operator_request', '')),
              ('operator_title', payload.get('operator_title', ''))]
    fields += [(f'submitted_message.{k}', v) for k, v in payload.get('submitted_message', {}).items()]
    for group in ('album_captions', 'visual_sources', 'attachments'):
        for index, item in enumerate(payload.get(group, [])):
            fields += [(f'{group}[{index}].{key}', item.get(key, ''))
                       for key in ('caption', 'title', 'file_name')]
    result, seen = [], set()
    for source, value in fields:
        if not isinstance(value, str):
            continue
        for match, key in money_mentions(value):
            # Keep explicit losses/checks, but don't mechanically add a listed price/balance.
            before = value[max(0, match.start() - 70):match.start()].lower()
            price = max((m.start() for m in re.finditer(r'цен[ауы]|стоимост|прайс|price|worth|баланс|balance', before)), default=-1)
            loss = max((m.start() for m in re.finditer(r'scam|скам|чек|ущерб|потер|перев[её]л|перевод|кинул', before)), default=-1)
            if price > loss or key in seen:
                continue
            seen.add(key)
            result.append({'amount': match.group().strip(), 'source': source})
    return result


def retain_reason_amounts(result, author_amounts):
    if not result.get('reason'):
        return result
    reason = result['reason']
    present = {key for _, key in money_mentions(reason)}
    missing = []
    values = [item['amount'] for item in author_amounts] + result.get('loss_amounts', [])
    for value in values:
        for match, key in money_mentions(value):
            if key not in present:
                missing.append(match.group().strip())
                present.add(key)
    if missing:
        suffix = ' (' + ', '.join(missing) + ')'
        # Preserve amounts before shortening verbose model wording.
        budget = max(0, 150 - len(suffix))
        base = reason if len(reason) <= budget else reason[:budget].rsplit(' ', 1)[0].rstrip(' ,;:')
        result = {**result, 'reason': (base + suffix).strip()}
    return result
