CREATE TEMPORARY TABLE Users ( id BIGINT(16) NOT NULL PRIMARY KEY, full_name VARCHAR(128) NOT NULL, username VARCHAR(32) DEFAULT NULL);
CREATE TEMPORARY TABLE Scam ( id BIGINT(16) NOT NULL PRIMARY KEY, reason TEXT NOT NULL, name VARCHAR(32) DEFAULT NULL, admin BIGINT(16) NOT NULL, proofs VARCHAR(120) DEFAULT "Нету", profs_reserve VARCHAR(120) NOT NULL DEFAULT "Нету");
CREATE TEMPORARY TABLE scam_partnership_table (
            user_id BIGINT(16) NOT NULL PRIMARY KEY,
            reason TEXT NOT NULL,
            name VARCHAR(32) DEFAULT NULL,
            admin BIGINT(16) NOT NULL,
            proofs VARCHAR(120) DEFAULT "Нету"
            );
CREATE TEMPORARY TABLE ScamAdmins ( user_id BIGINT(16) NOT NULL PRIMARY KEY, is_admin TINYINT NOT NULL DEFAULT 0, score INT NOT NULL DEFAULT 0);
CREATE TEMPORARY TABLE AdminStats ( user_id BIGINT(16) NOT NULL PRIMARY KEY, msg_count INT NOT NULL DEFAULT 0, add_scammers_count INT NOT NULL DEFAULT 0);
CREATE TEMPORARY TABLE AdminStatsHistory (
            stat_date DATE NOT NULL,
            user_id BIGINT(16) NOT NULL,
            msg_count INT NOT NULL DEFAULT 0,
            add_scammers_count INT NOT NULL DEFAULT 0,
            ban_count INT NOT NULL DEFAULT 0,
            mute_count INT NOT NULL DEFAULT 0,
            PRIMARY KEY (stat_date, user_id),
            INDEX idx_user_id (user_id)
        );
CREATE TEMPORARY TABLE partnerships_table (
            user_id BIGINT(16) NOT NULL PRIMARY KEY
            );
CREATE TEMPORARY TABLE exclusion_table (
            user_id BIGINT(16) NOT NULL PRIMARY KEY
        );
CREATE TEMPORARY TABLE suspicious_users_table (
            user_id BIGINT(16) NOT NULL PRIMARY KEY,
            reason TEXT NOT NULL,
            name VARCHAR(32) DEFAULT NULL,
            admin BIGINT(16) NOT NULL,
            proofs VARCHAR(120) DEFAULT "Нету"
            );
CREATE TEMPORARY TABLE scam_reports_queue (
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
CREATE TEMPORARY TABLE admin_staffs (
            user_id BIGINT(16) NOT NULL PRIMARY KEY,
            photo_file_id VARCHAR(255) DEFAULT NULL,
            custom_text TEXT DEFAULT NULL
        );
CREATE TEMPORARY TABLE ScamAdminActionLogs (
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
