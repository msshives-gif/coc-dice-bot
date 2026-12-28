"""Pulp rules, hero details and History for the Keeper Console, plus /pulp reference topics."""
from __future__ import annotations

import json
from typing import List, Optional, Tuple

from cocbot import event_kinds as ek
from cocbot.campaigns.rules import CampaignRules
from cocbot.characters.models import Investigator
from engine.text.i18n import Msg, render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP
from engine.text.limits import FIELD_VALUE
from engine.text.post_text import data_lang
from cocbot.ui.talent_text import _both, part_name, tag, talent_display

REFERENCE_TOPICS = ("luck", "healing", "dying", "combat", "psychic", "casting", "dual_wielding", "mooks", "cash",
                    "sanity", "firearms")
_REF_KEYS = {"firearms": ("b16d_reftopic_firearms", "b16d_ref_firearms", "b16d_ref_title")}  # both rulesets


def roll_event_detail(detail: Optional[str], lang: str, shown) -> str:
    """What the Keeper's record of a private roll adds (from roll_talents.keeper_record,
    judged when the history is drawn): a roll that was replaced says by which roll and gives no instruction; each part
    declared before it; the consequence the Keeper applies exactly when the player's message for the roll as it now
    stands gives it (a part declared on a roll this one replaces shows only that consequence); for a replacement, the
    part applied after the roll and the roll it replaces. Each piece is tagged."""
    if not detail:
        return ""
    try:
        d = json.loads(detail)
    except ValueError:
        return ""
    dl = data_lang(lang)
    out: List[str] = []
    if d.get("replaced_by"):
        out.append(render("ev_rt_replaced_by", dl, tag=tag("auto"), new=shown[d["replaced_by"]]))
    for r in d.get("rows", ()):
        part = next((p for p in R.talent_parts(r.get("talent", "")) if p.id == r.get("part")), None)
        name = part_name(r.get("talent", ""), part)
        effect = _both(f"pp_apply_{r['effect']}") if r.get("effect") else _both("rt_effect_declared_none")
        if r.get("how") == "applied":
            out.append(render("ev_rt_applied", dl, tag=tag("auto"), talent=name, effect=effect, old=shown.get(r.get("replaces"))))
            continue
        if r.get("roll", d.get("roll")) == d.get("roll"):
            out.append(render("ev_rt_declared", dl, tag=tag("auto" if r.get("effect") else "manual"), talent=name,
                              effect=effect))
        if r.get("due") and part is not None and part.on_fail:
            against = _both("ev_rt_against", versus=r["versus"]) if r.get("versus") else ""
            out.append(render("ev_rt_keeper", dl, tag=tag("manual"), talent=name, against=against, text=part.on_fail))
    return " · ".join(out)


# --- campaign rules, Keeper detail ------------------------------------------------------------------

def rules_pulp_summary(rules: CampaignRules, lang: str) -> str:
    """The Pulp settings of a rule profile ('' for a standard 7e profile)."""
    if rules.ruleset != PULP:
        return ""
    on, off = render("rules_on", lang), render("rules_off", lang)
    cap = str(rules.luck_cap) if rules.luck_cap else render("pp_rules_no_cap", lang)
    fumble = (render("pp_rules_luck_cost", lang, n=rules.pulp_fumble_cost) if rules.pulp_fumble_cost
              else render("pp_rules_not_allowed", lang))
    # who picks a two-effect talent's effect, after the Pulp settings (each passed as a message, so a
    # bilingual summary shows each language once)
    return render("tk_rules_pulp", lang, pick=Msg(f"tk_rules_pick_{rules.talent_pick}"), pulp=Msg(
        "pp_rules_pulp", cap=cap, talents=rules.pulp_talents, avoid=on if rules.pulp_avoid_death else off,
        halve=on if rules.pulp_halve_san else off, fumble=fumble))


