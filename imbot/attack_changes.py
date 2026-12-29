"""The attack's writes on its own records: the attack test with the rounds it fires, the target's answer, a Fumble.

The attack test is an ordinary test of the weapon's skill (imbot/rolls.py::start_test) whose first reading also
saves the attack: the weapon as it was used, the target and the situation the attacker ticked. Its own write takes
the rounds, the charge or the grenade it uses from the attacker's record. When the target is aware, its contest
names the target's player (engine/discord/attacks.py), whose answer writes the answering test and nothing else. The
result is then pending until the player of the record it lands on applies it (imbot/attack_apply.py): a press
writes only on the presser's own records. Only the caller owns the transaction.
"""
from __future__ import annotations

from dataclasses import replace

from engine.table import pings
from engine.storage.channel_links import linked_channel
from engine.table import audience, results
from engine.table.journal import Line
from engine.table.outcomes import refuse as _refuse
from engine.table.records import Offer, Outcome, Subject, Version, in_time, number_choice
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from imbot import cast, attack_apply, attack_records, attacks, card_profiles, combatants, gear, gear_sheet
from imbot.attack_records import Answered, readings
from imbot.content import content
from imbot.gear_content import DICE
from imbot.payments import revise
from imbot.sheet import derived, missing_scores
from imbot.subjects import resolve_subject, target_problem
from imbot.wounds import bonus

# The attack's own options; the test's usual ones stay with imbot/rolls.py.
OPTIONS = ("weapon", "target", "distance", "aim", "cover", "exposed", "charge", "location", "burst", "volley",
           "overcharge", "unaware", "pull")
VOLLEYS = ("advantage", "spread")  # what a declared volley gives (p. 125): Advantage and Damage, or a spread
EVENT = "attack"
FIRED = "attack_fired"     # the rounds, charge or grenade an attack used, on the attacker's record
FUMBLE = "attack_fumble"   # a follow-up Fumble roll on an attack's side
ZONE = 2                   # the first two range bands are within the target's own Zone (pp. 202, 212)


def _named(role):
    return content().combat["attack_traits"][role]


def _rating(traits, role):
    return gear.rating(traits, _named(role)) or 0


def _has(traits, role):
    return gear.has(traits, _named(role))


def _kind(row):
    return gear_sheet.armoury()["weapon_types"].get(row["type"])


def _group(row):
    group = gear.weapon_group(row, gear_sheet.armoury())
    return "melee" if group == "melee" else "ranged"  # an explosive is thrown or launched: ranged (p. 134)


def _unarmed_entry():
    return content().combat["defence"]["unarmed"]


def weapon_rows(tx, character):
    return {row["weapon_id"]: row for row in gear_sheet.weapons(tx, character)} if character else {}


def snapshot(row, profile):
    """The weapon as this attack uses it, saved with the test so a replay reads the same."""
    kind = _kind(row)
    data, defence = gear_sheet.armoury(), content().combat["defence"]
    payload = data["weapons"].get(row["ammunition"])
    return dict(row=row["weapon_id"], entry=row["entry"], name=row["name"], group=_group(row), damage=profile.damage,
                payload=payload["id"] if payload else "", payload_name=payload["name"] if payload else "",
                spent_unstable=bool(payload and _has(payload["traits"], "unstable")),
                split=bool(row["powered"] and row["entry"] in defence["split_protection"]),
                written=profile.written, traits=list(profile.traits), range=profile.range, magazine=profile.magazine,
                skill=row["skill"], specialisation=row["specialisation"], sl=profile.sl,
                explosive=bool(payload or (kind and kind["group"] == "explosive")))


def unarmed_weapon(tx, character):
    """The unarmed profile the file names (pp. 128, 211), as a weapon snapshot for this record."""
    entry = gear_sheet.armoury()["weapons"][_unarmed_entry()]
    stats = gear_sheet.scores(tx, character)
    known = [bonus(stats.get(short)) for short in entry["bonus"] if stats.get(short) is not None]
    damage = entry["damage"]
    if damage is not None and entry["bonus"]:
        damage = damage + max(known) if known else None
    return dict(row=None, entry=_unarmed_entry(), name=entry["name"], group="melee", damage=damage,
                written=gear.damage_text(entry["damage"], entry["bonus"]), traits=list(entry["traits"]), range="",
                magazine=None, skill=entry["skill"], specialisation=entry["specialisation"], sl=0, explosive=False)


