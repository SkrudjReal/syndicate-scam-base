from asyncmy.pool import Pool
from asyncmy.cursors import DictCursor

from core.settings import settings

async def db_settings_up(pool: Pool):
    users_table = (
        'CREATE TABLE IF NOT EXISTS Users ('
        ' id BIGINT(16) NOT NULL PRIMARY KEY,'
        ' full_name VARCHAR(128) NOT NULL,'
        ' username VARCHAR(32) DEFAULT NULL'
        ');'
    )


    scam_table = (
        'CREATE TABLE IF NOT EXISTS Scam ('
        ' id BIGINT(16) NOT NULL PRIMARY KEY,'
        ' reason TEXT NOT NULL,'
        ' name VARCHAR(32) DEFAULT NULL,'
        ' admin BIGINT(16) NOT NULL,'
        ' proofs VARCHAR(120) DEFAULT "Нету",'
        ' profs_reserve VARCHAR(120) NOT NULL DEFAULT "Нету"'
        ');'
    )
    
    scam_partnership_table = ("""
        CREATE TABLE IF NOT EXISTS scam_partnership_table (
            user_id BIGINT(16) NOT NULL PRIMARY KEY,
            reason TEXT NOT NULL,
            name VARCHAR(32) DEFAULT NULL,
            admin BIGINT(16) NOT NULL,
            proofs VARCHAR(120) DEFAULT "Нету"
            );
    """)

    scam_owners_table = (
        'CREATE TABLE IF NOT EXISTS ScamAdmins ('
        ' user_id BIGINT(16) NOT NULL PRIMARY KEY,'
        ' is_admin TINYINT NOT NULL DEFAULT 0,'
        ' score INT NOT NULL DEFAULT 0'
        ');'
    )
    
    admin_stats = (
        'CREATE TABLE IF NOT EXISTS AdminStats ('
        ' user_id BIGINT(16) NOT NULL PRIMARY KEY,'
        ' msg_count INT NOT NULL DEFAULT 0,'
        ' add_scammers_count INT NOT NULL DEFAULT 0'
        ');'
    )

    admin_stats_history = ("""
        CREATE TABLE IF NOT EXISTS AdminStatsHistory (
            stat_date DATE NOT NULL,
            user_id BIGINT(16) NOT NULL,
            msg_count INT NOT NULL DEFAULT 0,
            add_scammers_count INT NOT NULL DEFAULT 0,
            ban_count INT NOT NULL DEFAULT 0,
            mute_count INT NOT NULL DEFAULT 0,
            PRIMARY KEY (stat_date, user_id),
            INDEX idx_user_id (user_id)
        );
    """)
    
    partnerships_table = ("""
        CREATE TABLE IF NOT EXISTS partnerships_table (
            user_id BIGINT(16) NOT NULL PRIMARY KEY
            );
    """)
    
    exclusion_table = ("""
        CREATE TABLE IF NOT EXISTS exclusion_table (
            user_id BIGINT(16) NOT NULL PRIMARY KEY
        );
    """)

    suspicious_users_table = ("""
        CREATE TABLE IF NOT EXISTS suspicious_users_table (
            user_id BIGINT(16) NOT NULL PRIMARY KEY,
            reason TEXT NOT NULL,
            name VARCHAR(32) DEFAULT NULL,
            admin BIGINT(16) NOT NULL,
            proofs VARCHAR(120) DEFAULT "Нету"
            );
    """)

    scam_reports_queue_table = ("""
        CREATE TABLE IF NOT EXISTS scam_reports_queue (
            id INT AUTO_INCREMENT PRIMARY KEY,
            identifier VARCHAR(64) NOT NULL,
            reported_id BIGINT DEFAULT NULL,
            reported_username VARCHAR(64) DEFAULT NULL,
            reporter_id BIGINT NOT NULL,
            reporter_name VARCHAR(128) NOT NULL,
            reporter_username VARCHAR(64) DEFAULT NULL,
            chat_id BIGINT NOT NULL,
            message_id BIGINT NOT NULL,
            message_link TEXT NOT NULL,
            status VARCHAR(16) NOT NULL DEFAULT 'unchecked',
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_status (status),
            UNIQUE KEY uq_report_message (chat_id, message_id),
            INDEX idx_reporter (reporter_id)
        );
    """)

    admin_staffs_table = ("""
        CREATE TABLE IF NOT EXISTS admin_staffs (
            user_id BIGINT(16) NOT NULL PRIMARY KEY,
            photo_file_id VARCHAR(255) DEFAULT NULL,
            custom_text TEXT DEFAULT NULL
        );
    """)

    scam_admin_action_logs_table = ("""
        CREATE TABLE IF NOT EXISTS ScamAdminActionLogs (
            id BIGINT AUTO_INCREMENT PRIMARY KEY,
            admin_id BIGINT(16) NOT NULL,
            action VARCHAR(64) NOT NULL,
            target_id BIGINT(16) DEFAULT NULL,
            target_name VARCHAR(128) DEFAULT NULL,
            details TEXT DEFAULT NULL,
            command_text TEXT DEFAULT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            INDEX idx_admin_created (admin_id, created_at),
            INDEX idx_target_id (target_id)
        );
    """)

    tasks = [
        users_table,
        scam_table,
        scam_partnership_table,
        scam_owners_table,
        admin_stats,
        admin_stats_history,
        partnerships_table,
        exclusion_table,
        suspicious_users_table,
        scam_reports_queue_table,
        admin_staffs_table,
        scam_admin_action_logs_table
    ]
    
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            for ex in tasks:
                await cur.execute(ex)
            await cur.execute("SHOW INDEX FROM scam_reports_queue WHERE Key_name='uq_report_message'")
            if not await cur.fetchall():
                await cur.execute(
                    'ALTER TABLE scam_reports_queue ADD UNIQUE KEY uq_report_message (chat_id, message_id)'
                )
            # Existing installations need the new counters as well as fresh tables.
            await cur.execute(
                'SELECT COLUMN_NAME FROM information_schema.COLUMNS '
                'WHERE TABLE_SCHEMA=DATABASE() AND TABLE_NAME=%s', ('AdminStatsHistory',)
            )
            columns = {row[0] for row in await cur.fetchall()}
            for column in ('ban_count', 'mute_count'):
                if column not in columns:
                    await cur.execute(
                        f'ALTER TABLE AdminStatsHistory ADD COLUMN {column} INT NOT NULL DEFAULT 0'
                    )
