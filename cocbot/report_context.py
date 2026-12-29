"""A reporter's view, frozen alongside the private snapshot. No raw labels cross this boundary."""
from __future__ import annotations

import json
from collections import Counter
from itertools import groupby, islice

from cocbot import event_kinds as ek
from cocbot import combat_pick, specializations, weapon_list
from cocbot.campaigns import carried, concealed, keeper_talents
from cocbot.campaigns.membership import KEEPER_ROLES, roll_access
from cocbot.campaigns.records import RESOURCES, resource_value
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns.standing import may_roll_damage
from cocbot.characters.check_target import STAT_LABELS
from engine.table import shown_ids
from engine.text.i18n import render, utc_epoch
from cocbot.pulp import amnesia, roll_talents, states
from cocbot.rolls.combined import shown_numbers
from cocbot.rolls.outcome import outcome
from cocbot.rolls.service import RollService
from cocbot.ui.keeper_text import rules_summary
from cocbot.ui.sheet_changes import net_changes
from engine.table import audience

FILE_BYTES = 12 * 1024
READER_LIMIT = 200


def _posted_here(conn, roll, cid):
    """Replay link changes in event order at the reveal, including competing direct links."""
    posted = conn.execute("SELECT event_id FROM campaign_events WHERE kind=? AND ref_id=? AND campaign_id=?",
                          (ek.CONCEALED_POST, roll.id, cid)).fetchone()
    if not posted:
        return False
    for place in (roll.channel_id, roll.thread_parent):
        if place is None:
            continue
        last = conn.execute(
            "SELECT kind,campaign_id FROM campaign_events WHERE event_id<? "
            "AND ((kind=? AND new_value=?) OR (kind=? AND old_value=?)) ORDER BY event_id DESC LIMIT 1",
            (posted[0], ek.CHANNEL_LINK, place, ek.CHANNEL_UNLINK, place)).fetchone()
        if last and last[0] == ek.CHANNEL_LINK:
            return last[1] == cid
    return False


def _visibility(conn, roll, user, cid, keeper=False):
    if not roll.private:
        # A stored public flag is no evidence that anyone saw it: a refused send stores the same roll, and no
        # successful public post of a roll is recorded. A player's file keeps only their own.
        return "public" if keeper or roll.user_id == user else None
    campaign = concealed.concealed_campaign(conn, roll.id)
    if campaign is not None:
        # A post made while this channel was unlinked went elsewhere. Use event order
        # at publication, even if the link changed again within the same millisecond.
        access = roll_access(conn, campaign, roll.id, roll.user_id, user)
        if campaign == cid and access == "public" and _posted_here(conn, roll, cid):
            return "posted"
        if access and (roll.user_id == user or (campaign == cid and keeper)):
            return "concealed"
    elif roll.user_id == user or (cid and roll.campaign_id == cid and may_roll_damage(conn, roll, user)):
        return "hidden"
    return None


def verdict(conn, roll):
    result = outcome(roll)
    if not result.waiting:
        return result.level.name
    # The roll keeps its original partial result even after the host retires the ruling.
    if conn.execute("SELECT 1 FROM question_records WHERE test_id=? AND kind='run.verdict' "
                    "AND status='stale' AND answered_by='host' AND answer='abandoned'", (roll.id,)).fetchone():
        return render("rep_abandoned")
    return "waiting"


def _visible_rolls(conn, channel, user, cid, keeper, catalogue):
    service = RollService(conn)
    # Don't hydrate a backlog of other people's rolls to find ten visible ones.
    rows = conn.execute(
        "SELECT r.roll_id FROM rolls r WHERE channel_id=? AND "
        "((visibility='public' AND ?) OR user_id=? OR (campaign_id=? AND (? OR EXISTS "
        "(SELECT 1 FROM campaign_events WHERE kind=? AND ref_id=r.roll_id AND campaign_id=?)))) "
        "ORDER BY r.roll_id DESC", (channel, keeper, user, cid, keeper, ek.CONCEALED_POST, cid))
    for row in rows:
        roll = service._get(row[0], links=False)
        visibility = _visibility(conn, roll, user, cid, keeper)
        if visibility:
            pick = combat_pick.of_roll(conn, roll.id)
            weapon = None
            if pick and pick.armed:
                if pick.source == combat_pick.LIST and weapon_list.get(pick.list_id):
                    weapon = pick.list_id
                else:
                    weapon = render("rep_unarmed" if pick.source == combat_pick.UNARMED else "rep_sheet_weapon")
            talents = [t.talent_key for t in roll_talents.chain_rows(conn, roll.id) if t.talent_key in catalogue]
            # A Keeper reading another roller's private History sees the chosen number,
            # not every candidate die or the equipment from the roller's private post.
            history_only = roll.user_id != user and visibility in ("concealed", "hidden")
            yield roll, visibility, weapon, talents, None if history_only else verdict(conn, roll)


