"""Combatant cards (W13): an opponent the GM makes with a few typed numbers instead of a full sheet.

A card is a `characters` row of the variant VARIANT with its im_sheets row, so it takes Wounds, Critical Wounds and
conditions exactly as a sheet does (imbot/wound_changes.py); its Maximum Wounds, Armour, Toughness Bonus and the
Critical Wounds it may take are typed, and its role (p. 317) says whether it is defeated or Dying. Only the caller
owns the transaction.
"""
from __future__ import annotations

from engine.storage import history
from engine.storage.channel_links import linked_channel, thread_parent
from engine.table import audience, campaign_events
from engine.table.contracts import revise
from engine.table.journal import Line
from engine.table.records import Outcome
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_markdown

from imbot.content import content, find_name

VARIANT = "combatant"
FIELDS = ("maximum", "armour", "toughness", "role", "allowance", "melee", "dodge", "weapon", "damage")
NUMBER_LIMIT = 1000
_COLUMNS = ", ".join(FIELDS)


def record_place(tx, character, actor, channel, *, copied=False):
    """Copies have no creation event. An inherited link also needs a permanent record of the parent."""
    link = linked_channel(tx, channel)
    if link and (copied or thread_parent(channel)):
        history.append_change(tx, link[0], character, actor, "card_place", "channel", None, link[1], None)


def _origin(tx, character):
    """Where the card was made, including older originals. A later link never adopts an existing card."""
    row = tx.execute("SELECT channel FROM im_combatants WHERE character_id=?", (character,)).fetchone()
    if not row:
        return None
    channel, = row
    saved = tx.execute("SELECT campaign_id,json_extract(lines,'$[0].new') FROM events "
                       "WHERE character_id=? AND kind='card_place'", (character,)).fetchone()
    if saved:
        cid, parent = saved
    else:
        # Only initialisation writes the mandatory maximum with an empty old value.
        made = tx.execute("SELECT event_id FROM events WHERE character_id=? AND kind='card' "
                          "AND json_extract(lines,'$[0].key')='card_maximum' "
                          "AND json_extract(lines,'$[0].old') IS NULL ORDER BY event_id LIMIT 1",
                          (character,)).fetchone()
        if not made:
            return None
        last = tx.execute("""
            SELECT campaign_id,kind FROM events WHERE event_id<? AND
            ((kind=? AND json_extract(lines,'$[0].new')=?) OR (kind=? AND json_extract(lines,'$[0].old')=?))
            ORDER BY event_id DESC LIMIT 1""", (made[0], campaign_events.CHANNEL_LINK, channel,
                                                campaign_events.CHANNEL_UNLINK, channel)).fetchone()
        if not last or last[1] != campaign_events.CHANNEL_LINK:
            return None
        cid, parent = last[0], None
    return cid, channel, parent


def made_campaign(tx, character):
    """A sheet read keeps its campaign even after unlinking or archiving."""
    if origin := _origin(tx, character):
        return origin[0]


def campaign(tx, character):
    """Managing the card still requires its original place to be linked."""
    origin = _origin(tx, character)
    if not origin:
        return None
    cid, channel, parent = origin
    link = linked_channel(tx, channel, parent)
    return cid if link and link[0] == cid else None


def manager(tx, character, user):
    cid = campaign(tx, character)
    return cid if cid and audience.is_gm(tx, cid, user) else None