def keeper_pulp_field(inv: Investigator, lang: str, limit: int = FIELD_VALUE) -> Optional[Tuple[str, str]]:
    """Keeper Console detail: a Pulp hero's archetype and talents (None for standard 7e). The lines
    carrying English-only data (archetype and talent names) are shown once, in English, in bilingual
    mode (``data_lang``), and the value is built to fit ``limit`` (an embed field cannot be split): the
    talents that fit, in order, then how many more there are. Never longer than ``limit``."""
    if not inv.is_pulp:
        return None
    dl = data_lang(lang)
    arch = data.archetype(inv.archetype_key) if inv.archetype_key else None
    first = (render("pp_kp_archetype", dl, archetype=arch.name, core=inv.core_characteristic or "-") if arch
             else render("pp_kp_no_archetype", lang))
    title = render("pp_kp_detail_pulp", lang)
    names = [talent_display(k) for k in inv.talents]
    if not names:
        return title, first + "\n" + render("pp_kp_talents", lang, talents=render("kp_none", lang))
    value = ""
    for shown in range(len(names), -1, -1):
        listed = ", ".join(names[:shown])
        if shown < len(names):
            listed = (listed + " " if listed else "") + render("pp_kp_talents_more", dl, n=len(names) - shown)
        value = first + "\n" + render("pp_kp_talents", dl, talents=listed)
        if len(value) <= limit:
            break
    return title, value


def pulp_event_detail(kind: str, detail: Optional[str], lang: str) -> str:
    """What a Pulp Luck event's campaign history line adds for the Keeper, from the stored
    ``pulp_events.detail_json`` the event refers to: the Sanity loss asked and resulting (halved,
    Resilient points), the dice and hit points healed, the round stayed conscious, the talent used, the
    recovery roll and gain. '' when there is nothing to add (ignoring a fumble says so already)."""
    if not detail:
        return ""
    try:
        d = json.loads(detail)
    except ValueError:
        return ""
    k = ek.PULP_LUCK.get(kind, kind)
    dice = d.get("dice") or []
    if k == ek.PULP_SCRATCH:
        return render("ev_pulp_detail_scratch", lang, die=dice[0] if dice else "-", heal=d.get("heal", 0))
    if k == ek.PULP_AVOID_DEATH:
        return render("ev_pulp_detail_avoid_death", lang, die=dice[0] if dice else "-",
                      bonus=R.AVOID_DEATH_HEAL_BONUS, heal=d.get("heal", 0))
    if k == ek.PULP_HALVE_SANITY:
        text = render("ev_pulp_detail_halve_sanity", lang, loss=d.get("sanity_loss"), final=d.get("sanity_loss_after"))
        extras = ([render("ev_pulp_detail_halved", lang)] if d.get("halved") else []) + (
            [render("ev_pulp_detail_resilient", lang, tag=tag("auto"), points=d["resilient_points"])]
            if d.get("resilient_points") else [])
        if d.get("hardened_half") is not None:
            extras.insert(0, render("fx18r_half", lang, half=d["hardened_half"]))
        return text + (f" ({', '.join(extras)})" if extras else "")
    if k == ek.PULP_STAY_CONSCIOUS:
        return render("ev_pulp_detail_stay_conscious", lang, round=d.get("round_number"))
    if k == ek.PULP_TALENT_SPEND:           # the talent's effect here is the Luck the bot took
        return render("ev_pulp_detail_talent", data_lang(lang), tag=tag("auto"),
                      talent=talent_display(d.get("talent_key") or ""))
    if k == ek.PULP_RECOVER_LUCK:
        return render("ev_pulp_detail_recover_luck", lang, roll=d.get("recovery_roll"), gain=d.get("luck_gain", 0))
    return ""


# --- reference (own words; docs/PULP.md "ref" items) ---------------------------------------------------

def reference_text(topic: str, lang: str) -> str:
    name_key, text_key, title_key = _REF_KEYS.get(topic, (f"pp_reftopic_{topic}", f"pp_ref_{topic}", "pp_ref_title"))
    title = render(title_key, lang, topic=render(name_key, lang))
    return title + "\n" + render(text_key, lang)


__all__ = [
    "REFERENCE_TOPICS", "roll_event_detail", "keeper_pulp_field", "pulp_event_detail", "reference_text",
    "rules_pulp_summary",
]
