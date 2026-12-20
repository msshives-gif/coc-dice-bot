-- A question is answered once, even when ignoring the hit leaves HP and marks unchanged.
-- Campaign answers have their own hp_hit events. Personal answers keep the marks needed for undo.
CREATE TABLE IF NOT EXISTS zero_hit_answers (
    request_id TEXT PRIMARY KEY,
    investigator_id INTEGER NOT NULL REFERENCES investigators(investigator_id) ON DELETE CASCADE,
    campaign_id INTEGER REFERENCES campaigns(campaign_id) ON DELETE CASCADE,
    actor_user_id TEXT NOT NULL,
    answers TEXT NOT NULL,
    previous_marks TEXT,
    death_mark INTEGER,
    undone INTEGER NOT NULL DEFAULT 0
);