def may_see_numbers(tx, character, viewer, place, *, own_correction=False):
    """The audience for details is independent of who rolled or can press a button."""
    if character is None:  # a typed test without a record
        return True
    row = tx.execute("SELECT variant, owner FROM characters WHERE character_id=?", (character,)).fetchone()
    if not row:
        # A copy may lack a creation event. A saved card test still identifies it, even if a
        # manual maximum check also left a skill key that would otherwise suggest a sheet.
        if tx.execute("SELECT 1 FROM events WHERE character_id=? AND kind IN ('card','card_place') "
                      "UNION ALL SELECT 1 FROM tests WHERE character_id=? AND subject LIKE 'card:%'",
                      (character, character)).fetchone():
            return False
        # A deleted sheet may never have rolled. Its editor can still replay their own saved form privately.
        if own_correction and place == "private":
            return True
        return tx.execute("""
            SELECT 1 FROM tests WHERE character_id=? AND
            (subject LIKE 'stat:%' OR subject LIKE 'skill:%' OR subject LIKE 'spec:%' OR subject LIKE 'row:%')
        """, (character,)).fetchone() is not None
    variant, owner = row
    return variant != VARIANT or (place == "private" and (
        audience.may(tx, audience.OWNER, audience.About(owner=owner), viewer.user)
        or manager(tx, character, viewer.user) is not None))


def card(tx, character):
    """The card's typed values, or None when the record is a sheet."""
    row = tx.execute(f"SELECT {_COLUMNS} FROM im_combatants WHERE character_id=?", (character,)).fetchone()
    return dict(zip(FIELDS, row)) if row else None


def defeat_by_count(found):
    """Whether its role is defeated once its Critical Wounds pass a count (p. 317, W26), rather than its untreated
    ones making it Dying as a character's do (a role whose allowance is the Toughness Bonus, pp. 215, 317). The role
    alone decides: a typed number changes the count, never the rule."""
    return content().combat["npc_roles"].get(found["role"]) is not None


def allowance(found):
    """By count: the typed number, else its role's. As a character: its Toughness Bonus."""
    if not defeat_by_count(found):
        return found["toughness"]
    return found["allowance"] if found["allowance"] is not None else content().combat["npc_roles"][found["role"]]


def parse_armour(text):
    """One whole number for every location, or "Location n; Location n" (missing locations 0). Returns the stored
    text, or raises ValueError naming the fault."""
    text = (text or "").strip()
    if text.isdecimal() and text.isascii():
        if int(text) > NUMBER_LIMIT:
            raise ValueError("card_bad_armour")
        return str(int(text))
    parts = {}
    for part in text.split(";"):
        name, _, number = part.strip().rpartition(" ")
        place = find_name(content().hit_locations, name)
        if not place or not (number.isdecimal() and number.isascii()) or int(number) > NUMBER_LIMIT or place in parts:
            raise ValueError("card_bad_armour")
        parts[place] = int(number)
    return "; ".join(f"{place} {parts[place]}" for place in content().hit_locations if place in parts)


def armour_at(found):
    """Armour on each hit location (p. 211 margin: most enemies have one value everywhere)."""
    text = found["armour"]
    if text.isdecimal():
        return {place: int(text) for place in content().hit_locations}
    values = {place: 0 for place in content().hit_locations}
    for part in text.split(";"):
        name, _, number = part.strip().rpartition(" ")
        values[name] = int(number)
    return values


def worn_down(found, place, by):
    """The card's armour text after the wearing trait took ``by`` at ``place`` (p. 125), never below 0."""
    values = armour_at(found)
    values[place] = max(0, values[place] - by)
    if len(set(values.values())) == 1:
        return str(next(iter(values.values())))
    return "; ".join(f"{p} {v}" for p, v in values.items())


def _number(value, low=0):
    if value is None or value == "":
        return None
    if type(value) is not int or not low <= value <= NUMBER_LIMIT:
        raise ValueError("card_bad_number_one" if low else "card_bad_number")
    return value


def _values(data, old=None):
    """The card's values from a command's options over the old ones (None keeps a value; "" clears an optional)."""
    values = dict(old) if old else dict(maximum=None, armour="0", toughness=0, role=None, allowance=None,
                                       melee=None, dodge=None, weapon="", damage=None)
    for key in FIELDS:
        if key not in data or data[key] is None:
            continue
        value = data[key]
        if key == "armour":
            values[key] = parse_armour(str(value))
        elif key == "role":
            values[key] = find_name(content().combat["npc_roles"], str(value))
            if not values[key]:
                raise ValueError("card_bad_role")
        elif key == "weapon":
            text = str(value).strip()
            if len(text) > 40 or not text.isprintable():
                raise ValueError("card_bad_weapon")
            values[key] = text
        elif key in ("maximum", "melee", "dodge"):
            values[key] = _number(value, 1)
        else:
            values[key] = _number(value)
    if values["maximum"] is None or values["role"] is None:
        raise ValueError("card_needs")
    values["toughness"] = values["toughness"] or 0
    if content().combat["npc_roles"][values["role"]] is None:
        if old and old["role"] != values["role"] and data.get("allowance") is None:
            values["allowance"] = None
        if values["allowance"] is not None:
            raise ValueError("card_no_count")  # its Toughness Bonus decides, as a character's does
        if not values["toughness"]:
            raise ValueError("card_needs_toughness")
    return values


