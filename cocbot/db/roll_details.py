"""Write a loss or cost on the caller's transaction. Read through coc_roll_details."""


def save_loss(conn, roll_id: int, value: str, prior: str | None) -> bool:
    """Only replace the exact loss whose reversal the caller checked under lock."""
    if prior is None:
        cur = conn.execute(
            "INSERT INTO coc_sanity_losses (roll_id, sanity_loss_json) "
            "SELECT roll_id, ? FROM rolls WHERE roll_id=? "
            "ON CONFLICT(roll_id) DO NOTHING", (value, roll_id))
    else:
        cur = conn.execute(
            "UPDATE coc_sanity_losses SET sanity_loss_json=? WHERE roll_id=? AND sanity_loss_json IS ?",
            (value, roll_id, prior))
    return cur.rowcount == 1


def record_cost(conn, roll_id: int, value: str) -> bool:
    cur = conn.execute(
        "INSERT INTO coc_psychic_costs (roll_id, psychic_cost_json) "
        "SELECT roll_id, ? FROM rolls WHERE roll_id=? "
        "ON CONFLICT(roll_id) DO NOTHING", (value, roll_id))
    return cur.rowcount == 1


def settle_cost(conn, roll_id: int, value: str, was: str) -> bool:
    cur = conn.execute(
        "UPDATE coc_psychic_costs SET psychic_cost_json=? "
        "WHERE roll_id=? AND json_extract(psychic_cost_json, '$.con')=?",
        (value, roll_id, was))
    return cur.rowcount == 1


def close_costs(conn, cid: int, iid: int, pending: str, closed: str) -> list[int]:
    """Return exactly the rolls whose outstanding controls must be retired."""
    rows = conn.execute(
        "UPDATE coc_psychic_costs SET psychic_cost_json=json_set(psychic_cost_json, '$.con', ?, '$.hp_part', 0) "
        "WHERE roll_id IN (SELECT roll_id FROM rolls WHERE investigator_id=? AND campaign_id=?) "
        "AND json_extract(psychic_cost_json, '$.con')=? RETURNING roll_id",
        (closed, iid, cid, pending)).fetchall()
    return [rid for rid, in rows]
