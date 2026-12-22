"""Transaction-local sheet recording. Only explicit, public input can supply a reason."""
from __future__ import annotations

import json
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from uuid import uuid4

from engine.text.preferences import get_language


@dataclass
class Request:
    actor: str
    channel: str | None
    locale: object
    key: str
    path: str | None = None
    quiet: bool = False
    reason: str | None = None
    roll_id: int | None = None


current = ContextVar("sheet_request", default=None)
_copy = ContextVar("copying_sheet", default=False)


@contextmanager
def request(actor, channel, locale, interaction_id=None, path=None):
    req = Request(str(actor), str(channel) if channel is not None else None, locale,
                  str(interaction_id or uuid4()), path)
    token = current.set(req)
    try:
        yield req
    finally:
        current.reset(token)


def typed(reason, quiet=False):
    """Carry a typed adjustment through any subsequent marks in this interaction."""
    req = current.get()
    if req:
        req.quiet |= quiet
        req.reason = reason


def prune(conn):
    """Keep undelivered changes regardless of age."""
    conn.execute("DELETE FROM sheet_outbox WHERE delivery <> 'pending' "
                 "AND created_at < strftime('%s','now','-30 days')")


@contextmanager
def copying():
    token = _copy.set(True)
    try:
        yield
    finally:
        _copy.reset(token)


def _stats(row, mythos):
    from cocbot.db.repo_investigators import _row_to_investigator
    from cocbot.campaigns.records import LUCK_MAX
    inv = _row_to_investigator(row, {"cthulhu_mythos": mythos})
    d = inv.derived()
    return dict(hp=inv.hp, mp=inv.mp, san=inv.san, hp_max=d.hp_max, mp_max=d.mp_max,
                san_max=d.san_max, luck_max=LUCK_MAX, db=d.damage_bonus, build=d.build,
                mov=d.mov, dodge=d.dodge_base, language_own=d.language_own_base)


def _changes(table, old, new, row, mythos):
    """Yield field, detail, old, new, maximum. Never copy History text or roll context."""
    key = new or old
    if table == "investigators":
        a = _stats({**row, **old}, mythos)
        b = _stats(row, mythos)
        for field in old:
            if field.endswith("_current"):
                continue
            if field == "backstory":
                before, after = (json.loads(x[field] or "{}") for x in (old, new))
                for box in dict.fromkeys([*before, *after]):
                    yield "story", box, before.get(box), after.get(box), None
            else:
                yield field, None, old[field], new[field], b.get(field + "_max")
        for field in a:
            yield field, None, a[field], b[field], b.get(field + "_max")
    elif table == "investigator_skills":
        skill = key["skill_key"]
        yield "skill", skill, old.get("value"), new.get("value"), None
        if skill == "cthulhu_mythos":
            a, b = (_stats(row, x.get("value", 0)) for x in (old, new))
            for field in ("san_max", "san"):
                yield field, None, a[field], b[field], b.get(field + "_max")
        if skill == "credit_rating":
            from cocbot.characters.sheet_values import money_for
            a, b = (money_for(x.get("value", 0)) for x in (old, new))
            for field in ("spending", "cash", "assets"):
                if field == "spending" or row[field] is None:
                    yield field, None, getattr(a, field), getattr(b, field), None
    elif table == "investigator_ticks":
        yield "tick", key["skill_key"], int(bool(old)), int(bool(new)), None
    elif table == "investigator_talents":
        def choice(x):
            return (x["note"] or "") if x else None
        yield "talent", key["talent_key"], choice(old), choice(new), None
    elif table == "investigator_weapons":
        if not old or not new:
            yield "weapon", str(key["weapon_id"]), old.get("name"), new.get("name"), None
        else:
            for field in old:
                yield "weapon_" + field, key["name"], old[field], new[field], None
    else:
        def active(x):
            return x["label"] if x and not x.get("removed_at") else None
        yield "condition", json.dumps([key["state_key"], key["bot_key"]]), active(old), active(new), None


def install(conn, path=None):
    """Register the two functions used by migration 185, also on deserialized databases.

    A History insert can precede or follow the value write. Match by subject and
    field on this connection. Keep only identities here, never a delivery queue.
    """
    events, writes = {}, {}

    def names(field, detail):
        if field not in ("skill", "tick"):
            return None
        from cocbot.specializations import names_for
        from cocbot.db.repo_skill_defs import skill_display_names
        return json.dumps({lang: names_for(conn, [detail], lang).get(detail)
                           or skill_display_names(conn, [detail], lang).get(detail, detail)
                           for lang in ("en", "zh")})

    def event(iid, field, eid, actor):
        if field.lower() in {"str", "con", "siz", "dex", "app", "int", "pow", "edu"}:
            field = field.upper()
        req = current.get()
        if req and req.quiet:
            # A quiet edit can have several reversible consequences, including marks.
            conn.execute("INSERT INTO sheet_quiet_events(event_id) VALUES (?)", (eid,))
        prefix = (req.key if req else None, iid)

        def link(name):
            change = writes.pop((*prefix, name), None)
            return change and conn.execute(
                "UPDATE sheet_outbox SET history_id=?, actor_id=? WHERE id=? AND investigator_id=? "
                "AND interaction_id IS ? AND history_id IS NULL",
                (eid, actor, change, iid, prefix[0])).rowcount

        # A conversion that costs Sanity logs the Sanity event for both writes.
        if field == "san" and req:
            link("believer")
        if not link(field):
            events[(*prefix, field)] = (eid, actor)

    def write(table, iid, before, after):
        if _copy.get():
            return
        req = current.get()
        if req and path:
            req.path = path
        row = dict(conn.execute("SELECT * FROM investigators WHERE investigator_id=?", (iid,)).fetchone())
        mythos = 0
        if table == "investigators":
            r = conn.execute("SELECT value FROM investigator_skills WHERE investigator_id=? "
                             "AND skill_key='cthulhu_mythos'", (iid,)).fetchone()
            mythos = r[0] if r else 0
        old, new = (json.loads(x) if x else {} for x in (before, after))
        for field, detail, a, b, maximum in _changes(table, old, new, row, mythos):
            if a == b:
                continue
            history = detail if field in ("skill", "story") else field
            if field.startswith("char_"):
                history = field[5:].upper()
            key = (req.key if req else None, iid, history)
            eid, actor = events.pop(key, (None, None))
            if eid and not conn.execute(
                    "SELECT 1 FROM campaign_events WHERE event_id=? AND investigator_id=?", (eid, iid)).fetchone():
                eid, actor = None, None  # a prior attempt rolled back on this connection
            actor = actor or (req.actor if req else row["owner_user_id"])
            state = "quiet" if req and req.quiet else "pending" if req else "offline"
            cur = conn.execute("""
                INSERT INTO sheet_outbox(interaction_id, channel_id, actor_id, investigator_id, name,
                    field, detail, skill_names, old_value, new_value, maximum, history_id, reason, language, delivery,
                    created_at)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,strftime('%s','now'))
            """, (req and req.key, req and req.channel, actor, iid, row["name"], field, detail,
                  names(field, detail), a, b, maximum,
                  eid, req and req.reason, req and get_language(conn, req.actor, req.locale), state))
            if not eid:
                writes[key] = cur.lastrowid

    conn.create_function("sheet_write", 4, write)
    conn.create_function("sheet_event", 4, event)
