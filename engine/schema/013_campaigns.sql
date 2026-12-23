-- atomic batch
CREATE TABLE campaign_records (
    campaign_id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL CHECK (length(trim(name)) > 0),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'archived')),
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);

CREATE TABLE campaign_links (
    link_order INTEGER PRIMARY KEY,
    channel_id TEXT NOT NULL UNIQUE,
    campaign_id INTEGER NOT NULL REFERENCES campaign_records ON DELETE CASCADE,
    guild_id TEXT,
    added_by TEXT NOT NULL,
    added_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now'))
);
CREATE INDEX links_by_campaign ON campaign_links(campaign_id);

CREATE TABLE campaign_people (
    campaign_id INTEGER NOT NULL REFERENCES campaign_records ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    role TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('invited', 'requested', 'active', 'removed')),
    invited_by TEXT,
    pending_character_id INTEGER REFERENCES characters ON DELETE SET NULL,
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (campaign_id, user_id)
);
CREATE INDEX campaigns_by_user ON campaign_people(user_id, status);

CREATE TABLE campaign_cast (
    campaign_id INTEGER NOT NULL REFERENCES campaign_records ON DELETE CASCADE,
    character_id INTEGER NOT NULL REFERENCES characters ON DELETE CASCADE,
    user_id TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'left')),
    joined_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    updated_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (campaign_id, character_id)
);
CREATE UNIQUE INDEX active_cast_by_user ON campaign_cast(campaign_id, user_id) WHERE status='active';

-- Missing parents are enforced by the foreign key. An old orphan can
-- therefore follow its renamed table during a migration.
CREATE TRIGGER cast_owner_insert BEFORE INSERT ON campaign_cast
WHEN EXISTS (SELECT 1 FROM characters WHERE character_id=NEW.character_id AND owner<>NEW.user_id)
BEGIN
    SELECT RAISE(ABORT, 'campaign character must belong to the user');
END;

CREATE TRIGGER cast_owner_update BEFORE UPDATE OF character_id, user_id ON campaign_cast
WHEN EXISTS (SELECT 1 FROM characters WHERE character_id=NEW.character_id AND owner<>NEW.user_id)
BEGIN
    SELECT RAISE(ABORT, 'campaign character must belong to the user');
END;

CREATE TABLE campaign_settings (
    campaign_id INTEGER NOT NULL REFERENCES campaign_records ON DELETE CASCADE,
    version INTEGER NOT NULL CHECK (version >= 1),
    settings TEXT NOT NULL,
    created_by TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ','now')),
    PRIMARY KEY (campaign_id, version)
);
