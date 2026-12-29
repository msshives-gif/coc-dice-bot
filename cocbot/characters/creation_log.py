"""Only explicit saved creation steps contribute to the campaign receipt."""
from cocbot.characters.models import CHAR_COLUMNS, STATUS_DRAFT
from cocbot.db.sheet_outbox import capture_owner
from engine.storage import campaigns, requests
from engine.text.i18n import Msg, encode_msgs, render
from engine.text.preferences import get_language


def log_enabled(conn, campaign_id):
    return conn.execute("SELECT 1 FROM coc_creation_log_off WHERE campaign_id=?", (campaign_id,)).fetchone() is None


def record(tx, inv, *parts, changed=True):
    req = requests.current.get()
    campaign = inv.creation_campaign_id
    if not (campaign and inv.status == STATUS_DRAFT and req) or req.quiet or requests.copying_sheet.get():
        return
    row = campaigns.record(tx, campaign)
    if not row or row[2] != "active":
        return
    if not log_enabled(tx, campaign):
        return
    lang = get_language(tx, req.actor, req.locale)
    link = render("screen_resume_edit", lang, id=inv.id) if req.actor == str(inv.owner_user_id) else ""
    req.route(tx, campaign, read_at=link)
    row = tx.execute("""
        INSERT INTO sheet_outbox(interaction_id, channel_id, actor_id, investigator_id, name,
            field, detail, new_value, language, delivery, created_at)
        VALUES (?, ?, ?, ?, ?, 'creation', ?, ?, ?, 'private', strftime('%s','now'))
    """, (req.key, req.targets[0][0] if req.targets else None, req.actor, inv.id, inv.name,
          parts[0].code, encode_msgs(parts), lang))
    if changed:
        capture_owner(req, row.lastrowid, inv.owner_user_id)


def numbers(tx, inv, changes, method):
    values = ", ".join(f"{k} {v if v is not None else '—'}" for k, col in CHAR_COLUMNS.items()
                       for v in (changes.get(col, inv.characteristics.get(k)),))
    changed = any(col in changes and changes[col] != inv.characteristics.get(k) for k, col in CHAR_COLUMNS.items())
    record(tx, inv, Msg(method), values, changed=changed)


def moves(tx, inv, changes, heading, unchanged=True, *, hp=False):
    """The heading and the values that moved; "No numbers changed" when none did, unless ``unchanged`` is False
    (the heading already says what changed). With ``hp``, current hit points too: an Age undo gives back the ones
    the step took, and its panel lists them."""
    moved = []
    for key, column in (*CHAR_COLUMNS.items(), ("LUCK", "luck"), *((("HP", "hp_current"),) if hp else ())):
        old = inv.characteristics.get(key) if key in CHAR_COLUMNS else getattr(inv, column)   # Luck, HP
        if column in changes and changes[column] != old:
            moved.append(f"{key} {old} → {changes[column]}")
    record(tx, inv, heading, *([", ".join(moved)] if moved else [Msg("creation_log_no_change")] if unchanged else []),
           changed=bool(moved) or not unchanged)


def points(tx, inv):
    if not inv.creation_campaign_id or not requests.current.get():
        return
    occ, interest, arch, package = tx.execute(
        "SELECT total(occupation_points), total(interest_points), total(archetype_points), total(package_points) "
        "FROM investigator_skill_points WHERE investigator_id=?", (inv.id,)).fetchone()
    parts = [Msg("creation_log_points", occ=int(occ), interest=int(interest))]
    if inv.is_pulp:
        parts.append(Msg("creation_log_arch_points", n=int(arch)))
    if inv.experience_package:
        parts.append(Msg("creation_log_package", n=int(package)))
    record(tx, inv, *parts)
