"""A combat check has one pool. Save its terms before rolling and never look them up again."""
import json

from engine.storage.channel_links import linked_channel
from engine.table import housekeeping
from engine.text.i18n import render
from engine.text.post_text import escape_typed, table_notes
from eotebot import cards, checks, gear, sheet, sheet_rows, weapons
from eotebot.campaigns import Roster
from eotebot.content import content


AUTOMATIC = {"superior": "advantage", "inferior": "threat"}


def automatic(attack):
    # Earlier readings adjusted damage alone. Their saved symbol totals stay valid.
    if not attack or "combined" not in attack:
        return ()
    return tuple((symbol, 1) for role, symbol in AUTOMATIC.items() if role in attack["tags"])


def equipment(attack, book, strength, values, notes):
    """pp. 154–157. Keep the original profile and the effective base separately."""
    weapon, tags = attack["weapon"], attack["tags"]
    dice, uses, reminders = [], [], set()
    for key, rank in json.loads(weapon["qualities"]).items():
        quality = book.qualities[key]
        role = quality["role"]
        if role in ("accurate", "inaccurate", "cumbersome"):
            count = max(0, rank - strength) if role == "cumbersome" else rank
            if count:
                dice.append((role, count, quality["label"]))
        if role in AUTOMATIC:
            notes.append(render("fight_auto_symbol", quality=quality["label"], symbol=render("symbol_" + AUTOMATIC[role])))
        notice = quality.get("notice")
        if notice == "uses":
            uses.append(quality["label"])
        elif notice:
            reminders.add(notice)
    if dice:
        values["weapon_dice"] = attack["dice"] = dice
    if "superior" in tags or "inferior" in tags:
        base = weapon["damage"] + attack["bonus"]
        attack["combined"] = max(0, base + tags.get("superior", 0) - tags.get("inferior", 0))
        notes.append(render("fight_base", old=base, new=attack["combined"]))
    notes.extend(render("fight_row_" + key) for key in json.loads(weapon["notices"]))
    installed = {q["role"] for q in book.qualities.values()}
    notes.extend(table_notes(
        ("none" in tags and not {"accurate", "inaccurate", "cumbersome", *AUTOMATIC} <= installed, "fight_missing_roles"),
        ("autofire" in reminders, "fight_autofire"),
        (uses, "fight_uses", dict(quality=", ".join(uses))),
        (attack["target"], "fight_target_gear"),
        ("pierce" in tags or "breach" in tags, "fight_cortosis"),
        ("rounds" in reminders, "fight_rounds"),
        ("blast" in reminders, "fight_blast"),
        ("ion" in reminders, "fight_ion")))