def subject_key(tx, character, weapon):
    """The subject a command names for a weapon's test, read again under the lock by prepare: its specialisation
    row on the sheet, else the listed specialisation, else the skill (pp. 92, 211–212)."""
    row = tx.execute("SELECT skill, specialisation FROM im_weapons WHERE weapon_id=? AND character_id=?",
                     (weapon, character)).fetchone()
    if not row or not row[0]:
        return None
    skill, specialisation = row
    if not specialisation:
        return f"skill:{skill}"
    found = tx.execute("SELECT specialisation_id FROM im_specialisations WHERE character_id=? AND skill=? AND name=? "
                       "AND subject=''", (character, skill, specialisation)).fetchone()
    return f"row:{found[0]}" if found else f"spec:{skill}:{specialisation}"


def weapon_subject(call, character, skill, specialisation):
    """The sheet's subject for a weapon: its specialisation (the sheet's own row first), else the skill."""
    keys = [f"spec:{skill}:{specialisation}"] if specialisation else []
    row = call.tx.execute("SELECT specialisation_id FROM im_specialisations WHERE character_id=? AND skill=? "
                          "AND name=? AND subject='' ", (character, skill, specialisation)).fetchone()
    if row:
        keys.insert(0, f"row:{row[0]}")
    for key in (*keys, f"skill:{skill}"):
        found = resolve_subject(call, key, character, None, "check")
        if isinstance(found, Subject):
            return found
    return found


def _card_defences(tx, target, found):
    values = card_profiles.scores(tx, target)
    defence = content().combat["defence"]
    dodge = found["dodge"]
    if dodge is None:
        dodge = card_profiles.value(values, defence["dodge"], defence["dodge_specialisation"])
    melee = found["melee"]
    if melee is None:
        melee = card_profiles.value(values, defence["melee"])
    return melee, dodge


def target_kinds(tx, target, group, aware, distance=""):
    """Answer quotes (kind, label, reason unavailable): Dodge, No defence, its melee weapons (each with or without a
    held shield), unarmed, a braced shield. A shield is braced only against fire from outside the target's Zone
    (p. 142): not at the first two distances, and its label asks when the distance was not given."""
    found = combatants.card(tx, target)
    if found:
        score, dodge = _card_defences(tx, target, found)
        melee = [(row["weapon_id"], render("answer_melee", weapon=escape_markdown(row["name"])))
                 for row in gear_sheet.weapons(tx, target) if _group(row) == "melee" and row["quantity"]]
        if found["melee"] or (score is not None and found["damage"] is not None):
            melee.insert(0, (0, render("answer_melee", weapon=escape_markdown(found["weapon"]) or render("answer_card"))))
        listed = attacks.kinds(group, aware, melee_weapons=melee, dodge=dodge is not None, melee=bool(melee))
    else:
        melee = tuple((row["weapon_id"], render("answer_melee", weapon=escape_markdown(row["name"])))
                      for row in gear_sheet.weapons(tx, target)
                      if _group(row) == "melee" and row["quantity"] and row["entry"] != _unarmed_entry())
        shields = [(row, name) for row, name, _ in attack_apply._shields(tx, target)]
        near = distance in gear_sheet.armoury()["ranges"][:ZONE]
        listed = attacks.kinds(group, aware, melee_weapons=melee, shields=shields, brace=not near)
    out = []
    for kind, label, shield in listed:
        base = attacks.parse(kind)[0]
        text = {attacks.DODGE: render("answer_dodge"), attacks.NONE: render("answer_none"),
                attacks.UNARMED: render("answer_unarmed"), "melee": label,
                "brace": render("answer_brace" if distance else "answer_brace_ask"),
                "dodge_brace": render("answer_dodge_brace" if distance else "answer_dodge_brace_ask")}[base]
        if shield:
            text = render("answer_with_shield", answer=text, shield=escape_markdown(shield))
        # Keep the quote for a button already posted. Its reason hides it and answers an old press.
        why = None
        if kind == attacks.CARD_MELEE and found["damage"] is None:
            name, = tx.execute("SELECT name FROM characters WHERE character_id=?", (target,)).fetchone()
            why = Msg("card_need_damage", name=escape_markdown(name))
        out.append((kind, text, why))
    return tuple(out)


def _missing_score(key, card):
    return _refuse("attack_card_blank" if card else "attack_weapon_blank",
                   which=escape_markdown(content().characteristics.get(key, key)))


