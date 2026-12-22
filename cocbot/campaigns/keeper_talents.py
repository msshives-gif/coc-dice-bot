"""Talent edits from the Keeper's sheet tools. The caller holds the campaign write transaction."""
import json

from cocbot import event_kinds as ek
from cocbot.characters.collection import touch
from engine.errors import InvalidState, ValidationError
from cocbot.db import repo_investigators as repo
from engine.text.i18n import Msg
from cocbot.pulp import data, rules
from cocbot.pulp.service import PulpService
from cocbot.ui.talent_text import talent_display


def catalogue():
    return {**data.talents(), **rules.insane_talents()}


def target(conn, what):
    """Keep skill names (notably Lore) and the Psychic Power override unambiguous."""
    from cocbot.db.repo_skill_defs import resolve_skill
    raw = str(what).strip()
    for prefix in ("talent ", "talent:", "天赋 ", "天赋："):
        if raw.casefold().startswith(prefix):
            key = rules.talent_key_for(raw[len(prefix):], catalogue())
            if not key:
                raise ValidationError(Msg("talent_unknown", key=raw[:80]))
            return key
    key = rules.talent_key_for(raw, catalogue())
    if key and key != rules.PSYCHIC_TALENT and resolve_skill(raw, conn=conn) is None:
        return key
    return None


def _values(conn, iid):
    values = {key: [value, source] for key, value, source in conn.execute(
        "SELECT skill_key, value, source FROM investigator_skills WHERE investigator_id=? AND specialization=''",
        (iid,))}
    values["SAN"] = conn.execute("SELECT san_current FROM investigators WHERE investigator_id=?", (iid,)).fetchone()[0]
    return values


def record_effects(conn, event, row, changes):
    # Both award routes share the numerical history. Only a Keeper edit is revertible.
    conn.execute("INSERT INTO keeper_talent_changes(event_id,talent_key,kind,source,note,effects) "
                 "VALUES (?,?,?,?,?,?)", (event, *row, json.dumps(changes)))


def _row(conn, iid, key):
    return next((r for r in repo.load_talents(conn, iid) if r[0] == key), None)


def change(svc, actor, camp, inv, key, value, reason):
    from cocbot.campaigns import hardened
    from cocbot.campaigns.keeper_sheet import KeeperChange
    from cocbot.db.repo_skill_defs import resolve_skill
    from cocbot.pulp.psychic_points import chosen, leaving_power
    conn, iid = svc.conn, inv.id
    pulp = PulpService(conn)
    hero = pulp._after_creation(inv.owner_user_id, iid)
    action, _, choice = " ".join(str(value).split()).partition(" ")
    adding = action.casefold() in ("add", "give", "1", "+1", "添加", "给予")
    item = data.talent(key)
    if not adding and (choice or action.casefold() not in ("remove", "take", "0", "-1", "移除", "删除")):
        raise ValidationError(Msg("fx18z_syntax"))
    row = _row(conn, iid, key)
    before = _values(conn, iid)
    warning = None
    touch(conn, iid)
    if adding:
        if row:
            raise InvalidState(Msg("talent_already_held", key=catalogue()[key].name))
        if item and item.choice:
            if not choice:
                raise ValidationError(Msg("fx18z_need_choice", talent=item.name))
            if item.choice["kind"] == "skill":
                skill = resolve_skill(choice, conn=conn)
                choice = skill.key if skill else choice
            choice = pulp.validate_choice(hero, item, choice)
        elif choice:
            raise ValidationError(Msg("hc_no_choice", talent=catalogue()[key].name))
        kind, source = ("pulp", "award") if item else ("insane", "insanity")
        row = (key, kind, source, choice or None)
        repo.add_talent(conn, iid, *row)
        pulp._apply_start(actor, hero, key)
    else:
        if not row:
            raise InvalidState(Msg("talent_not_held", key=catalogue()[key].name))
        if key == rules.PSYCHIC_TALENT and leaving_power(hero, None):
            warning = Msg("fx17w_funded", skill=chosen(hero.talents))
        repo.remove_talent(conn, iid, key)
    fresh = pulp._finish(hero.owner_user_id, hero)
    shown = talent_display(next(t for t in (fresh if adding else hero).talents if t == key))
    after = _values(conn, iid)
    changes = {k: [before.get(k), after.get(k)] for k in before.keys() | after.keys()
               if before.get(k) != after.get(k)}
    old, new = (None, shown) if adding else (shown, None)
    event = svc._log(camp.id, actor, ek.KEEPER_TALENT, iid, "talent", old, new, reason)
    record_effects(conn, event, row, changes)

    def number(key, val):
        if key == "SAN":
            return val
        return val[0] if val else 0

    follows = tuple((k, number(k, a), number(k, b)) for k, (a, b) in sorted(changes.items()))
    marked = bool({"cthulhu_mythos", "SAN"} & changes.keys()) and hardened.check(svc, camp.id, iid, actor, event)
    return KeeperChange(camp.id, camp.name, iid, hero.name, "talent", key, old, new or "", None,
                        reason, follows, hardened=marked, skill_warning=warning)


