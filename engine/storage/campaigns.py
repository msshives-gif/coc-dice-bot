"""Campaign records on the caller's transaction. Games interpret roles and settings."""


def create(tx, name, actor):
    return tx.execute("INSERT INTO campaign_records(name, created_by) VALUES (?,?)",
                      (name, str(actor))).lastrowid


def record(tx, campaign):
    return tx.execute("SELECT campaign_id, name, status, created_by, created_at FROM campaign_records "
                      "WHERE campaign_id=?", (int(campaign),)).fetchone()


def rename(tx, campaign, name):
    tx.execute("UPDATE campaign_records SET name=? WHERE campaign_id=?", (name, int(campaign)))


def archive(tx, campaign):
    tx.execute("UPDATE campaign_records SET status='archived' WHERE campaign_id=?", (int(campaign),))


def linked(tx, channel):
    return tx.execute(
        "SELECT campaign_id, channel_id, guild_id FROM campaign_links JOIN campaign_records USING(campaign_id) "
        "WHERE channel_id=? AND status='active'", (str(channel),)).fetchone()


def linked_since(tx, campaign, channel):
    row = tx.execute("SELECT added_at FROM campaign_links WHERE campaign_id=? AND channel_id=?",
                     (campaign, str(channel))).fetchone()
    return row[0] if row else None


def active_links(tx, here, parent):
    """Return both ranks in one indexed read, including names for a private conflict reply."""
    return tx.execute(
        "SELECT l.channel_id, l.campaign_id, r.name FROM campaign_links l "
        "JOIN campaign_records r USING(campaign_id) WHERE l.channel_id IN (?, ?) AND r.status='active'",
        (here, parent)).fetchall()


def active_on_server(tx, guild):
    return tx.execute(
        "SELECT COUNT(DISTINCT campaign_id) FROM campaign_links JOIN campaign_records USING(campaign_id) "
        "WHERE guild_id=? AND status='active'", (str(guild),)).fetchone()[0]


def active_channels(tx):
    return [r[0] for r in tx.execute(
        "SELECT channel_id FROM campaign_links JOIN campaign_records USING(campaign_id) WHERE status='active'")]


def may_inherit(tx, guild):
    """An unknown parent can only matter where an active link could be on this server."""
    return tx.execute(
        "SELECT 1 FROM campaign_links JOIN campaign_records USING(campaign_id) "
        "WHERE (guild_id=? OR guild_id IS NULL) AND status='active' LIMIT 1", (str(guild),)).fetchone() is not None


def other_links(tx, campaign):
    """Index active links before unlinking. A remote thread's parent may only be known at delivery."""
    return frozenset((cid, channel) for cid, channel in tx.execute(
        "SELECT campaign_id, channel_id FROM campaign_links JOIN campaign_records USING(campaign_id) "
        "WHERE status='active' AND campaign_id!=?", (int(campaign),)))


def channels(tx, campaign):
    return [r[0] for r in tx.execute("SELECT channel_id FROM campaign_links WHERE campaign_id=? "
                                     "ORDER BY utc_epoch(added_at) NULLS LAST, link_order", (int(campaign),))]


def link(tx, campaign, channel, guild, actor):
    tx.execute("DELETE FROM campaign_links WHERE channel_id=? AND campaign_id IN "
               "(SELECT campaign_id FROM campaign_records WHERE status='archived')", (str(channel),))
    tx.execute("INSERT INTO campaign_links(channel_id, campaign_id, guild_id, added_by) VALUES (?,?,?,?)",
               (str(channel), int(campaign), None if guild is None else str(guild), str(actor)))


def unlink(tx, campaign, channel):
    return tx.execute("DELETE FROM campaign_links WHERE channel_id=? AND campaign_id=?",
                      (str(channel), int(campaign))).rowcount


def person(tx, campaign, user):
    return tx.execute("SELECT campaign_id, user_id, role, status, invited_by, pending_character_id "
                      "FROM campaign_people WHERE campaign_id=? AND user_id=?",
                      (int(campaign), str(user))).fetchone()


def active_roles(tx, user):
    """The user's stored roles in every active campaign where they are an active person."""
    return {r[0] for r in tx.execute(
        "SELECT p.role FROM campaign_people p JOIN campaign_records c USING(campaign_id) "
        "WHERE p.user_id=? AND p.status='active' AND c.status='active'", (str(user),))}


def role(tx, campaign, user):
    row = person(tx, campaign, user)
    return row[2] if row and row[3] == "active" else None


def set_person(tx, campaign, user, role, status, invited_by=None, pending=None):
    tx.execute("""
        INSERT INTO campaign_people(campaign_id, user_id, role, status, invited_by, pending_character_id)
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT(campaign_id, user_id) DO UPDATE SET role=excluded.role, status=excluded.status,
          invited_by=COALESCE(excluded.invited_by, campaign_people.invited_by),
          pending_character_id=excluded.pending_character_id,
          updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
    """, (int(campaign), str(user), role, status, None if invited_by is None else str(invited_by), pending))


def activate(tx, campaign, character, user):
    tx.execute("""
        INSERT INTO campaign_cast(campaign_id, character_id, user_id) VALUES (?,?,?)
        ON CONFLICT(campaign_id, character_id) DO UPDATE SET status='active', user_id=excluded.user_id,
          updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
    """, (int(campaign), character, str(user)))


def release(tx, campaign, character):
    tx.execute("UPDATE campaign_cast SET status='left', updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') "
               "WHERE campaign_id=? AND character_id=?", (int(campaign), character))


def save_settings(tx, campaign, version, settings, actor):
    tx.execute("INSERT INTO campaign_settings(campaign_id, version, settings, created_by) VALUES (?,?,?,?)",
               (int(campaign), version, settings, str(actor)))


def latest_settings(tx, campaign):
    return tx.execute("SELECT version, settings FROM campaign_settings WHERE campaign_id=? "
                      "ORDER BY version DESC LIMIT 1", (int(campaign),)).fetchone()


def clear_pending(tx, cid, user):
    tx.execute("DELETE FROM campaign_people WHERE campaign_id=? AND user_id=? "
               "AND status IN ('requested','invited')", (cid, user))


def take_invited_seat(tx, cid, n, old, new, role):
    changed = tx.execute("""
        UPDATE campaign_people SET status='active', pending_character_id=NULL,
          updated_at=strftime('%Y-%m-%dT%H:%M:%fZ','now')
        WHERE campaign_id=? AND user_id=? AND role=? AND status='invited'
    """, (cid, new, role))
    if changed.rowcount != 1:
        raise RuntimeError("Expected one invited player for the seat transfer")
    activate(tx, cid, n, new)
    tx.execute("DELETE FROM campaign_people WHERE campaign_id=? AND user_id=?", (cid, old))


def move_seat(tx, cid, n, old, new):
    tx.execute("UPDATE campaign_people SET user_id=? WHERE campaign_id=? AND user_id=?", (new, cid, old))
    tx.execute("UPDATE campaign_cast SET user_id=? WHERE campaign_id=? AND character_id=? AND status='active'",
               (new, cid, n))