def prepare(call, options):
    """Split the attack's options from the test's and check them (pp. 123–125, 202–212, W9–W11). Returns
    (the test's options, what the attack adds to it, the record to save, the subject) or a refusal."""
    picked = {key: options[key] for key in OPTIONS if key in options}
    rest = {key: value for key, value in options.items() if key not in OPTIONS}
    tx, character, data = call.tx, call.character, gear_sheet.armoury()
    if character is None:
        return _refuse("attack_sheet")
    target = picked.get("target")
    if why := target_problem(call, character, target):
        return Outcome("refused", why)
    owner, name = tx.execute("SELECT owner, name FROM characters WHERE character_id=?", (target,)).fetchone()
    if derived(tx, target)["maximum"] is None:
        if owner == call.actor:
            return _refuse("attack_target_blank", which=missing_scores(tx, target, ("strength", "toughness",
                                                                                     "willpower")))
        return _refuse("attack_target_unready")  # a stranger is not told which fields are blank
    if attack_records.defeated(tx, target):
        return _refuse("attack_defeated", name=escape_markdown(name))
    row = weapon_rows(tx, character).get(picked.get("weapon"))
    if row is None:
        return _refuse("attack_weapon")
    if not row["quantity"]:
        return _refuse("attack_none_left", name=escape_markdown(row["name"]))
    defence = content().combat["defence"]
    if row["entry"] in defence["payload_only"]:
        return _refuse("attack_payload_only")
    if row["entry"] in defence["placed"]:
        return _refuse("attack_placed")
    card = combatants.card(tx, character)
    launcher = data["weapons"].get(row["entry"], {})
    payload = data["weapons"].get(row["ammunition"])
    if launcher.get("fires") or payload:
        if not payload or (not card and not row["magazine"]) or not gear.launches(launcher, payload, data):
            return _refuse("attack_payload")
    stats = card_profiles.stats(card_profiles.scores(tx, character)) if card else gear_sheet.scores(tx, character)
    benefits = gear_sheet.benefits(tx, character)
    profile = gear.profile(row, stats, data, benefits)
    if profile.blank:  # its Damage needs a score the sheet lacks: not a weapon that deals none
        return _missing_score(profile.blank, card)
    weapon = snapshot(row, profile)
    if card:
        mag = card_profiles.magazines(tx, character).get(row["weapon_id"])
        if mag and not mag["manual"]:
            weapon["magazine"] = mag["capacity"]
            row["loaded"] = mag["loaded"]
    group, traits = weapon["group"], weapon["traits"]
    if weapon["damage"] is None and not any(_has(traits, role) for role in ("inflicts", "blast")):
        return _refuse("attack_missing_damage")
    flags = {key: bool(picked.get(key)) for key in ("aim", "charge", "burst", "overcharge", "unaware", "pull",
                                                     "exposed")}
    volley = picked.get("volley") or ""
    if volley not in ("", *VOLLEYS):
        return _refuse("attack_volley")
    rapid = _rating(traits, "rapid")
    if (flags["burst"] and not (_has(traits, "burst") or rapid)) or (volley and not rapid):
        return _refuse("attack_no_trait", what=render("opt_volley" if volley else "opt_burst"))
    if flags["burst"] and volley:
        return _refuse("attack_burst_volley")
    if flags["aim"] and (flags["burst"] or volley):
        return _refuse("attack_aim_volley")  # p. 207
    if flags["overcharge"] and not _rating(traits, "overcharge"):
        return _refuse("attack_no_trait", what=render("opt_overcharge"))
    if group == "melee" and (flags["burst"] or volley or flags["overcharge"] or flags["aim"]):
        return _refuse("attack_melee_options")
    if group != "melee" and (flags["charge"] or flags["pull"]):
        return _refuse("attack_ranged_options")
    distance = picked.get("distance") or ""
    cover = picked.get("cover") or ""
    location = picked.get("location") or ""
    for value, listed, code in ((distance, data["ranges"], "attack_bad_distance"),
                                (cover, content().combat["cover"], "attack_bad_cover"),
                                (location, content().hit_locations, "attack_bad_location")):
        if value and value not in listed:
            return _refuse(code)
    if flags["exposed"] and not (location and cover):
        return _refuse("attack_exposed")
    uses = attacks.rounds(weapon["magazine"], burst=flags["burst"], rapid=rapid if volley else 0,
                          overcharge=flags["overcharge"], volley_kind=bool(rapid or _has(traits, "burst")))
    loaded = row["loaded"] if row["loaded"] is not None else weapon["magazine"]
    if weapon["magazine"] is not None and not loaded:
        if card:
            return _refuse("npc_empty", weapon=escape_markdown(row["name"]), id=character,
                           button=render("gear_recharged" if gear_sheet.recharges(row) else "gear_reload"))
        return _refuse("attack_empty", weapon=escape_markdown(row["name"]))  # pp. 132, 209: reload first
    if uses and (loaded or 0) < uses:
        if card:
            return _refuse("npc_short" if uses <= weapon["magazine"] else "npc_too_many",
                           have=loaded, need=uses, id=character,
                           button=render("gear_recharged" if gear_sheet.recharges(row) else "gear_reload"))
        return _refuse("attack_rounds", have=loaded or 0, need=uses)  # p. 125, p. 209
    strength = stats.get(content().wound_scores["strength"])
    # pp. 104–106. Change only the specified source, before cancelling or reversing dice.
    def has(key):
        return any(effect.get(key) for effect in benefits)
    lacking = attacks.disadvantages(
        group, beyond=attacks.beyond(data["ranges"], weapon["range"], distance, flags["aim"]),
        immediate=distance == data["ranges"][0], close=_has(traits, "close") or has("ignore_immediate"),
        target_location=bool(location) and not (group == "melee" and has("melee_location")),
        aimed=flags["aim"], heavy=_rating(traits, "heavy"), strength_bonus=bonus(strength))
    favour = (flags["charge"] and group == "melee") + (volley == "advantage") + flags["unaware"]
    if group == "ranged" and flags["aim"] and location and has("aim_location"):
        favour += 1
    situation = dict(distance=distance, cover=cover, location=location, volley=volley, **flags)
    automatic = weapon["sl"] + flags["burst"]  # kept apart from an SL typed by hand
    weapon.update(uses=uses, volley=rapid if volley == "advantage" else 0,
                  overcharge=_rating(traits, "overcharge") if flags["overcharge"] else 0,
                  thrown=bool(weapon["explosive"] and weapon["magazine"] is None))
    fields = dict(target=_field_of(tx, target), attacker=_field_of(tx, character))
    record = dict(weapon=weapon, target=target, target_name=name, situation=situation, fields=fields,
                  auto_sl=automatic)
    if card:
        record["card"] = weapon["card"] = True
    # An NPC has no cast seat and an unaware target never rolls. Save the
    # target's table now so that a later link cannot adopt this attack.
    if call.campaign is None:
        link = linked_channel(tx, call.channel)
        record["target_campaign"] = None
        if link and any(n == target for n, *_ in cast.sheets(tx, link[0])):
            record["target_campaign"] = link[0]
    if card:
        subject = card_profiles.weapon_subject(tx, character, row)
    else:
        subject = weapon_subject(call, character, row["skill"], row["specialisation"]) if row["skill"] else None
    if not isinstance(subject, Subject):
        return subject if isinstance(subject, Outcome) else _refuse("attack_weapon")
    return rest, dict(advantage=favour, disadvantage=lacking, sl=automatic), record, subject