def _lines(old, new):
    """The card's changed values; a new card's the ones given (not those left at their defaults)."""
    return tuple(Line("card_" + key, None if old is None else old[key], new[key]) for key in FIELDS
                 if (old is None and new[key] not in (None, "", "0", 0)) or (old is not None and old[key] != new[key]))


def start(call, name, data):
    """A new card: its im_sheets row (finished, no Fate) and its typed values, from /combatant new."""
    try:
        values = _values(data)
    except ValueError as exc:
        return Outcome("refused", Msg(str(exc)))
    call.tx.execute("INSERT INTO im_sheets(character_id,finished,fate_total,fate_now) VALUES (?,1,0,0)",
                    (call.character,))
    call.tx.execute(f"INSERT INTO im_combatants(character_id, {_COLUMNS}, channel) VALUES (?, {', '.join('?' * 9)}, ?)",
                    (call.character, *(values[k] for k in FIELDS), call.channel))
    call.journal.event("card", call.character, lines=_lines(None, values))
    record_place(call.tx, call.character, call.actor, call.channel)
    return Outcome("done", redraw=(f"sheet:{call.character}",))


def change(call, data):
    """/combatant edit: the typed values given, the others kept."""
    old = card(call.tx, call.character)
    if old is None:
        return Outcome("refused", Msg("card_not_card"))
    try:
        values = _values(data, old)
    except ValueError as exc:
        return Outcome("refused", Msg(str(exc)))
    changed = _lines(old, values)
    if not changed:
        return Outcome("refused", Msg("card_unchanged"))
    call.tx.execute(f"UPDATE im_combatants SET {', '.join(k + '=?' for k in FIELDS)} WHERE character_id=?",
                    (*(values[k] for k in FIELDS), call.character))
    wounds, = call.tx.execute("SELECT wounds FROM im_sheets WHERE character_id=?", (call.character,)).fetchone()
    if values["maximum"] < wounds:  # a lower maximum: its Wounds stop there, and the History says so
        call.tx.execute("UPDATE im_sheets SET wounds=? WHERE character_id=?", (values["maximum"], call.character))
        changed = (*changed, Line("card_wounds", wounds, values["maximum"]))
    revise(call.tx, call.character)
    call.journal.event("card", call.character, lines=changed)
    from imbot import cast
    return cast.announced(call, Outcome("done", redraw=(f"sheet:{call.character}",)))


def shown(key, value):
    """A card value as the card and its History show it."""
    if value is None or value == "":
        return render("card_blank")
    return escape_markdown(str(value))


def fields(found, wounds):
    """The card's lines on its page and in /combatant list."""
    limit = allowance(found)
    rule = render("card_role_value" if defeat_by_count(found) else "card_role_dying", role=escape_markdown(
        found["role"]), allowance=limit)
    return ((render("field_wounds"), render("wounds_of", wounds=wounds, maximum=found["maximum"])),
            (render("card_role"), rule),
            (render("card_armour"), shown("armour", found["armour"])),
            (render("card_toughness"), str(found["toughness"])),
            (render("card_melee"), shown("melee", found["melee"])),
            (render("card_dodge"), shown("dodge", found["dodge"])),
            (render("card_weapon"), render("card_weapon_value", weapon=shown("weapon", found["weapon"]),
                                           damage=shown("damage", found["damage"]))))
