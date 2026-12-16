"""Access checks performed before AI downloads, generation or API requests."""
import logging

logger=logging.getLogger(__name__)


async def require_ai_access(message, bot, repo_users=None, *, scam_admin=False, admin_chat_id=None):
    user=getattr(message,'from_user',None)
    if not user or getattr(user,'is_bot',False) or getattr(message,'sender_chat',None):
        return False
    try:
        if scam_admin:
            admins=await repo_users.get_scamdb_admins() if repo_users else []
            allowed=any(row['user_id']==user.id for row in admins or [])
        else:
            if admin_chat_id is None:
                from core.settings import ADMIN_CHAT
                admin_chat_id=ADMIN_CHAT
            member=await bot.get_chat_member(admin_chat_id,user.id)
            status=getattr(member.status,'value',member.status)
            allowed=(status in {'member','administrator','creator'} or
                     status=='restricted' and getattr(member,'is_member',False) is True)
    except Exception as error:
        logger.warning('AI access check failed: %s',type(error).__name__)
        await message.answer('⚠️ Не удалось проверить права доступа. Попробуйте позже.')
        return False
    if not allowed:
        detail='Команда доступна только скам-админам из админлиста.' if scam_admin else 'AI-команды доступны только участникам админ-чата.'
        await message.answer('⛔ '+detail)
    return allowed