def _field_of(tx, character):
    """The force field switched on, as the attack saves it: its row, Protection dice and Overload (p. 142)."""
    field = attack_apply._field(tx, character)
    return dict(row=field["armour_id"], protection=field["protection"], overload=field["overload"],
                name=field["name"], entry=field["entry"]) if field else None


def _fire(call, weapon):
    """The attack's own write on the attacker's record: the rounds or charge it uses, or the grenade thrown."""
    tx, character = call.tx, call.character
    card = weapon.get("card")
    row = (card_profiles.magazines(tx, character) if card else weapon_rows(tx, character))[weapon["row"]]
    lines = []
    if weapon["uses"]:
        old = row["loaded"]
        new = (weapon["magazine"] if old is None else old) - weapon["uses"]
        if card:
            tx.execute("UPDATE im_card_magazines SET loaded=? WHERE weapon_id=?", (new, row["weapon_id"]))
        else:
            tx.execute("UPDATE im_weapons SET loaded=? WHERE weapon_id=?", (new, row["weapon_id"]))
        lines.append(Line("loaded", old, new, weapon["uses"], row["weapon_id"]))
    if weapon["thrown"] and not card:
        tx.execute("UPDATE im_weapons SET quantity=? WHERE weapon_id=?", (row["quantity"] - 1, row["weapon_id"]))
        lines.append(Line("thrown", row["quantity"], row["quantity"] - 1, row["name"], row["weapon_id"]))
        lines += attack_apply._settle_load(tx, character)
    if lines:
        call.journal.event("attack_fired", character, lines=tuple(lines))
        revise(tx, character)


