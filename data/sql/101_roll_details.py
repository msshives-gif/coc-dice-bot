"""Keep changing Sanity losses and psychic costs separate from the original check."""


def upgrade(conn):
    # Keep foreign keys enabled. Nothing drops or replaces the parent table.
    # The runner commits this transaction together with the ledger entry.
    conn.executescript("""
        BEGIN IMMEDIATE;

        CREATE TABLE coc_sanity_losses (
            roll_id INTEGER PRIMARY KEY REFERENCES rolls(roll_id),
            sanity_loss_json TEXT NOT NULL
        );
        CREATE TABLE coc_psychic_costs (
            roll_id INTEGER PRIMARY KEY REFERENCES rolls(roll_id),
            psychic_cost_json TEXT NOT NULL
        );

        INSERT INTO coc_sanity_losses (roll_id, sanity_loss_json)
            SELECT roll_id, sanity_loss_json FROM rolls WHERE sanity_loss_json IS NOT NULL;
        INSERT INTO coc_psychic_costs (roll_id, psychic_cost_json)
            SELECT roll_id, psychic_cost_json FROM rolls WHERE psychic_cost_json IS NOT NULL;

        ALTER TABLE rolls DROP COLUMN sanity_loss_json;
        ALTER TABLE rolls DROP COLUMN psychic_cost_json;

        CREATE VIEW coc_roll_details AS
        SELECT r.roll_id, r.user_id, r.investigator_id, r.investigator_name, r.campaign_id,
               r.channel_id, r.guild_id, r.luck_scope, r.subject_kind, r.subject_key,
               r.subject_label, r.target, r.base_value, r.difficulty, r.bonus_penalty,
               r.dice_json, r.natural, r.natural_level, r.rules_json, r.rules_version,
               r.visibility, r.attempt, r.parent_roll_id, r.luck_spent, r.effective,
               r.effective_level, r.state_version, r.created_at, r.updated_at,
               s.sanity_loss_json, r.opposed_of, p.psychic_cost_json
        FROM rolls r
        LEFT JOIN coc_sanity_losses s ON s.roll_id = r.roll_id
        LEFT JOIN coc_psychic_costs p ON p.roll_id = r.roll_id;
    """)
    for table in ("coc_sanity_losses", "coc_psychic_costs"):
        if conn.execute(f"PRAGMA foreign_key_check({table})").fetchone():
            raise RuntimeError(f"Foreign key check failed for {table}")
