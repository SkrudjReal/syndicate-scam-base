import asyncmy
from asyncmy.pool import Pool

from core.settings import settings

async def ensure_database_exists():
    """
    Ensure the target database exists.
    Connect to MySQL without specifying db, create the DB if missing.
    """
    conn = await asyncmy.connect(
        host=settings.db.ip,
        port=3306,
        user=settings.db.user,
        password=settings.db.password,
        autocommit=True,
    )
    async with conn.cursor() as cur:
        await cur.execute(f"CREATE DATABASE IF NOT EXISTS `{settings.db.db}`")
    conn.close()

async def create_mysql_pool() -> Pool:
    """
    Create a connection pool to the MySQL database.
    """
    await ensure_database_exists()
    
    return await asyncmy.create_pool(
        host=settings.db.ip,
        port=3306,
        user=settings.db.user,
        password=settings.db.password,
        db=settings.db.db,
        autocommit=True
    )

async def db_setup(pool: Pool):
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
    scam_partnership_table = (
        'CREATE TABLE IF NOT EXISTS scam_partnership_table ('
        ' user_id BIGINT(16) NOT NULL PRIMARY KEY,'
        ' reason TEXT NOT NULL,'
        ' name VARCHAR(32) DEFAULT NULL,'
        ' admin BIGINT(16) NOT NULL,'
        ' proofs VARCHAR(120) DEFAULT "Нету"'
        ');'
    )
    partnerships_table = (
        'CREATE TABLE IF NOT EXISTS partnerships_table ('
        ' user_id BIGINT(16) NOT NULL PRIMARY KEY'
        ');'
    )
    exclusion_table = (
        'CREATE TABLE IF NOT EXISTS exclusion_table ('
        ' user_id BIGINT(16) NOT NULL PRIMARY KEY'
        ');'
    )
    admin_staffs_table = (
        'CREATE TABLE IF NOT EXISTS admin_staffs ('
        ' user_id BIGINT(16) NOT NULL PRIMARY KEY,'
        ' photo_file_id VARCHAR(255) DEFAULT NULL,'
        ' custom_text TEXT DEFAULT NULL'
        ');'
    )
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
    admin_stats_history = (
        'CREATE TABLE IF NOT EXISTS AdminStatsHistory ('
        ' stat_date DATE NOT NULL,'
        ' user_id BIGINT(16) NOT NULL,'
        ' msg_count INT NOT NULL DEFAULT 0,'
        ' add_scammers_count INT NOT NULL DEFAULT 0,'
        ' PRIMARY KEY (stat_date, user_id),'
        ' INDEX idx_user_id (user_id)'
        ');'
    )
    scam_admin_action_logs_table = (
        'CREATE TABLE IF NOT EXISTS ScamAdminActionLogs ('
        ' id BIGINT AUTO_INCREMENT PRIMARY KEY,'
        ' admin_id BIGINT(16) NOT NULL,'
        ' action VARCHAR(64) NOT NULL,'
        ' target_id BIGINT(16) DEFAULT NULL,'
        ' target_name VARCHAR(128) DEFAULT NULL,'
        ' details TEXT DEFAULT NULL,'
        ' command_text TEXT DEFAULT NULL,'
        ' created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,'
        ' INDEX idx_admin_created (admin_id, created_at),'
        ' INDEX idx_target_id (target_id)'
        ');'
    )

    tasks = [
        users_table,
        scam_table,
        scam_partnership_table,
        partnerships_table,
        exclusion_table,
        admin_staffs_table,
        scam_owners_table,
        admin_stats,
        admin_stats_history,
        scam_admin_action_logs_table
    ]
    
    async with pool.acquire() as conn:
        async with conn.cursor() as cur:
            for ex in tasks:
                await cur.execute(ex)
