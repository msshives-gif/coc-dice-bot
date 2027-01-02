"""The weapons list as the shared picker shows it (cocbot.weapon_list; docs/ROLLS.md section 13): each weapon's
entry and its card, in the reader's language. No Discord here. The picker on the weapons page
(apps/discord_bot/sheet/weapon_list_views.py) reads it through pick_list and pick_card; the weapon pick before a roll
(apps/discord_bot/play/combat/weapon_pick_views.py) builds its own list from the same entries.
"""
from __future__ import annotations

from typing import Iterable, Optional

from cocbot import weapon_list as WL
from cocbot.campaigns.creation import draft_notice
from cocbot.campaigns.modern import modern_on
from cocbot.characters import sheet_values
from cocbot.db import repo_investigators
from cocbot.db.repo_skill_defs import skill_names
from engine.table import contracts
from engine.text.i18n import default_lang, render

SHEET_LIST = "weapons"   # the list the weapons page opens
SPLIT = "-.,()（）、/"      # also separate words when searching, as cocbot.weapon_list.search folds them


def weapon_name(entry: dict, lang: str) -> str:
    return entry["zh"] if lang == "zh" else entry["en"]


def entry_line(entry: dict, lang: str, ruleset: Optional[str] = None) -> str:
    """Damage, base range and attacks in the viewer's book's values, as the card shows them."""
    v = WL.values(entry, ruleset)
    line = f"{v['damage']} · {v['range']} · {v['attacks']}"
    return line + (" · " + render("sw_d_card_rare", lang) if entry.get("rare") else "")


def entries(weapons: Iterable[dict], lang: str, ruleset: Optional[str]) -> tuple:
    """Each weapon as a picker entry: its name in the reader's language, found by its other names too."""
    return tuple(contracts.Entry(w["id"], weapon_name(w, lang), entry_line(w, lang, ruleset), w["kind"],
                                 words=" ".join((w["en"], w["zh"], w["id"], w["id"].replace("_", " "),
                                                 *w.get("aliases", ()))))
                 for w in weapons)


def unoffered(weapons, modern: bool, ruleset: Optional[str], lang: str) -> dict:
    """In a game without the modern-game switch, the modern weapons a search would have found, with the reason
    they are not offered (fx17b2_modern); nothing when the switch is on."""
    if modern:
        return {}
    gone = [w for w in weapons if not WL.offered(w, modern, ruleset)]
    return dict(split=SPLIT, hidden=entries(gone, lang, ruleset), hidden_note=render("fx17b2_modern", lang))


def _lang(viewer) -> str:
    return viewer.lang or default_lang()


def pick_list(tx, key, character, viewer):
    """The weapons page's list: every weapon the sheet's game offers (the modern-game switch, the ruleset's values),
    by kind."""
    inv = repo_investigators.get(tx, character)
    if key != SHEET_LIST or inv is None:
        return contracts.Picks(())
    lang = _lang(viewer)
    modern = modern_on(tx, inv)
    found = WL.available(WL.weapons(), modern, inv.ruleset)
    kinds = tuple((k, render(f"sw_d_kind_{k}", lang)) for k in WL.kinds() if any(w["kind"] == k for w in found))
    note = "\n".join(filter(None, (draft_notice(tx, inv, lang), render("sw_d_list_start", lang, n=len(found)))))
    return contracts.Picks(entries(found, lang, inv.ruleset), kinds, render("sw_d_list_title", lang, name=inv.name), note,
                           **({"split": SPLIT} | unoffered(WL.weapons(), modern, inv.ruleset, lang)))


def add_blocked(tx, viewer):
    """The same warning for Type it on the list and Add to sheet on the card."""
    inv = repo_investigators.get(tx, viewer.character)
    if inv.is_archived:
        why = render("screen_restore", _lang(viewer), id=inv.id)
    elif len(sheet_values.load_weapons(tx, inv.id)) >= sheet_values.WEAPONS_MAX:
        why = render("b1_weapons_full", _lang(viewer), max=sheet_values.WEAPONS_MAX)
    else:
        return ""
    return f"⚠️ {why}"


def pick_card(tx, key, entry, character, viewer):
    """What adding the weapon fills in; None once the sheet's game no longer offers it. Add to sheet is greyed, with
    the reason, while it cannot add: an archived investigator, a full weapons list."""
    inv = repo_investigators.get(tx, character)
    found = WL.get(entry)
    if key != SHEET_LIST or inv is None or found is None or not WL.offered(found, modern_on(tx, inv), inv.ruleset):
        return None
    lang = _lang(viewer)
    lines = tuple(card_text(tx, found, inv.ruleset, lang).split("\n"))
    why = add_blocked(tx, viewer)
    return contracts.Card(lines + ((why,) if why else ()), (("take", render("sw_d_btn_add", lang)),),
                          ("take",) if why else (), notice=draft_notice(tx, inv, lang))


