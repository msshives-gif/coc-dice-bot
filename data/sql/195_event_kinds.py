"""Rename only History kinds. The runner commits the guard and ledger together."""

# Frozen here, independent of later changes to the application.
KINDS = (
    ("b3_sheet_skill", "sheet_skill"),
    ("b3_sheet_char", "sheet_characteristic"),
    ("b3_develop", "development_skill"),
    ("sw_k_keeper_skill", "keeper_skill"),
    ("sw_k_keeper_char", "keeper_characteristic"),
    ("b14m_carried", "marks_carried"),
    ("fx13k_closed", "membership_closed_by_end"),
    ("fx13k_san", "san_outside_day"),
    ("fx18z_talent", "keeper_talent"),
    ("fx18z_story", "sheet_story"),
    ("fx18z_key", "sheet_key_connection"),
    ("fx18w_understanding", "understanding_used"),
    ("fx18v_pow", "luck_pow_gain"),
    ("fx18q_treated", "psychoanalysis_luck"),
    ("fx17c2_died", "first_aid_died"),
    ("fx17c2_spared", "first_aid_spared"),
    ("sw_k_rename", "campaign_renamed"),
    ("sw_k_end", "campaign_ended"),
    ("sw_k_self_help", "self_help_succeeded"),
    ("sw_k_self_help_fail", "self_help_failed"),
    ("sw_k_self_help_skip", "self_help_skipped"),
    ("sw_p_low_hp", "low_hp_changed"),
)

# 013 is the only migration that creates these guards. SQLite omits
# IF NOT EXISTS and the trailing semicolon from sqlite_master.sql.
_EDIT = """CREATE TRIGGER trg_campaign_events_no_edit
BEFORE UPDATE ON campaign_events
FOR EACH ROW
WHEN NEW.event_id IS NOT OLD.event_id OR NEW.campaign_id IS NOT OLD.campaign_id
  OR NEW.actor_user_id IS NOT OLD.actor_user_id OR NEW.kind IS NOT OLD.kind OR NEW.field IS NOT OLD.field
  OR NEW.old_value IS NOT OLD.old_value OR NEW.new_value IS NOT OLD.new_value OR NEW.reason IS NOT OLD.reason
  OR NEW.created_at IS NOT OLD.created_at OR NEW.reverts_event_id IS NOT OLD.reverts_event_id
  OR NEW.ref_id IS NOT OLD.ref_id
  OR (OLD.reverted_by_event_id IS NOT NULL AND NEW.reverted_by_event_id IS NOT OLD.reverted_by_event_id)
  OR (NEW.investigator_id IS NOT OLD.investigator_id AND NEW.investigator_id IS NOT NULL)
BEGIN
  SELECT RAISE(ABORT, 'campaign events are append-only (only marking as reverted is allowed)');
END"""
_DELETE = """CREATE TRIGGER trg_campaign_events_no_delete
BEFORE DELETE ON campaign_events
FOR EACH ROW
WHEN (SELECT COUNT(*) FROM campaigns WHERE campaign_id = OLD.campaign_id) > 0
BEGIN
  SELECT RAISE(ABORT, 'campaign events are append-only');
END"""


def _guard(conn, name, expected):
    row = conn.execute("SELECT sql FROM main.sqlite_master WHERE type='trigger' "
                       "AND tbl_name='campaign_events' AND name=?", (name,)).fetchone()
    if not row or row[0] != expected:
        raise RuntimeError(f"195: missing or unrecognised campaign_events guard {name}")
    return row[0]


def upgrade(conn):
    conn.execute("BEGIN IMMEDIATE")
    old, new = zip(*KINDS)
    if len(set(old)) != len(old) or len(set(new)) != len(new) or set(old).intersection(new):
        raise RuntimeError("195: duplicate or chained event kinds")

    table = conn.execute("SELECT sql FROM main.sqlite_master WHERE type='table' AND name='campaign_events'").fetchone()
    columns = {r[1]: r for r in conn.execute("PRAGMA main.table_info(campaign_events)")}
    expected = set("event_id campaign_id investigator_id actor_user_id kind field old_value new_value reason "
                   "ref_id reverts_event_id reverted_by_event_id created_at belief_source mp_before "
                   "magic_after magic_damage".split())
    if (not table or columns.keys() != expected or columns["event_id"][5] != 1
            or tuple(columns["kind"][2:5]) != ("TEXT", 1, None)
            or "kind TEXT NOT NULL," not in " ".join(table[0].split())):
        raise RuntimeError("195: missing or unrecognised campaign_events table or columns")
    guard = _guard(conn, "trg_campaign_events_no_edit", _EDIT)
    _guard(conn, "trg_campaign_events_no_delete", _DELETE)

    marks = ",".join("?" for _ in old)
    pending = f"SELECT 1 FROM main.campaign_events WHERE kind IN ({marks}) LIMIT 1"
    if not conn.execute(pending, old).fetchone():
        return

    conn.execute("DROP TRIGGER main.trg_campaign_events_no_edit")
    conn.executemany("UPDATE main.campaign_events SET kind=? WHERE kind=?", ((b, a) for a, b in KINDS))
    conn.execute(guard)
    _guard(conn, "trg_campaign_events_no_edit", guard)
    if conn.execute(pending, old).fetchone():
        raise RuntimeError("195: some campaign_events still have old kinds")
