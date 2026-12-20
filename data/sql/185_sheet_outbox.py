"""Capture writes even from UPDATEs that bypass the character repository."""


def upgrade(conn):
    conn.execute("BEGIN")
    conn.execute("""
        CREATE TABLE sheet_outbox (
            id INTEGER PRIMARY KEY,
            interaction_id TEXT,
            channel_id TEXT,
            actor_id TEXT NOT NULL,
            investigator_id INTEGER NOT NULL,
            name TEXT NOT NULL,
            field TEXT NOT NULL,
            detail TEXT,
            skill_names TEXT,
            old_value, new_value, maximum INTEGER,
            history_id INTEGER,
            attack TEXT,
            reason TEXT,
            language TEXT,
            delivery TEXT NOT NULL CHECK(delivery IN ('pending','quiet','claimed','public','private','offline','unchanged')),
            late INTEGER NOT NULL DEFAULT 0
        )
    """)
    conn.execute("CREATE INDEX sheet_pending ON sheet_outbox(channel_id, interaction_id) WHERE delivery='pending'")
    conn.execute("CREATE INDEX sheet_request ON sheet_outbox(interaction_id)")
    conn.execute("CREATE INDEX sheet_attack ON sheet_outbox(attack) WHERE attack IS NOT NULL")
    tables = {
        "investigators": """name occupation age pronouns residence birthplace notes
            char_str char_con char_siz char_dex char_app char_int char_pow char_edu
            luck hp_current mp_current san_current low_pulp_hp own_language believer
            backstory my_story gear portrait_url cash assets key_connection armour
            luck_starting san_starting ruleset archetype_key core_characteristic""",
        "investigator_skills": "skill_key value specialization",
        "investigator_ticks": "skill_key",
        "investigator_talents": "talent_key note",
        "investigator_weapons": """weapon_id name skill_key damage attacks weapon_range ammo
            malfunction impales db_share ammo_capacity loaded_one""",
        "campaign_conditions": "condition_id label bot_key state_key removed_at",
        "carried_marks": "mark_id label bot_key state_key",
    }
    for table, columns in tables.items():
        fields = columns.split()

        def snapshot(side):
            return "json_object(" + ",".join(f"'{k}',{side}.{k}" for k in fields) + ")"

        for op in (("UPDATE",) if table == "investigators" else ("INSERT", "UPDATE", "DELETE")):
            iid = ("OLD" if op == "DELETE" else "NEW") + ".investigator_id"
            before = "NULL" if op == "INSERT" else snapshot("OLD")
            after = "NULL" if op == "DELETE" else snapshot("NEW")
            ready = ("OLD.status='ready' AND NEW.status='ready'" if table == "investigators" else
                     f"(SELECT status FROM investigators WHERE investigator_id={iid})='ready'")
            action = "UPDATE OF " + ",".join(fields) if op == "UPDATE" else op
            conn.execute(f"""
                CREATE TRIGGER sheet_{table}_{op} AFTER {action} ON {table}
                WHEN {ready}
                BEGIN
                    SELECT sheet_write('{table}', {iid}, {before}, {after});
                END
            """)
    conn.execute("""
        CREATE TRIGGER sheet_history AFTER INSERT ON campaign_events
        WHEN NEW.investigator_id IS NOT NULL AND NEW.field IS NOT NULL AND NEW.kind <> 'roll'
        BEGIN
            SELECT sheet_event(NEW.investigator_id,
                CASE WHEN NEW.kind IN ('sanity_insanity', 'sanity_withdrawn', 'psy_halved')
                     THEN 'condition' ELSE NEW.field END,
                NEW.event_id, NEW.actor_user_id);
        END
    """)