def _public_changes(conn, channel):
    # Re-read whole groups, even at the limit. A partial group could show an intermediate value.
    seen = set()
    for key in conn.execute("SELECT interaction_id, investigator_id FROM sheet_outbox WHERE channel_id=? "
                            "AND delivery IN ('public','claimed') ORDER BY id DESC", (channel,)):
        if tuple(key) in seen:
            continue
        seen.add(tuple(key))
        rows = conn.execute("SELECT * FROM sheet_outbox WHERE interaction_id=? AND investigator_id=? "
                            "AND channel_id=? AND delivery IN ('public','claimed') ORDER BY id",
                            (*key, channel)).fetchall()
        visible, _ = net_changes(rows)
        yield from reversed(visible)


def collect(conn, channel, campaign, inv, rules, user, open_questions, announcements):
    """Apply visibility before limiting each reader, independently of the private snapshot."""
    cid = campaign.id if campaign else None
    svc = CampaignService(conn)
    roles = dict(conn.execute("SELECT user_id, role FROM campaign_members WHERE campaign_id=? AND status='active'",
                              (cid,)))
    role = roles.get(user, "outsider" if campaign else "personal")
    catalogue = set(keeper_talents.catalogue())
    keeper = bool(cid) and audience.is_gm(conn, cid, user)
    history = []
    if role in KEEPER_ROLES:
        for event in svc.history(user, cid):
            quiet = conn.execute("SELECT 1 FROM sheet_quiet_events WHERE event_id=?", (event.id,)).fetchone()
            talent = conn.execute("SELECT talent_key FROM keeper_talent_changes WHERE event_id=?",
                                  (event.id,)).fetchone() if event.field == "talent" else None
            history.append((event, bool(quiet), talent[0] if talent and talent[0] in catalogue else None))

    waiting = []
    for q in open_questions:
        if q["roll_id"]:
            roll = RollService(conn)._get(q["roll_id"], links=False)
            if not roll or roll.channel_id != channel or not _visibility(conn, roll, user, cid, keeper):
                continue
        waiting.append(q)
        # Bound live checks under the write lock.
        if len(waiting) == READER_LIMIT:
            break
    links = [e.ref_id for e, *_ in history if e.kind in (ek.CONCEALED_ROLL, ek.CONCEALED_POST, ek.ROLL)]
    links.extend(q["roll_id"] for q in waiting if q["roll_id"])
    return dict(role=role, roles=roles, history=history, waiting=waiting, catalogue=catalogue,
                shown=shown_ids.shown_many(conn, links),
                rolls=list(islice(_visible_rolls(conn, channel, user, cid, keeper, catalogue), 10)),
                changes=list(islice(_public_changes(conn, channel), 20)),
                alerts=[row for _, row in announcements],
                skills={r[0] for r in conn.execute("SELECT key FROM skill_defs WHERE parent_key IS NULL "
                                                   "AND spec_label IS NULL")},
                resources={k: resource_value(inv, k) for k in RESOURCES} if inv else {},
                marks=carried.in_force(conn, inv.id)[1] if inv else [],
                rules=rules_summary(rules, "en") if rules else None)


def _condition(state, bot):
    if state in states.KEYS:
        return state
    if bot in (*carried.INSANITIES, carried.HARDENED, amnesia.KEY):
        return bot
    return render("rep_custom_condition")


def _subject(key, skills):
    if key is None:
        return "numeric"
    family = specializations.family_of(key)
    if family:
        return render("rep_typed", family=specializations.family_name(family))
    return key if key in STAT_LABELS or key in skills else "skill"