def after_reading(call, test, record, contest, until):
    """Take what the attack uses, roll what its result will need, then open the contest naming the target (an
    unaware target makes no answer, p. 212: its result is pending at once). The dice come after the attack's own, in
    this order: two d10 for a fresh location (the target's, then a Critical Hit dealt back), two d10 for their
    Severities, then the target's field's Protection and the attacker's (record["fields"])."""
    if not record.get("card") or record["weapon"]["uses"]:
        _fire(call, record["weapon"])
    for _ in range(4):
        call.dice(1, 10)
    for key in ("target", "attacker"):
        field = record["fields"][key]
        if field:
            count, sides, _ = DICE.fullmatch(field["protection"]).groups()
            call.dice(int(count), int(sides))
    if record["situation"]["unaware"] or record.get("undefended"):
        return None
    if contest not in ("open", "named"):
        return _refuse("attack_contest")
    call.journal.open_contest(test, until, sheet=record["target"])
    return Outcome("done", notify=pings.recipients(call.actor, tx=call.tx, invited=(record["target"],)))


def offers(tx, position, until):
    """The target's answers on an open attack contest, or the attacker's "no answer" once it has expired."""
    attack = attack_records.of_contest(tx, position.contest.id)
    if attack_records.defeated(tx, attack.target):
        return ()
    if position.contest.state == "expired":
        if attack.record.get("card"):
            about, _ = results.settlement(tx, position.contest)
            if not about.people and not about.campaign:
                return ()
        return (Offer((), None, position.reads, results.UNANSWERED, render("answer_unanswered"), "anyone"),)
    if attack.record.get("card") and not results.holder(tx, attack.target)[0]:
        return ()
    situation = attack.record["situation"]
    kinds = target_kinds(tx, attack.target, attack.record["weapon"]["group"], not situation["unaware"],
                         situation["distance"])
    return tuple(Offer((), until, position.reads, results.KIND + kind, label, "anyone", unavailable=why)
                 for kind, label, why in kinds)


def _answer_inputs(call, attack, kind):
    """The answering test's subject, its Advantage (+) and Disadvantage (−) sources, its weapon and the shield it
    uses (pp. 124, 128, 142, 211)."""
    tx, defence, target = call.tx, content().combat["defence"], attack.target
    base, row, shield_row = attacks.parse(kind)
    found = combatants.card(tx, target)
    if found and kind in (attacks.CARD_MELEE, attacks.DODGE):
        melee, dodge = _card_defences(tx, target, found)
        value = melee if kind == attacks.CARD_MELEE else dodge
        label = render("answer_card_label", what=render("answer_melee_word" if kind == attacks.CARD_MELEE
                                                         else "answer_dodge_word"))
        subject = Subject("typed", "typed", label, value, {"kind": "ordinary"})
        unarmed = kind == attacks.CARD_MELEE and not found["weapon"]
        weapon = dict(row=None, name=found["weapon"] or render("answer_card"), damage=found["damage"], traits=[],
                      sl=0, card=True) if kind == attacks.CARD_MELEE else None
        return subject, 0, int(unarmed), weapon, None
    shield = None
    if shield_row is not None:
        shield = next((s for s in attack_apply._shields(tx, target) if s[0] == shield_row), None)
        if shield is None:
            return None, 0, 0, None, None  # no longer held
    if base in (attacks.DODGE, "dodge_brace"):
        return weapon_subject(call, target, defence["dodge"], defence["dodge_specialisation"]), 0, 0, None, shield
    if base == attacks.UNARMED:
        weapon = unarmed_weapon(tx, target)
        subject = weapon_subject(call, target, weapon["skill"], weapon["specialisation"])
        return subject, 0, int(shield is None), weapon, shield  # p. 211: a shield alone lifts the Disadvantage
    stats = card_profiles.stats(card_profiles.scores(tx, target)) if found else gear_sheet.scores(tx, target)
    found_row = weapon_rows(tx, target).get(row)
    if found_row is None or not found_row["quantity"]:
        return None, 0, 0, None, None
    profile = gear.profile(found_row, stats, gear_sheet.armoury(), gear_sheet.benefits(tx, target))
    if profile.blank:
        return _missing_score(profile.blank, found), 0, 0, None, None
    weapon = snapshot(found_row, profile)
    parry = _has(weapon["traits"], "parry") or shield is not None  # p. 142: a shield gives the weapon Defensive
    heavy = _rating(weapon["traits"], "heavy")
    lacking = int(bool(heavy) and (bonus(stats.get(content().wound_scores["strength"])) or 0) < heavy)  # p. 124
    if found:
        weapon["card"] = True
        lacking += int(found_row["entry"] == _unarmed_entry() and shield is None)
        subject = card_profiles.weapon_subject(tx, target, found_row)
    else:
        subject = weapon_subject(call, target, found_row["skill"], found_row["specialisation"])
    return subject, int(parry), lacking, weapon, shield


