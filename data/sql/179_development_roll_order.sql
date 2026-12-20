-- Roll and event ids have independent sequences. Capture the boundary at insertion.
CREATE TABLE development_roll_order (
    event_id INTEGER PRIMARY KEY REFERENCES campaign_events(event_id) ON DELETE CASCADE,
    last_roll_id INTEGER NOT NULL
);

CREATE TRIGGER development_roll_boundary AFTER INSERT ON campaign_events
WHEN NEW.kind = 'development_phase'
BEGIN
    INSERT INTO development_roll_order(event_id, last_roll_id)
    VALUES (NEW.event_id, COALESCE((SELECT MAX(roll_id) FROM rolls), 0));
END;
