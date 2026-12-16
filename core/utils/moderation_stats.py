"""Recognize moderation commands without executing or intercepting them."""
import re

COMMAND = re.compile(r'^(?:[./!][ \t]*)?(?P<action>мут|mute|бан|глобан|ban)(?=\s|$)', re.IGNORECASE)


def moderation_action(message):
    if not message or getattr(message, 'sender_chat', None):
        return None
    if getattr(message, 'forward_origin', None) or getattr(message, 'forward_date', None):
        return None
    match = COMMAND.match(message.text or message.caption or '')
    if not match:
        return None
    return 'mute' if match['action'].lower() in {'мут', 'mute'} else 'ban'
