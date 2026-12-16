from asyncmy.pool import Pool
from asyncmy.cursors import DictCursor
from asyncmy.cursors import DictCursor as Cursor
from dataclasses import dataclass
from typing import Literal
from datetime import date, datetime, timedelta

from core.settings import moscow_tz

import asyncio


def _moscow_today() -> date:
    return datetime.now(moscow_tz).date()

@dataclass
class RequestsRepoUser:
    cur: Cursor

    @staticmethod
    def _normalize_params(params=None):
        if params is None:
            return None
        if isinstance(params, (tuple, list, dict)):
            return params
        return (params,)

    async def _execute(self, sql: str, params=None):
        return await self.cur.execute(sql, self._normalize_params(params))
    
    ### SQL Simple Queries ###
    
    async def select_all(self, sql: str, params: str = None, use_index_zero: bool = True):
        await self._execute(sql, params)
        result = await self.cur.fetchall()
        if result:
            if use_index_zero:
                return result[0]
            else:
                return result
        else:
            return None
    
    async def select_one(self, sql: str, params: str = None):
        await self._execute(sql, params)
        result = await self.cur.fetchone()
        if result:
            return result[list(result)[0]]
        else:
            return None
        

    async def add_data_user(self, user_id: int, full_name: str, username: str = None):
        query = (
            'INSERT INTO Users (id, full_name, username) VALUES (%s, %s, %s) '
            'ON DUPLICATE KEY UPDATE'
            ' full_name=%s,'
            ' username=%s;'
        )
        params = (user_id, full_name, username, full_name, username)
        return await self._execute(query, params)
    
    async def add_data_msg_stats(self, user_id: int):
        query = (
            'INSERT INTO AdminStats (user_id, msg_count) VALUES (%s, 1)'
            'ON DUPLICATE KEY UPDATE'
            ' msg_count=msg_count+1;'
        )
        await self._execute(query, user_id)
        stat_date = _moscow_today()
        await self._execute(
            'INSERT INTO AdminStatsHistory (stat_date, user_id, msg_count) VALUES (%s, %s, 1) '
            'ON DUPLICATE KEY UPDATE msg_count=msg_count+1;',
            (stat_date, user_id)
        )

    async def add_data_scammer_stats(self, user_id: int, score: int = 1):
        query = (
            'INSERT INTO AdminStats (user_id, add_scammers_count) VALUES (%s, %s)'
            'ON DUPLICATE KEY UPDATE'
            ' add_scammers_count=add_scammers_count+%s;'
        )
        await self._execute(query, (user_id, score, score))
        stat_date = _moscow_today()
        await self._execute(
            'INSERT INTO AdminStatsHistory (stat_date, user_id, add_scammers_count) VALUES (%s, %s, %s) '
            'ON DUPLICATE KEY UPDATE add_scammers_count=add_scammers_count+%s;',
            (stat_date, user_id, score, score)
        )

    async def add_moderation_stats(self, user_id: int, action: str):
        column = {'ban': 'ban_count', 'mute': 'mute_count'}[action]
        await self._execute(
            f'INSERT INTO AdminStatsHistory (stat_date, user_id, {column}) VALUES (%s, %s, 1) '
            f'ON DUPLICATE KEY UPDATE {column}={column}+1;',
            (_moscow_today(), user_id),
        )

    async def get_user_info(self, user_id: int):
        query = 'SELECT * FROM Users WHERE id = %s;'
        params = user_id
        return await self.select_all(query, params)
    
    async def get_user(self, link: int | str) -> dict | None:
        column = 'id' if str(link).lstrip('-').isdigit() else 'username'
        if column == 'username':
            return await self.select_all('SELECT * FROM Users WHERE LOWER(username)=%s', (str(link).lower(),))
        return await self.select_all('SELECT * FROM Users WHERE id=%s', (link,))
    
    async def get_user_status(self, id: int):
        query = 'SELECT * FROM Scam WHERE id = %s;'
        params = id
        return await self.select_all(query, params)
    
    async def add_scam_report(
        self,
        user_id: int,
        reason: str,
        admin: str,
        proofs: str,
        proofs_reserve: str | None = None
    ):
        proofs_reserve = proofs if proofs_reserve is None else proofs_reserve
        query = (
            'INSERT INTO Scam (id, reason, admin, proofs, profs_reserve) VALUES (%s, %s, %s, %s, %s) '
            'ON DUPLICATE KEY UPDATE reason=%s, admin=%s, proofs=%s;'
        )
        params = (
            user_id, reason, admin, proofs, proofs_reserve,
            reason, admin, proofs
        )
        return await self._execute(query, params)
    
    async def remove_scam_report(self, user_id: int):
        query = 'DELETE FROM Scam WHERE id = %s;'
        params = user_id
        return await self._execute(query, params)
    
    async def get_scamlist(self):
        return await self.select_all('SELECT * FROM Scam LEFT JOIN Users ON Users.id=Scam.id;', use_index_zero=False)

    async def check_scam(self, user_id: int):
        return await self.select_all('SELECT * FROM Scam WHERE id=%s;', user_id)
    
    async def get_scamdb_admins(self):
        return await self.select_all(
            'SELECT * FROM ScamAdmins INNER JOIN Users ON Users.id=ScamAdmins.user_id ORDER BY score DESC;',
            use_index_zero=False
        )
    
    async def get_scamdb_admin(self, user_id: int):
        return await self.select_all('SELECT * FROM ScamAdmins WHERE user_id=%s;', user_id)
    
    async def was_admin_removed(self, user_id: int) -> bool:
        # Membership can outlive a role change, including across bot restarts.
        action = await self.select_one(
            "SELECT action FROM ScamAdminActionLogs WHERE target_id=%s "
            "AND action IN ('add_scamdb_admin', 'remove_scamdb_admin') "
            "ORDER BY id DESC LIMIT 1", user_id
        )
        return action == 'remove_scamdb_admin'

    async def add_scamdb_admin(self, user_id: int):
        await self._execute('INSERT IGNORE INTO ScamAdmins (user_id) VALUES (%s);', user_id)
    
    async def del_scamdb_admin(self, user_id: int):
        await self._execute('DELETE FROM ScamAdmins WHERE user_id=%s;', user_id)
    
    async def update_admin_score(self, user_id: int, score: int, operator: Literal['-', '+'] = '+'):
        await self._execute('UPDATE ScamAdmins SET score=score{}{} WHERE user_id=%s;'.format(operator, score), user_id)

    async def add_scam_admin_action_log(
        self,
        admin_id: int,
        action: str,
        target_id: int | None = None,
        target_name: str | None = None,
        details: str | None = None,
        command_text: str | None = None,
    ):
        query = (
            'INSERT INTO ScamAdminActionLogs '
            '(admin_id, action, target_id, target_name, details, command_text) '
            'VALUES (%s, %s, %s, %s, %s, %s);'
        )
        await self._execute(query, (admin_id, action, target_id, target_name, details, command_text))

    async def get_scam_admin_action_logs(self, admin_id: int):
        query = (
            'SELECT * FROM ScamAdminActionLogs '
            'WHERE admin_id=%s ORDER BY created_at ASC, id ASC;'
        )
        return await self.select_all(query, admin_id, use_index_zero=False)
    
    async def get_admin_stats(self, stat_date: date | None = None):
        """Получить статистику за календарный день по московскому времени."""
        stat_date = stat_date or _moscow_today()
        query = (
            'SELECT history.user_id, users.id, users.full_name, users.username, '
            'history.msg_count, history.add_scammers_count, history.ban_count, history.mute_count '
            'FROM AdminStatsHistory AS history '
            'INNER JOIN Users AS users ON users.id=history.user_id '
            'WHERE history.stat_date=%s '
            'ORDER BY history.msg_count DESC, history.add_scammers_count DESC, history.user_id ASC;'
        )
        return await self.select_all(query, stat_date, use_index_zero=False)

    async def get_admin_stats_period(self, days: int):
        days = max(days, 1)
        end_date = _moscow_today()
        start_date = end_date - timedelta(days=days - 1)
        query = (
            'SELECT history.user_id, users.id, users.full_name, users.username, '
            'SUM(history.msg_count) AS msg_count, '
            'SUM(history.add_scammers_count) AS add_scammers_count, '
            'SUM(history.ban_count) AS ban_count, SUM(history.mute_count) AS mute_count '
            'FROM AdminStatsHistory AS history '
            'INNER JOIN Users AS users ON users.id=history.user_id '
            'WHERE history.stat_date BETWEEN %s AND %s '
            'GROUP BY history.user_id, users.id, users.full_name, users.username '
            'ORDER BY msg_count DESC, add_scammers_count DESC, history.user_id ASC;'
        )
        return await self.select_all(query, (start_date, end_date), use_index_zero=False)

    async def get_scam_partnership(self, user_id: int):
        return await self.select_all('SELECT * FROM scam_partnership_table WHERE user_id=%s;', user_id)

    async def add_scam_partnership(self, user_id: int, reason: str, admin: int, proofs: str):
        query = (
            'INSERT INTO scam_partnership_table (user_id, reason, admin, proofs) VALUES (%s, %s, %s, %s) '
            'ON DUPLICATE KEY UPDATE reason=%s, admin=%s, proofs=%s;'
        )
        params = (user_id, reason, admin, proofs, reason, admin, proofs)
        await self._execute(query, params)

    async def del_scam_partnership(self, user_id: int):
        await self._execute('DELETE FROM scam_partnership_table WHERE user_id=%s;', user_id)

    async def get_suspicious_user(self, user_id: int):
        return await self.select_all('SELECT * FROM suspicious_users_table WHERE user_id=%s;', user_id)

    async def add_suspicious_user(self, user_id: int, reason: str, admin: int, proofs: str):
        query = (
            'INSERT INTO suspicious_users_table (user_id, reason, admin, proofs) VALUES (%s, %s, %s, %s) '
            'ON DUPLICATE KEY UPDATE reason=%s, admin=%s, proofs=%s;'
        )
        params = (user_id, reason, admin, proofs, reason, admin, proofs)
        await self._execute(query, params)

    async def del_suspicious_user(self, user_id: int):
        await self._execute('DELETE FROM suspicious_users_table WHERE user_id=%s;', user_id)

    async def add_scam_report_queue(
        self,
        identifier: str,
        reported_id: int | None,
        reported_username: str | None,
        reporter_id: int,
        reporter_name: str,
        reporter_username: str | None,
        chat_id: int,
        message_id: int,
        message_link: str,
    ):
        query = (
            'INSERT INTO scam_reports_queue '
            '(identifier, reported_id, reported_username, reporter_id, reporter_name, '
            'reporter_username, chat_id, message_id, message_link) '
            'VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) '
            'ON DUPLICATE KEY UPDATE id=id'
        )
        params = (
            identifier, reported_id, reported_username, reporter_id, reporter_name,
            reporter_username, chat_id, message_id, message_link,
        )
        await self._execute(query, params)

    async def count_unchecked_scam_reports(self):
        return await self.select_one(
            "SELECT COUNT(DISTINCT LOWER(identifier)) FROM scam_reports_queue WHERE status='unchecked'"
        )

    async def get_unchecked_scam_reports(self, limit: int, offset: int):
        # Keep each source for review, but link only the latest report per target.
        return await self.select_all(
            "SELECT q.*, grouped.reports FROM scam_reports_queue q JOIN ("
            "SELECT MAX(id) AS latest, COUNT(*) AS reports FROM scam_reports_queue "
            "WHERE status='unchecked' GROUP BY LOWER(identifier) "
            "ORDER BY latest DESC LIMIT %s OFFSET %s"
            ") grouped ON q.id=grouped.latest ORDER BY q.id DESC",
            (limit, offset), use_index_zero=False,
        )

    async def mark_scam_report_checked(self, report_id: int):
        await self._execute(
            "UPDATE scam_reports_queue SET status='checked' WHERE id=%s;",
            report_id
        )

    async def mark_scam_reports_checked_by_identifier(self, identifier: str):
        await self._execute(
            "UPDATE scam_reports_queue SET status='checked' WHERE identifier=%s AND status='unchecked';",
            identifier
        )

    async def mark_scam_reports_checked_for_user(self, user_id: int, username: str | None = None):
        """Помечает все непроверенные заявки для юзера (по ID и username) как проверенные."""
        if username:
            await self._execute(
                "UPDATE scam_reports_queue SET status='checked' "
                "WHERE status='unchecked' AND (identifier=%s OR identifier=%s OR reported_id=%s);",
                (str(user_id), f'@{username}', user_id)
            )
        else:
            await self._execute(
                "UPDATE scam_reports_queue SET status='checked' "
                "WHERE status='unchecked' AND (identifier=%s OR reported_id=%s);",
                (str(user_id), user_id)
            )

    async def get_partnership(self, user_id: int):
        return await self.select_all('SELECT * FROM partnerships_table WHERE user_id=%s;', user_id)

    async def add_partnership(self, user_id: int):
        await self._execute('INSERT IGNORE INTO partnerships_table (user_id) VALUES (%s);', user_id)

    async def del_partnership(self, user_id: int):
        await self._execute('DELETE FROM partnerships_table WHERE user_id=%s;', user_id)

    async def get_check_status(self, user_id: int):
        query = (
            'SELECT '
            ' (SELECT id FROM Scam WHERE id=%s LIMIT 1) AS scam_id,'
            ' (SELECT reason FROM Scam WHERE id=%s LIMIT 1) AS scam_reason,'
            ' (SELECT admin FROM Scam WHERE id=%s LIMIT 1) AS scam_admin,'
            ' (SELECT proofs FROM Scam WHERE id=%s LIMIT 1) AS scam_proofs,'
            ' (SELECT profs_reserve FROM Scam WHERE id=%s LIMIT 1) AS scam_proofs_reserve,'
            ' (SELECT user_id FROM scam_partnership_table WHERE user_id=%s LIMIT 1) AS scam_partnership_user_id,'
            ' (SELECT reason FROM scam_partnership_table WHERE user_id=%s LIMIT 1) AS scam_partnership_reason,'
            ' (SELECT admin FROM scam_partnership_table WHERE user_id=%s LIMIT 1) AS scam_partnership_admin,'
            ' (SELECT proofs FROM scam_partnership_table WHERE user_id=%s LIMIT 1) AS scam_partnership_proofs,'
            ' (SELECT user_id FROM partnerships_table WHERE user_id=%s LIMIT 1) AS partnership_user_id,'
            ' (SELECT user_id FROM exclusion_table WHERE user_id=%s LIMIT 1) AS exclusion_user_id,'
            ' (SELECT user_id FROM suspicious_users_table WHERE user_id=%s LIMIT 1) AS suspicious_user_id,'
            ' (SELECT reason FROM suspicious_users_table WHERE user_id=%s LIMIT 1) AS suspicious_reason,'
            ' (SELECT admin FROM suspicious_users_table WHERE user_id=%s LIMIT 1) AS suspicious_admin,'
            ' (SELECT proofs FROM suspicious_users_table WHERE user_id=%s LIMIT 1) AS suspicious_proofs;'
        )
        params = (
            user_id, user_id, user_id, user_id, user_id,
            user_id, user_id, user_id, user_id, user_id,
            user_id, user_id, user_id, user_id, user_id
        )
        return await self.select_all(query, params)
    
    async def get_exclusion_user(self, user_id: int) -> dict | None:
        return await self.select_one('SELECT * FROM exclusion_table WHERE user_id=%s;', user_id)
    
    async def add_exclusion_user(self, user_id: int):
        await self._execute('INSERT IGNORE INTO exclusion_table (user_id) VALUES (%s);', user_id)
    
    async def del_exclusion_user(self, user_id: int):
        await self._execute('DELETE FROM exclusion_table WHERE user_id=%s;', user_id)

    async def get_admin_staff(self, user_id: int):
        return await self.select_all('SELECT * FROM admin_staffs WHERE user_id=%s;', user_id)

    async def _set_admin_staff_profile(
        self,
        user_id: int,
        photo_file_id: str | None = None,
        custom_text: str | None = None,
    ):
        """Atomically update one staff field without clearing the other one."""
        query = (
            'INSERT INTO admin_staffs (user_id, photo_file_id, custom_text) '
            'VALUES (%s, %s, %s) '
            'ON DUPLICATE KEY UPDATE '
            'photo_file_id=COALESCE(%s, photo_file_id), '
            'custom_text=COALESCE(%s, custom_text);'
        )
        await self._execute(
            query,
            (user_id, photo_file_id, custom_text, photo_file_id, custom_text),
        )

    async def set_admin_staff_photo(self, user_id: int, photo_file_id: str):
        await self._set_admin_staff_profile(user_id, photo_file_id=photo_file_id)

    async def set_admin_staff_text(self, user_id: int, custom_text: str):
        await self._set_admin_staff_profile(user_id, custom_text=custom_text)

    async def clear_admin_staff_photo(self, user_id: int):
        await self._execute('UPDATE admin_staffs SET photo_file_id=NULL WHERE user_id=%s;', user_id)

    async def clear_admin_staff_text(self, user_id: int):
        await self._execute('UPDATE admin_staffs SET custom_text=NULL WHERE user_id=%s;', user_id)