def check_later_changes(conn, ev, key):
    """A removed and re-awarded talent can look identical to the original. Check all three writers."""
    later = conn.execute(
        "SELECT 1 FROM campaign_events e LEFT JOIN keeper_talent_changes k ON k.event_id=e.event_id "
        "WHERE e.investigator_id=? AND e.event_id>? AND e.reverted_by_event_id IS NULL AND "
        f"(k.talent_key=? OR (e.kind IN ('{ek.PULP_TALENT_ADD}','{ek.PULP_TALENT_REMOVE}') AND "
        "COALESCE(e.new_value,e.old_value)=?) OR (e.kind=? AND e.old_value=?)) LIMIT 1",
        (ev.investigator_id, ev.id, key, catalogue()[key].name, ek.UNDERSTANDING_USED, key)).fetchone()
    if later:
        raise InvalidState(Msg("fx18z_changed"))


def revert(svc, actor, ev, reason):
    """Check the named holding and just the values changed by this edit under the write lock."""
    conn, iid = svc.conn, ev.investigator_id
    if not conn.in_transaction:
        conn.execute("BEGIN IMMEDIATE")
    svc.entry(actor, ev.campaign_id, iid)
    if svc._event(ev.campaign_id, ev.id).reverted_by_event_id:
        raise InvalidState(Msg("already_reverted"))
    key, kind, source, note, effects = conn.execute(
        "SELECT talent_key,kind,source,note,effects FROM keeper_talent_changes WHERE event_id=?", (ev.id,)).fetchone()
    expected = (key, kind, source, note) if ev.new_value else None
    changes = json.loads(effects)
    values = _values(conn, iid)
    check_later_changes(conn, ev, key)
    if _row(conn, iid, key) != expected or any(values.get(k) != b for k, (_, b) in changes.items()):
        raise InvalidState(Msg("fx18z_changed"))
    touch(conn, iid)
    if ev.new_value:
        repo.remove_talent(conn, iid, key)
    else:
        repo.add_talent(conn, iid, key, kind, source, note)
    for k, (old, _) in changes.items():
        if k == "SAN":
            repo.update(conn, iid, {"san_current": old})
        elif old is None:
            repo.remove_skill(conn, iid, k)
        else:
            repo.set_skill(conn, iid, k, *old)
    if {"cthulhu_mythos", "SAN"} & changes.keys():
        from cocbot.campaigns import hardened
        removed = hardened.undo_source(svc, ev.campaign_id, iid, actor, ev.id)
        marked = hardened.check(svc, ev.campaign_id, iid, actor)
        svc.last_hardened_withdrawn = removed and not marked
    return svc._log(ev.campaign_id, actor, ek.REVERT, iid, "talent", ev.new_value, ev.old_value, reason, reverts=ev.id)