def answer_with(call, contest, kind, write_test):
    """The target answers (or the attacker records "no answer" once time is up): the answering side alone; its
    result is then pending (imbot/attack_apply.py). ``write_test(call, subject, advantage, disadvantage, sl, extra, incoming)``
    writes a test as imbot/rolls.py does."""
    attack = attack_records.of_contest(call.tx, contest)
    if attack is None:
        return _refuse("attack_not_attack")
    if attack_records.defeated(call.tx, attack.target):
        return _refuse("attack_defeated", name=escape_markdown(attack.record["target_name"]))
    answer = dict(kind=kind)
    if kind == attacks.UNANSWERED:
        test = call.journal.reserve("unanswered", render("answer_unanswered"))
        call.journal.reading(test, dict(answer=answer), (), (), source="chosen", choice=number_choice(0))
    else:
        situation = attack.record["situation"]
        kinds = target_kinds(call.tx, attack.target, attack.record["weapon"]["group"],
                             not situation["unaware"], situation["distance"])
        allowed = {key: (label, why) for key, label, why in kinds}
        if kind not in allowed or call.character != attack.target:
            return _refuse("attack_kind_gone")
        label, why = allowed[kind]
        if why:
            return Outcome("refused", why)
        base = attacks.parse(kind)[0]
        if base in (attacks.NONE, "brace"):
            shield = None
            if base == "brace":
                shield = next((s for s in attack_apply._shields(call.tx, attack.target)
                               if s[0] == attacks.shield_row(kind)), None)
                if shield is None:
                    return _refuse("attack_kind_gone")
                answer["shield"] = dict(zip(("row", "name", "rating"), shield))
            test = call.journal.reserve(kind, label)
            call.journal.reading(test, dict(answer=answer), (), (), source="chosen", choice=number_choice(0))
        else:
            subject, favour, lacking, weapon, shield = _answer_inputs(call, attack, kind)
            if not isinstance(subject, Subject):
                return subject if isinstance(subject, Outcome) else _refuse("attack_kind_gone")
            if weapon and weapon["damage"] is None and not _has(weapon["traits"], "inflicts"):
                return _refuse("attack_missing_damage")
            automatic = weapon["sl"] if weapon else 0
            answer.update(weapon=weapon, shield=dict(zip(("row", "name", "rating"), shield)) if shield else None,
                          auto_sl=automatic)
            test = write_test(call, subject, favour, lacking, automatic, dict(answer=answer),
                              attack.record["weapon"]["group"])
            if isinstance(test, Outcome):
                return test
    call.journal.answer_contest(contest, test)
    if call.authority in audience.gm_roles():
        call.journal.event("card_answer", call.character, lines=(Line("answer", None, attack.first, label),))
        return cast.announced(call, Outcome("done"))
    return Outcome("done")


def _may_fumble(attack, test, reading):
    """p. 213: only an attack skill's test fumbles (a double, negative SL); a dodge is a Reflexes test and cannot.
    The attack's own test always may; the answer only when it opposed with Melee."""
    if isinstance(reading, Answered) or reading is None or not attacks.fumble(reading):
        return False
    return test.id == attack.first or attacks.is_melee_answer(attack.kind or "")


