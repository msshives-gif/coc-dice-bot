BEGIN IMMEDIATE;
-- Older bots read campaign_settings strictly. This preference must survive their edits.
CREATE TABLE coc_creation_log_off (
    campaign_id INTEGER PRIMARY KEY REFERENCES campaign_records ON DELETE CASCADE
);