def _roll_line(roll, visibility, weapon, talents, verdict, skills):
    target = f"{_subject(roll.subject_key, skills)} {roll.target}"
    if other := roll.combined:
        target += f" {other.mode} {_subject(other.key, skills)} {other.target}"
        if verdict is not None:
            target += f" (bp {other.bp:+})"
    if verdict is None:
        return render("rep_private_roll", id=roll.shown, visibility=visibility, target=target,
                      difficulty=roll.difficulty, result=shown_numbers(roll, True), verdict=roll.natural_level.name)
    dice = "/".join(str(int(d)) for d in roll.dice["candidates"])
    line = render("rep_roll_line", id=roll.shown, visibility=visibility, attempt=roll.attempt, target=target,
                  difficulty=roll.difficulty, bp=f"{roll.bonus_penalty:+}", dice=dice, result=shown_numbers(roll),
                  verdict=verdict)
    if roll.luck_spent:
        line += " · " + render("rep_spent", n=roll.luck_spent)
    if weapon:
        line += f" · {weapon}"
    if talents:
        line += " · " + render("rep_talents", items=", ".join(talents))
    return line


def _values(old, new):
    # Even an all-digit name, reason or label can be a Discord ID. Only call on numeric fields.
    def number(v):
        return str(int(v)) if str(v).lstrip("-").isdigit() and len(str(v)) <= 9 else "–"
    return f" {number(old)} → {number(new)}"


def _change(row, skills, catalogue):
    field, key = row["field"], row["detail"]
    if field in ("tick", "skill"):
        field += " " + _subject(key, skills)
    elif field == "condition":
        return _condition(*json.loads(key)) + (" +" if row["new_value"] else " -")
    elif field == "talent":
        return field + (" " + key if key in catalogue else "")
    elif field not in (*RESOURCES, "hp_max", "mp_max", "san_max", "build", "mov", "dodge",
                       "language_own", "age", "weapon_loaded_one") and not field.startswith("char_"):
        return field  # fixed trigger column, never its content
    return field + _values(row["old_value"], row["new_value"])


def _event(event, quiet, talent, skills, person, shown):
    kind, field = event.kind, event.field
    text = f"#{event.id} {kind}"
    if kind in (ek.CONCEALED_ROLL, ek.CONCEALED_POST, ek.ROLL) and event.ref_id:
        text += f" → #{shown[event.ref_id]}"
    elif kind in (ek.INVITE, ek.DENY, ek.ASSISTANT_ADD, ek.JOIN) and event.new_value:
        text += " " + person(event.new_value)
    elif kind in (ek.REMOVE, ek.ASSISTANT_REMOVE) and event.old_value:
        text += " " + person(event.old_value)
    elif talent:
        text += " " + talent
    elif field == "condition":
        text += " " + _condition(*(event.cond_keys or (None, None)))
    elif kind in (ek.SANITY_INSANITY, ek.SANITY_WITHDRAWN):
        text += " " + _condition(None, field)
    elif field in RESOURCES or field in STAT_LABELS or kind in (
            ek.SHEET_SKILL, ek.KEEPER_SKILL, ek.DEVELOPMENT_SKILL):
        text += " " + (field if field in RESOURCES else _subject(field, skills))
        text += _values(event.old_value, event.new_value)
    if quiet:
        text += " quiet"
    if event.reverted_by_event_id:
        text += " reverted"
    return text