def _card_correction(tx, attack, position, fate, closed, visible, maker):
    """Keep the maker on a withdrawn control, including when the form outlives its deadline."""
    if not visible and not maker:
        return
    why = None
    if closed:
        why = Msg("attack_fate_closed")
    elif attack_records.defeated(tx, attack.target):
        why = Msg("attack_defeated", name=escape_markdown(attack.record["target_name"]))
    if why and not maker:
        return
    # Keep existing adjustment controls in place when a reading choice is available.
    for offer in sorted(fate(), key=lambda item: item.key in ("keep", "reverse")):
        if offer.key not in ("correct", "keep", "reverse") and not offer.key.startswith("effect_"):
            continue
        if maker and not why and not in_time(position.now, offer.until):
            why = Msg("jr_expired")
        if visible or why:
            unavailable = why or offer.unavailable
            yield replace(offer, may=audience.NAMED_OR_GM, sheet=attack.target, unavailable=unavailable,
                          until=None if unavailable else offer.until)


def test_offers(tx, position, viewer, place, visible, fate):
    """The offers on a test of an attack: Fate on its own side until the attack is closed (``fate()`` gives them),
    its Fumble once both sides are known, and on the newest side the result's Apply and Decline for the player of
    the record each part lands on (engine Offer may "named"; they are shown to everyone on the post)."""
    test = position.test
    attack = attack_records.of_test(tx, test.id)
    done = attack_records.closings(tx, attack)
    rolled = attack_records.fumbles(tx, test.id, test.character)
    detail = position.result.detail
    defence = test.id == attack.second and test.character == attack.target
    holders = results.holder(tx, test.character)[0] if defence else ()
    card_defence = defence and combatants.card(tx, test.character) is not None
    maker = viewer.user in holders
    out = []
    closed = any(done.values()) or bool(rolled)
    if card_defence:
        if not isinstance(detail, Answered):
            out.extend(_card_correction(tx, attack, position, fate, closed, visible, maker))
    elif visible and not isinstance(detail, Answered) and not closed and not attack_records.defeated(tx, attack.target):
        used = detail
        outcome = None
        if attack.decided:
            attacking, outcome = attack_apply.verdict(attack, *readings(position))
            if test.id == attack.first:
                used = attacking
        out.extend(fate(used))
        if detail.chosen is not None and outcome is not None:
            strikes = outcome.critical_hit if test.id == attack.first else outcome.retaliation
            if strikes:
                for i, location in enumerate(content().hit_locations):
                    if location != detail.location:
                        out.append(Offer((), None, position.reads, f"location_{i}",
                                         render("attack_pick_location", name=location), "roller"))
    # A deleted card has no maker left to act. Never hand its Fumble back to the GM who rolled.
    if attack.decided and (not defence or holders) and (card_defence or not rolled) and _may_fumble(attack, test, detail):
        offer = Offer((), None, position.reads, "fumble", render("offer_fumble"), "roller")
        if attack.record.get("card") and test.id == attack.first:
            offer = replace(offer, may=audience.NAMED_OR_GM, sheet=test.character)
        elif card_defence:
            offer = replace(offer, may=audience.NAMED_OR_GM, sheet=test.character,
                            unavailable=Msg("attack_fumble_done") if rolled else None)
        out.append(offer)
    elif card_defence and maker and attack.kind == attacks.CARD_MELEE and test.version > 1:
        out.append(Offer((), None, position.reads, "fumble", render("offer_fumble"), audience.NAMED_OR_GM,
                         sheet=test.character, unavailable=Msg("attack_fumble_removed")))
    if not attack.decided or test.id != (attack.second or attack.first):
        return tuple(out)
    first = next(t for t in position.histories if t.id == attack.first)
    parts = attack_apply.pending(tx, attack, first, *readings(position))
    out.extend(part_offers(tx, position, attack, parts, done, viewer, place))
    return tuple(out)


def part_offers(tx, position, attack, parts, done, viewer, place):
    """The same live and withdrawn controls for the post and the handover scan."""
    for which, owner, keys in (
        ("target", attack.target, ("apply", "decline", "apply_w", "manual")),
        ("back", attack.attacker, ("apply_back", "decline_back", "apply_bw", "manual_back")),
    ):
        if owner is not None:
            picks = viewer is not None and combatants.may_see_numbers(tx, owner, viewer, place)
            yield from _part_offers(tx, position.reads, attack, owner, keys, parts.get(which), done[which], picks)