def _book_pages(pages: str, lang: str) -> str:
    out = []
    for p in pages.split():
        out.append(render("sw_d_book_k" if p.startswith("K") else "sw_d_book_p", lang, page=p[1:]))
    return " · ".join(out)


def _each(lang: str, build) -> str:
    """build(l) in the reader's language; for "both" the English text, then the Chinese one."""
    if lang == "both":
        return "\n".join((build("en"), build("zh")))
    return build(lang)


def card_text(conn, entry: dict, ruleset: Optional[str], lang: str) -> str:
    """What adding the weapon fills in, in the reader's language."""
    if lang == "both":
        return _each(lang, lambda l: card_text(conn, entry, ruleset, l))
    v = WL.values(entry, ruleset)
    era = render("fx17b2_modern_era", lang) if v["era"] == "modern" else v["era"]
    other = v["en"] if lang == "zh" else v["zh"]
    lines = [render("sw_d_card_head_single" if lang == "en" else "sw_d_card_head", lang,
                    name=weapon_name(v, lang), other=other, kind=render(f"sw_d_kind_{v['kind']}", lang),
                    skill=skill_names(conn, lang).get(v["skill"], v["skill"])),
             render("sw_d_card_fields", lang, damage=v["damage"], range=v["range"], attacks=v["attacks"],
                    ammo=v["ammo"] or "—", malf=v["malfunction"] if v["malfunction"] is not None else "—"),
             render("sw_d_card_rules", lang, imp=render("cb_yes" if v["impales"] == "yes" else "cb_no", lang),
                    db=render(f"sw_d_card_db_{v['db']}", lang)),
             *([render("b16c2_card_single_use", lang)] if v["id"] == "shuriken" else []),
             render("sw_d_card_source", lang, books=_book_pages(v["pages"], lang), era=era)
             + (" · " + render("sw_d_card_rare", lang) if v.get("rare") else ""),
             price_line(entry, ruleset, lang)]
    if v.get("single_use") and v["id"] not in ("shuriken", "law"):
        lines.append(render("fx18u_consumed", lang))
    lines.extend(WL.conditions(v, lang))
    if v.get("magazines"):
        lines.append(render("fx17b2_mags", lang, sizes="/".join(map(str, v["magazines"]))))
    if v["ammo"].isdigit() and int(v["ammo"]) > sheet_values.CAPACITY_MAX:
        lines.append(render("fx17b2_hand_count", lang, max=sheet_values.CAPACITY_MAX))
    if entry.get("k"):                                   # the books differ: whose values these are, and where
        pages = entry.get("pages", "").split()
        own = next((p for p in pages if p.startswith("P" if ruleset == "pulp" else "K")), None)
        other = next((p for p in pages if p != own), None)
        if own is not None and other is not None:
            lines.append(render("fx13c_card_values", lang, book=_book_pages(own, lang), other=_book_pages(other, lang),
                                rules=render("fx13c_rules_pulp" if ruleset == "pulp" else "fx13c_rules_7e", lang)))
    lines.append(render("sw_d_card_editable", lang))
    return "\n".join(lines)


def price_line(entry: dict, ruleset: Optional[str], lang: str) -> str:
    """The price in the reader's book (Pulp Cthulhu's 1930s price for a Pulp hero, the Keeper
    Rulebook's 1920s price for a standard 7e investigator), or that its table gives none. Not written to the sheet."""
    pulp = ruleset == "pulp" and entry["era"] != "modern"
    own = next((p for p in entry.get("pages", "").split() if p.startswith("P" if pulp else "K")), None)
    book = _book_pages(own, lang) if own else render("b14d_book_p" if pulp else "b14d_book_k", lang)
    era = "1930s" if pulp else "1920s"
    if not pulp and entry.get("price_k_era"):       # a one-figure price of a later era (K p. 403)
        era = render(f"fx14l_era_{entry['price_k_era']}", lang)
    if entry["era"] == "modern":
        era = render("fx17b2_modern_era", lang)
    rules = render("fx13c_rules_pulp" if ruleset == "pulp" else "fx13c_rules_7e", lang)
    shown = WL.price(entry, ruleset)
    if shown is None:
        return render("b14d_card_no_price", lang, era=era, book=book, rules=rules)
    return render("b14d_card_price", lang, price=shown, era=era, book=book, rules=rules)


__all__ = ["SHEET_LIST", "SPLIT", "add_blocked", "card_text", "entries", "entry_line", "pick_card", "pick_list", "price_line",
           "unoffered", "weapon_name"]
