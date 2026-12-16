CREATE TABLE IF NOT EXISTS EmojiProfiles (
 user_id BIGINT PRIMARY KEY,
 selection JSON,
 product VARCHAR(12) NOT NULL DEFAULT 'emoji',
 nickname VARCHAR(100), portrait MEDIUMBLOB, shape VARCHAR(12) DEFAULT 'circle',
 editing_until DATETIME
)
