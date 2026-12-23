"""Roll tables, follow-up dice and random talent draws for /pulp table and Sanity posts."""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from engine.text.i18n import render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from engine.text.limits import MESSAGE
from engine.text.post_text import data_lang, split_groups
from cocbot.ui.talent_text import part_list_lines, talent_display

# /pulp table choices (3.1-3.3, 4.3, 1.8).
TABLES = ("bout_real_time", "bout_summary", "insane_talents", "failed_casting", "random_talents",
          "bout_real_time_7e", "bout_summary_7e", "phobias", "manias")      # the 7e bouts and the lists


# --- roll tables (3.1-3.3, 4.3) and random talents (1.8) ----------------------------------------------

def table_text(tr, lang: str, campaign: bool = False, rolled: Sequence = (), about: Optional[str] = None,
               standard: bool = False) -> str:
    """One table roll. An insane talent shows its parts, each with its tag, not its summary.
    ``about`` names the investigator it is about; ``rolled`` (cocbot.pulp.table_effects.roll_extras) are the dice the entry
    names, shown with the entry, then the changes they make. ``standard``: about an investigator with no
    pulp talents to lose, so a bout's Amnesia is worded without them."""
    table = data.tables()[tr.table_key]
    dl = data_lang(lang)
    extra = table_extra_lines(tr.entry, rolled, about, lang)
    from cocbot.campaigns.sanity_bouts import is_bout_table
    if about and is_bout_table(tr.table_key):
        extra.append(render("tr2_handover", lang, name=about))
    if tr.table_key == "insane_talents":
        lines = [render("pp_table_head", dl, table=table.name, die=tr.die, roll=tr.roll, entry=tr.entry.name)]
        lines += extra + part_list_lines(R.insane_talent_key(tr.entry.name), lang, campaign)
        return "\n".join(lines + [render("pp_table_insane_hint", lang)])
    summary = tr.entry.summary
    if tr.table_key == "bout_summary" and tr.entry.name == "Battered":
        summary = render("fx17c2_battered_summary", lang)
    if standard and tr.table_key in ("bout_real_time", "bout_summary") and str(tr.entry.name).strip().lower() == "amnesia":
        summary = render(f"fx_y_amnesia_std_{tr.table_key}", dl)
    from cocbot.campaigns.sanity_bouts import localized      # the 7e bout tables and the lists, in both
    if localized(tr.table_key, tr.entry, "en") is not None:
        head = []
        for c in (("en", "zh") if lang == "both" else (lang,)):
            name, entry, said = localized(tr.table_key, tr.entry, c)
            head.append(render("pp_table_line" if said else "pp_table_head", c, table=name, die=tr.die, roll=tr.roll,
                               entry=entry, summary=said))
        return "\n".join(head + extra)
    text = render("pp_table_line", dl, table=table.name, die=tr.die, roll=tr.roll, entry=tr.entry.name,
                  summary=summary)
    return "\n".join([text] + extra)


def about_line(name: str, lang: str) -> str:
    return render("nt_about", lang, name=name)


def dice_unit(unit: str, n: int, lang: str) -> str:
    """A rolled number with what it counts (7 rounds, 4 SAN)."""
    return render(f"nt_unit_{unit}", lang, n=n)


def displayed_unit(unit: str, n: int, lang: str) -> str:
    """Keep the stored condition label (dice_unit) unchanged."""
    if n == 1 and unit in ("hours", "rounds"):
        return render(f"tr2_{unit[:-1]}", lang, n=n)
    return dice_unit(unit, n, lang)


def change_words(changes, lang: str) -> str:
    """"POW +6, SAN -4" / "HP halved" (cocbot.pulp.table_effects.Change)."""
    from cocbot.ui.keeper_text import resource_name
    bits = []
    for c in changes:
        name = render("nt_pow", lang) if c.field == "pow" else resource_name(c.field, lang)
        bits.append(render("nt_halved", lang, field=name) if c.halve else f"{name} {c.delta:+d}")
    return ", ".join(bits)


def table_extra_lines(entry, rolled: Sequence, about: Optional[str], lang: str) -> List[str]:
    if lang == "both":          # each line whole in one language, English first (as /adjust's text)
        en, zh = table_extra_lines(entry, rolled, about, "en"), table_extra_lines(entry, rolled, about, "zh")
        return en + [line for line in zh if line not in en]
    from cocbot.pulp import table_effects as TE
    lines = [about_line(about, lang)] if about else []
    for r in rolled:
        if r.id == "usual_duration":
            lines.append(render("fx18v_duration", lang, hours=displayed_unit("hours", r.total, lang)))
            continue
        if r.id == "radius":
            lines.append(render("fx18v_radius", lang, die=r.dice[0], yards=r.total))
            continue
        how = f"{r.roll} ({'+'.join(str(d) for d in r.dice)})" if len(r.dice) > 1 else r.roll
        lines.append(render("nt_dice", lang, dice=how, what=displayed_unit(r.unit, r.total, lang)))
    changes = TE.changes(entry, rolled)
    if changes:
        lines.append(render("nt_changes", lang, list=change_words(changes, lang)))
    return lines


def random_talents_groups(rolled, lang: str, wanted: Optional[int] = None,
                          campaign: bool = False, about: Optional[str] = None) -> Tuple[List[str], List[List[str]], List[str]]:
    """The rolled talents as (title lines, one group per talent: its heading then its parts with their tags,
    closing lines); when fewer than ``wanted`` came back (the hero holds the rest), the closing line says so."""
    order = {int(t["d4"]): t["name"] for t in data._raw("talents.json")["tables"]}
    groups = [["• " + render("pp_table_random_line", data_lang(lang), t=r.table_roll, table=order.get(r.table_roll, "?"),
                             e=r.entry_roll, talent=talent_display(r.key))] + part_list_lines(r.key, lang, campaign)
              for r in rolled]
    tail = ([render("pp_table_random_fewer", lang, n=len(rolled), wanted=wanted)]
            if wanted is not None and len(rolled) < wanted else [])
    if wanted == 0:          # a hero whose number of talents is 0 is told so, not shown a bare heading
        tail = [render("ha_table_random_zero", lang)]
    head = [render("pp_table_random_title", lang)] + ([about_line(about, lang)] if about else [])
    return head, groups, tail


def random_talents_text(rolled, lang: str, wanted: Optional[int] = None, campaign: bool = False) -> str:
    head, groups, tail = random_talents_groups(rolled, lang, wanted, campaign)
    return "\n".join(head + [line for g in groups for line in g] + tail)


def random_talents_messages(rolled, lang: str, wanted: Optional[int] = None, campaign: bool = False,
                            limit: int = MESSAGE, about: Optional[str] = None) -> List[str]:
    """``random_talents_text`` in messages that split only between talents (``split_groups``)."""
    return split_groups(*random_talents_groups(rolled, lang, wanted, campaign, about), limit=limit)