def share_text(report, *, role, roles, rolls, history, changes, waiting, alerts, skills, catalogue,
               resources, marks, rules, shown):
    """Pure English diagnostic layout. Only visible rows can allocate an alias or affect a byte count."""
    now = utc_epoch(report["created_at"])
    people = {report["reporter_id"]: render("rep_you")}
    heroes = {report["investigator_id"]: render("rep_yours")}

    def person(uid):
        if uid not in people:
            title = roles.get(uid)
            if title == "keeper":
                people[uid] = render("rep_keeper")
            else:
                people[uid] = render("rep_assistant" if title == "assistant" else "rep_player", n=len(people))
        return people[uid]

    def hero(iid):
        if not iid:
            return ""
        return heroes.setdefault(iid, render("rep_hero", n=len(heroes)))

    keeper = role in KEEPER_ROLES
    header = [render("rep_header", id=report["report_id"], version=report["version"], ruleset=report["ruleset"],
                     language=report["language"], place=render(report["place"]), role=role)]
    if keeper:
        header.insert(0, render("rep_gm_warning"))
    if rules:
        header.append(rules)
    if resources:
        header.append(render("rep_resources", **resources))
    sections = {"rolls": [], "sheet": [], "questions": [], "announcer": []}
    if keeper:
        sections["history"] = []

    def instant(when):
        return when if isinstance(when, int) else utc_epoch(when)

    def order(when):
        return (when is not None, when)

    def add(section, when, uid, iid, detail, linked_change=None):
        then = instant(when)
        age = "—" if now is None or then is None else f"{max(0, int(now - then))}s"
        line = " · ".join(filter(None, (age, person(uid) if uid else "", hero(iid), detail)))
        sections[section].append((order(then), line, linked_change))

    for roll, visibility, weapon, talents, result in rolls:
        detail = _roll_line(roll, visibility, weapon, talents, result, skills)
        if roll.id == report["roll_id"]:
            detail += " · " + render("rep_reported_roll")
        add("rolls", roll.created_at, roll.user_id, roll.investigator_id, detail)

    def sheet_key(row):
        return row["actor_id"], row["investigator_id"], _change(row, skills, catalogue)

    # Number only the visible groups, newest first. Trimming can only remove a suffix.
    change_numbers = {}
    changes = sorted(changes, key=lambda row: order(instant(row["created_at"])), reverse=True)
    for n, ((actor, iid, detail), group) in enumerate(groupby(changes, sheet_key), 1):
        rows = list(group)
        if len(rows) > 1:
            detail += f" ×{len(rows)}"
        if not keeper:
            detail = render("rep_change", n=n) + " · " + detail
            for row in rows:
                if row["history_id"]:
                    change_numbers[row["history_id"]] = n
        add("sheet", rows[0]["created_at"], actor, iid, detail)
    for n, q in enumerate(waiting, 1):
        audience = q["audience"]
        if audience == "rollers":
            who = " / ".join(person(u) for u in q["users"])
        elif audience in ("member", "keeper"):
            who = audience
        else:
            who = person(q["user_id"]) if q["user_id"] else "?"
            if audience == "either":
                who += " / keeper"
        label = f"#{q['question_id']}" if keeper else render("rep_question_number", n=n)
        keys = ("roll", "event", "damage") if keeper else ("roll",)
        refs = "".join(f" {k} #{shown[q['roll_id']] if k == 'roll' else q[k+'_id']}" for k in keys if q[k+"_id"])
        live = {True: "yes", False: "no", None: "unknown"}[q["live"]]
        add("questions", q["created_at"], None, q["investigator_id"],
            render("rep_question", id=label, kind=q["kind"], who=who, refs=refs, live=live),
            change_numbers.get(q["event_id"]))
    for row in alerts:
        add("announcer", row["created_at"], row["actor_id"], row["investigator_id"],
            f"{row['field']} {row['delivery']}" + (" late" if row["late"] else ""))
    for event, quiet, talent in history:
        add("history", event.created_at, event.actor_user_id, event.investigator_id,
            _event(event, quiet, talent, skills, person, shown))

    omitted = Counter()
    if marks:
        header.append(render("rep_conditions", items=", ".join(_condition(m.state_key, m.bot_key) for m in marks[-30:])))
        if len(marks) > 30:
            omitted["conditions"] = len(marks) - 30

    limits = [key for key in ("questions", "announcer") if len(sections[key]) == READER_LIMIT]

    def linked(line, change):
        if change and change <= len(sections["sheet"]):
            return line + " · " + render("rep_change", n=change)
        return line

    def layout():
        parts = ["\n".join(header)]
        for section, entries in sections.items():
            if entries:
                parts.append(f"[{section}]\n" + "\n".join(linked(line, change) for _, line, change in entries))
        counts = ", ".join(f"{key} {n}" for key, n in sorted(omitted.items())) or "0"
        parts.append(render("rep_omitted", counts=counts))
        if limits:
            parts[-1] += "\n" + render("rep_reader_limit", limit=READER_LIMIT, sections=", ".join(limits))
        return "\n\n".join(parts) + "\n"

    for entries in sections.values():
        entries.sort(key=lambda pair: pair[0], reverse=True)
    while len((body := layout()).encode()) > FILE_BYTES:
        # On identical timestamps trim the longest section first.
        oldest = min((key for key in sections if sections[key]),
                     key=lambda key: (sections[key][-1][0], -len(sections[key])))
        sections[oldest].pop()
        omitted[oldest] += 1
    return body
