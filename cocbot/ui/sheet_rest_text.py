"""Lane B1: text for the rest of the sheet (cocbot.characters.sheet_rest), kept free of discord imports.

The sheet's first page gains money, the first three weapons and the fellow investigators; the ten backstory boxes go
on a Backstory page, and the player's story, gear and every weapon on a Story & gear page, so each page stays within
Discord's limits (an embed holds at most 6,000 characters, a field 1,024).
"""
from __future__ import annotations

from typing import List, Mapping, Sequence, Tuple

from cocbot.characters.models import Investigator
from cocbot.characters.sheet_rest import BACKSTORY_KEYS, SheetRest, Weapon, money_for
from cocbot.i18n import label, render

EMBED_TOTAL = 6000
FIELD_MAX = 1024
WEAPONS_ON_SHEET = 3

Field = Tuple[str, str]


def _one(lang: str) -> str:
    """Lines packed with several labels read better in one language: bilingual uses English for them."""
    return "en" if lang == "both" else lang


def weapon_line(w: Weapon, skill_name: str, value: int, lang: str) -> str:
    """`**.38 revolver** · Firearms (Handgun) 40 (20/8) · Damage 1D10 · ...`, leaving out what is blank."""
    one = _one(lang)
    bits = [f"**{w.name}**", f"{skill_name} {value} ({value // 2}/{value // 5})"]
    for code, v in (("b1_w_damage", w.damage), ("b1_w_range", w.range), ("b1_w_attacks", w.attacks),
                    ("b1_w_ammo", w.ammo), ("b1_w_malf", w.malfunction)):
        if v is not None and str(v) != "":
            bits.append(render(code, one, v=v))
    if getattr(w, "ammo_capacity", None):           # batch 15, lane A: the magazine's size
        bits.append(render("b15a_w_capacity", one, v=w.ammo_capacity))
    if w.impales is not None:                       # lane CB: the player's own yes/no
        bits.append(render("cb_w_impales" if w.impales else "cb_w_no_impale", one))
    return " · ".join(bits)


def weapon_lines(rest: SheetRest, names: Mapping[str, str], values: Mapping[str, int], lang: str) -> List[str]:
    return [weapon_line(w, names.get(w.skill_key, w.skill_key), int(values.get(w.skill_key, 0)), lang)
            for w in rest.weapons]


def money_text(rest: SheetRest, credit_rating: int, lang: str) -> str:
    m = money_for(credit_rating)
    cash = rest.cash or render("b1_from_cr", lang, amount=m.cash)
    assets = rest.assets or render("b1_from_cr", lang, amount=m.assets or render("b1_money_none", lang))
    return render("b1_money_value", lang, spending=m.spending, cash=cash, assets=assets)


def _join(lines: Sequence[str], limit: int = FIELD_MAX) -> str:
    out: List[str] = []
    size = 0
    for i, line in enumerate(lines):
        if size + len(line) + 1 > limit - 12:
            out.append(f"… +{len(lines) - i}")
            break
        out.append(line)
        size += len(line) + 1
    return "\n".join(out)


def _chunked(title: str, more_title: str, lines: Sequence[str]) -> List[Field]:
    """Lines in as many fields as they need (the first titled ``title``, the rest ``more_title``)."""
    fields: List[Field] = []
    part: List[str] = []
    size = 0
    for line in lines:
        line = line[:FIELD_MAX - 1]
        if part and size + len(line) + 1 > FIELD_MAX:
            fields.append((more_title if fields else title, "\n".join(part)))
            part, size = [], 0
        part.append(line)
        size += len(line) + 1
    if part:
        fields.append((more_title if fields else title, "\n".join(part)))
    return fields


def main_fields(inv: Investigator, rest: SheetRest, credit_rating: int, weapon_texts: Sequence[str],
                fellows: Sequence[Tuple[str, Sequence[str]]], lang: str) -> List[Field]:
    """What the sheet's first page gains: money, the first weapons, the fellow investigators."""
    fields: List[Field] = [(label("b1_money_title", lang, 256, cr=credit_rating), money_text(rest, credit_rating, lang))]
    if rest.armour is not None:                     # lane CB: the investigator's own armour
        fields.append((label("cb_sheet_armour_title", lang, 256), render("cb_sheet_armour_value", lang, armour=rest.armour)))
    if weapon_texts:
        shown = list(weapon_texts[:WEAPONS_ON_SHEET])
        if len(weapon_texts) > WEAPONS_ON_SHEET:
            shown.append(render("b1_weapons_more", lang, n=len(weapon_texts) - WEAPONS_ON_SHEET))
        fields.append((label("b1_weapons_title", lang, 256, n=len(weapon_texts)), _join(shown)))
    lines = [render("b1_fellows_line", lang, campaign=camp, who=", ".join(names) if names else
                    render("b1_fellows_none", lang)) for camp, names in fellows]
    if lines:
        fields.append((label("b1_fellows_title", lang, 256), _join(lines)))
    return fields


def backstory_page(inv: Investigator, rest: SheetRest, lang: str) -> Tuple[str, str, List[Field], str]:
    """(title, description, fields, footer) of the Backstory page: every box, filled or not."""
    fields: List[Field] = []
    for key in BACKSTORY_KEYS:
        text = rest.backstory.get(key)
        name = (label("sw_p_key_mark", lang, 256, box=label(f"b1_box_{key}", lang, 200))
                if key == rest.key_connection else label(f"b1_box_{key}", lang, 256))      # sweep P: the key connection
        fields.append((name, (text or "—")[:FIELD_MAX]))
    desc = render("b1_backstory_desc", lang, n=rest.backstory_filled)
    if rest.key_connection:
        desc += "\n" + render("sw_p_key_line", lang, box=label(f"b1_box_{rest.key_connection}", lang, 200))
    return (label("b1_page_title_backstory", lang, 256, name=inv.name), desc, fields,
            render("b1_pages_footer", lang, id=inv.id))


def story_page(inv: Investigator, rest: SheetRest, weapon_texts: Sequence[str],
               lang: str) -> Tuple[str, str, List[Field], str]:
    """(title, description, fields, footer) of the Story & gear page: the player's story as the description, the
    pronouns, gear and every weapon."""
    desc = rest.my_story or render("b1_story_none", lang)
    fields: List[Field] = []
    if inv.pronouns or rest.portrait_url:
        look = []
        if inv.pronouns:
            look.append(render("b1_pronouns_line", lang, v=inv.pronouns))
        if rest.portrait_url:
            look.append(render("b1_portrait_line", lang))
        fields.append((label("b1_look_title", lang, 256), "\n".join(look)))
    fields.append((label("b1_gear", lang, 256), (rest.gear or render("b1_gear_none", lang))[:FIELD_MAX]))
    if weapon_texts:
        fields += _chunked(label("b1_weapons_title", lang, 256, n=len(weapon_texts)),
                           label("b1_weapons_more_title", lang, 256), weapon_texts)
    else:
        fields.append((label("b1_weapons_title", lang, 256, n=0), render("b1_weapons_none", lang)))
    return (label("b1_page_title_story", lang, 256, name=inv.name), desc[:4096], fields,
            render("b1_pages_footer", lang, id=inv.id))


def fits(total: int, field: Field) -> bool:
    """Whether one more field keeps an embed of ``total`` characters within Discord's 6,000."""
    return total + len(field[0]) + len(field[1]) <= EMBED_TOTAL


__all__ = ["backstory_page", "fits", "main_fields", "money_text", "story_page", "weapon_line", "weapon_lines"]