def prepare(call, group, options, values):
    data = content()
    book = data.combat
    if not book:
        checks.deny("fight_missing")
    tx, n, target = call.tx, call.character, group.target
    number = options["weapon"]
    weapon = sheet_rows.rows(tx, n, "weapons").get(number)
    if not weapon or weapon["skill"] != group.subject.key:
        checks.deny("fight_choose")
    skill = book.skills[weapon["skill"]]
    reach = book.bands[weapon["band"]]
    distance = options.get("distance")
    if skill["kind"] == "close":
        if distance is not None:
            checks.deny("fight_close")
        band, level = reach, book.close
    else:
        # p. 210. Engagement of the shooter and of the target are independent.
        short = next(b for b in book.bands.values() if b["order"] == 1)
        base = data.difficulties[short["difficulty"]]["count"]
        adjustments = []
        for row in book.skills.values():
            if row["kind"] == "ranged":
                level = row["engaged"]
                change = f"{data.difficulties[level]['count'] - base} dif" if level else render("fight_forbidden")
                adjustments.append(f"{row['label']} · {change}")
        group.notes.append(render("fight_engagement", adjustments=", ".join(adjustments)))
        actual = weapons.word(book.bands, (distance or "").strip())
        if not actual:
            checks.deny("fight_band")
        band = book.bands[actual]
        if band["order"] > reach["order"]:
            checks.deny("fight_far")
        level = band["difficulty"] if band["order"] else skill["engaged"]
        if not level:
            checks.deny("fight_engaged")
    values["difficulty"] = level
    actor = sheet.sheet(tx, n)
    group.revisions.update(combat=book.digest, actor_revision=actor["revision"])
    group.notes.extend((weapons.describe(weapon), render("fight_distance", band=band["label"])))
    strength = sheet.scores(tx, n)[book.damage]
    bonus = strength if weapon["adds"] else 0
    tags = {book.qualities[k]["role"]: v or 1 for k, v in json.loads(weapon["qualities"]).items()}
    attack = dict(weapon=weapon, bonus=bonus, stat=data.characteristics[book.damage], target=target,
                  tags=tags, ranged=skill["kind"] == "ranged", distance=band["key"], card=actor["variant"] in cards.KINDS)
    if weapon["qualities"] != "{}":
        from eotebot import spending
        attack["activation"] = spending.activation_digest(attack)
    if target:
        if target == n:
            checks.deny("fight_self")
        roster = Roster(tx)
        cid = call.campaign
        if not cid:
            checks.deny("fight_campaign")
        player = roster.player(cid, target)
        if (not player and cards.campaign(tx, target) != cid) or housekeeping.archived(tx, target):
            checks.deny("fight_target")
        row = sheet.sheet(tx, target)
        if not row["finished"]:
            checks.deny("fight_target")
        if row["variant"] == "minion":
            from eotebot import minions
            if not minions.standing(row):
                group.notes.append(render("group_down"))
        if player:
            group.users.append(player)
            group.revisions["target_seat"] = roster.membership_revision(cid, player)
        group.revisions["target_revision"] = row["revision"]
        defence = "melee" if skill["kind"] == "close" else "ranged"
        protection = gear.current(tx, row)
        if data.gear:
            group.revisions["target_gear"] = data.gear["digest"]
        values["defence"] = protection[defence]
        attack.update(place=str(linked_channel(tx, call.channel)[1]), target_name=row["name"],
                      variant=row["variant"], base=sheet.scores(tx, target)[data.soak], extra=protection["soak_extra"],
                      defence=defence, setbacks=protection[defence])
        group.notes.append(render("fight_aim", name=escape_typed(row["name"]), n=target,
                                  defence=sheet.label(defence), count=protection[defence]))
        if not attack["card"]:
            group.target = None  # Player responses bind to the roller's seat.
    equipment(attack, book, strength, values, group.notes)
    return attack


def resolve(record, attack):
    """Core pp. 155–158 and 205–207. Only the first hit is automatic."""
    net, tags = record["net"], attack["tags"]
    hits = net["result"]
    lines = []
    if hits > 0:
        damage = attack.get("combined", attack["weapon"]["damage"])
        bonus = 0 if "combined" in attack else attack["bonus"]
        raw = damage + bonus + hits
        if attack["ranged"] and net.get("despair"):
            lines.append(render("fight_redirect"))
        lines.append(render("fight_raw" if bonus else "fight_flat", damage=damage, stat=attack["stat"],
                            bonus=bonus, successes=hits, total=raw))
        if attack["target"]:
            pierce, breach = tags.get("pierce", 0), tags.get("breach", 0)
            soak = max(0, attack["base"] + attack["extra"] - pierce - 10 * breach)
            loss = max(0, raw - soak)
            track = "strain" if tags.get("stun_damage") and attack["variant"] not in ("rival", "minion") else "wounds"
            attack.update(loss=loss, track=track, soak=soak)
            if attack["variant"] == "eote":
                lines.append(render("fight_soak", base=attack["base"], extra=attack["extra"],
                                    pierce=pierce, breach=breach, soak=soak))
            if attack["variant"] == "minion":
                lines.append(render("group_hit" if loss else "group_soaked"))
            else:
                lines.append(render("fight_loss", track=sheet.label(track), loss=loss))
            if tags.get("stun_damage") and attack["variant"] == "rival":
                lines.append(render("fight_convert"))
            if loss:
                rating = attack["weapon"]["rating"]
                attack["triggers"] = (max(0, net["effects"]) // rating if rating else 0) + net.get("triumph", 0)
                if attack["variant"] != "minion":
                    attack["table"] = content().combat.injuries
        else:
            lines.append(render("fight_untargeted"))
    else:
        lines.append(render("fight_miss"))
    lines.append(render("fight_manual" if content().spending else "fight_no_menu"))
    record["labels"].update(attack=attack, spending="\n".join(lines))
