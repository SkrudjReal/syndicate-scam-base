CREATE TABLE IF NOT EXISTS AdminChatMessages (
    stat_date DATE NOT NULL,
    chat_id BIGINT NOT NULL,
    user_id BIGINT NOT NULL,
    msg_count INT NOT NULL,
    PRIMARY KEY (stat_date,chat_id,user_id)
) ENGINE=InnoDB