def _part_offers(tx, reads, attack, owner, keys, part, closed, picks):
    """Withdrawn choices still identify their presser on old posts, including a pick whose row is gone."""
    apply_key, decline, wear, manual = keys
    found = tx.execute("SELECT revision FROM characters WHERE character_id=?", (owner,)).fetchone()
    labels = {}
    why = "out_of_date"
    if closed:
        why = Msg("attack_already_applied")
    elif part and part.blocked == "defeated":
        why = Msg("attack_defeated", name=escape_markdown(attack.record["target_name"]))
    elif not found:
        why = Msg("attack_closed_gone")
    elif part:
        reads = (*reads, Version("sheet", owner, found[0]))
        if part.blocked in attack_apply.WHY_CLOSED:
            labels[manual] = render("attack_close_by_hand" if manual == "manual" else "attack_manual_back")
        elif part.applies or part.blocked == "blank":
            labels[decline] = render("attack_" + decline)
            if part.wear and picks:
                risks = {line.row for line in part.lines if line.key == "wear_risk"}
                for p in gear_sheet.armour(tx, owner):
                    row = p["armour_id"]
                    if row in part.wear:
                        key = "attack_apply_destroy" if row in risks else "attack_apply_wear"
                        labels[f"{wear}{row}"] = render(key, id=row, piece=p["name"][:36])
            elif part.applies and not part.wear:
                labels[apply_key] = render("attack_" + apply_key)
    for key, label in labels.items():
        may = audience.NAMED
        if ((key != manual or part.blocked == "gm" or combatants.card(tx, owner))
                and results.named_campaign(tx, owner, attack.first, key=key)):
            may = audience.NAMED_OR_GM
        yield Offer((), None, reads, key, label, may, sheet=owner)
    for key in keys:
        if key not in labels:
            # A settled part still belongs to its player and the GMs who could decide it.
            may = audience.NAMED
            if closed and results.named_campaign(tx, owner, attack.first, key=key):
                may = audience.NAMED_OR_GM
            yield Offer((), None, reads, key, render("attack_closed_gone"), may, sheet=owner, unavailable=why)


def roll_fumble(call, test):
    """Roll the Fumble table for a side that fumbled (p. 355). Reliable ignores an attack's Fumble on 4+ and
    Unstable replaces an attack's Fumble of 5+ with detonation (p. 125). A jam while overcharging (p. 130)
    also detonates, but p. 355 does not identify a jam. Leave that call to the table."""
    attack = attack_records.of_test(call.tx, test.id)
    if attack is None or attack_records.fumbles(call.tx, test.id, test.character):
        return _refuse("attack_fumble_done")
    record = test.history[0].record
    attacking = "attack" in record
    weapon = record.get("attack", {}).get("weapon") or record.get("answer", {}).get("weapon") or {}
    traits = weapon.get("traits", [])
    lines = [Line("fumble_of", None, test.id, weapon.get("name", ""))]
    if attacking and traits and _has(traits, "reliable"):
        face, = call.dice(1, 10)
        lines.append(Line("reliable", None, face))
        if face >= 4:
            call.journal.event("attack_fumble", call.character, lines=tuple(lines))
            return Outcome("done")
    face, = call.dice(1, 10)
    if attacking and _has(traits, "unstable") and face >= 5:
        lines.append(Line("unstable", None, face, weapon.get("damage")))
        if weapon.get("thrown") or weapon.get("spent_unstable"):
            lines.append(Line("spent", None, weapon.get("payload_name") or weapon["name"]))
        else:
            lines.append(Line("destroyed", None, weapon["name"], "unstable"))
            row = weapon_rows(call.tx, call.character).get(weapon.get("row"))
            if row and row["quantity"] and (row["entry"], row["name"]) == (weapon["entry"], weapon["name"]):
                old = row["quantity"]
                if old == 1:
                    call.tx.execute("DELETE FROM im_weapons WHERE weapon_id=?", (row["weapon_id"],))
                else:
                    call.tx.execute("UPDATE im_weapons SET quantity=quantity-1 WHERE weapon_id=?", (row["weapon_id"],))
                lines.append(Line("lost_one", old, old - 1, row["name"], row["weapon_id"]))
                if not attack.record.get("card"):
                    lines += attack_apply._settle_load(call.tx, call.character)
                revise(call.tx, call.character)
            else:
                lines.append(Line("weapon_gone", None, weapon["name"]))
    else:
        lines.append(Line("fumble", None, face))
        if attacking and weapon.get("overcharge"):
            lines.append(Line("jam", None, weapon["name"]))
    call.journal.event("attack_fumble", call.character, lines=tuple(lines))
    return Outcome("done")
