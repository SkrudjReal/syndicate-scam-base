CREATE TABLE IF NOT EXISTS AdminModeration (
    id BIGINT AUTO_INCREMENT PRIMARY KEY,
    chat_id BIGINT NOT NULL,
    actor_id BIGINT NOT NULL,
    target_id BIGINT NOT NULL,
    action ENUM('ban','mute','delete') NOT NULL,
    stat_date DATE NOT NULL,
    event_time BIGINT NOT NULL,
    command_id INT NULL,
    update_qts INT NULL,
    UNIQUE KEY command_once (chat_id, command_id),
    UNIQUE KEY update_once (chat_id, update_qts),
    INDEX matching (chat_id,actor_id,action,target_id,event_time),
    INDEX daily (stat_date,actor_id)
) ENGINE=InnoDB
