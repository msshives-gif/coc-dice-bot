"""Text for Pulp Cthulhu at the table: /check talent dice, Luck spends, recovery, wounds,
healing, roll tables, talents and the own-words reference (no Discord dependency).

Outcome texts show only numbers the service returned. Confirmations show the plan returned by
PulpService.preview (the action's own terms, nothing written); PulpService decides again when
the player confirms, and refuses when the hero, campaign, Luck or cost differ from what the
confirmation showed (DX1). Rules basis: docs/PULP.md (items cited).
"""
from __future__ import annotations

import json
from typing import List, Optional, Sequence, Tuple

from cocbot.campaigns.rules import CampaignRules
from cocbot.characters.models import Investigator
from cocbot.i18n import Msg, NamesByLang, localize, render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP

# /pulp table choices (3.1-3.3, 4.3, 1.8) and /pulp reference topics (items marked "ref").
TABLES = ("bout_real_time", "bout_summary", "insane_talents", "failed_casting", "random_talents")
REFERENCE_TOPICS = ("luck", "healing", "dying", "combat", "psychic", "casting", "dual_wielding", "mooks", "cash",
                    "sanity")
TALENT_KINDS = ("pulp", "insane")


# --- message size and English-only data (CX4) --------------------------------------------------------

MESSAGE_LIMIT = 2000           # Discord message content
FIELD_LIMIT = 1024             # embed field value (cannot be split: DX6 fits it and counts the rest)
EMBED_LIMIT = 4000             # embed description as the Pulp prompts use it


def split_message(text: str, limit: int = MESSAGE_LIMIT) -> List[str]:
    """CX4: the parts to send for ``text``, each at most ``limit`` characters, split at line ends (a
    single longer line is split inside it). No character is dropped: every Pulp message goes out
    through this instead of being sliced."""
    parts: List[str] = []
    current: Optional[str] = None
    for line in text.split("\n"):
        split = False
        while len(line) > limit:
            if current is not None:
                parts.append(current)
                current = None
            parts.append(line[:limit])
            line, split = line[limit:], True
        if split and not line:
            continue
        if current is None:
            current = line
        elif len(current) + 1 + len(line) <= limit:
            current += "\n" + line
        else:
            parts.append(current)
            current = line
    if current is not None:
        parts.append(current)
    return parts


def data_lang(lang: str) -> str:
    """The language for a line that carries English-only data (talent names and summaries, table
    entries): bilingual mode shows such a line once, in English, instead of the same data twice
    (CX4; the Talents step does the same)."""
    return "en" if lang == "both" else lang


# --- names -----------------------------------------------------------------------------------------

def talent_display(key: str) -> str:
    """A talent's name: a pulp talent, an insane talent, or the key itself."""
    t = data.talent(key)
    if t is not None:
        return t.name
    entry = R.insane_talents().get(key)
    return entry.name if entry is not None else key


def talent_summary(key: str) -> str:
    t = data.talent(key)
    if t is not None:
        return t.summary
    entry = R.insane_talents().get(key)
    return entry.summary if entry is not None else ""


def talent_kind(key: str) -> str:
    return "pulp" if data.talent(key) is not None else "insane"


def _fixed_cost(t) -> Optional[int]:
    return t.luck_cost if isinstance(t.luck_cost, int) and not isinstance(t.luck_cost, bool) else None


def luck_cost_talents(inv: Investigator) -> List[Tuple[str, int]]:
    """The hero's talents with a fixed Luck cost (talents.json luck_cost is a whole number)."""
    out = []
    for k in inv.talents:
        t = data.talent(k)
        if t is not None and _fixed_cost(t) is not None:
            out.append((k, int(t.luck_cost)))
    return out


def ruleset_name(ruleset: str, lang: str) -> str:
    return render("pp_ruleset_pulp" if ruleset == PULP else "pp_ruleset_coc7e", lang)


# Messages whose parameters carry ruleset codes (fix round FX3), and which parameters they are.
RULESET_PARAMS = {"join_ruleset_mismatch": ("hero", "campaign"), "join_ruleset_mixed": ("hero", "campaign"),
                  "rules_ruleset_mixed": ("ruleset",)}


def readable_rulesets(msg: Msg) -> Msg:
    """The same message with ruleset codes ('pulp', 'coc7e') shown as ruleset names in each language;
    any other message is returned unchanged."""
    params = RULESET_PARAMS.get(getattr(msg, "code", ""))
    if not params:
        return msg
    values = dict(msg.params)
    for p in params:
        if isinstance(values.get(p), str):
            values[p] = {lang: ruleset_name(values[p], lang) for lang in ("en", "zh")}
    return Msg(msg.code, **values)


def notes_text(notes: Sequence[Msg], lang: str) -> str:
    """Join notes (``CampaignService.join_warnings``) as bullet lines, ruleset names readable."""
    return "\n".join("• " + localize(readable_rulesets(n), lang) for n in notes)


# --- /check (plan.md decision; docs/PULP.md 1.8) ---------------------------------------------------

def check_talents(rules: CampaignRules, target) -> Tuple[int, Tuple[str, ...], Tuple[str, ...]]:
    """Talent dice for a /check target: rules.check_modifiers for the rolling hero, only while
    the Pulp ruleset is in force for the roll (no hero or a standard 7e profile: nothing)."""
    inv = getattr(target, "investigator", None)
    if inv is None or rules.ruleset != PULP:
        return 0, (), ()
    return R.check_modifiers(inv.talents, target.kind, target.key)


def check_talent_lines(applied: Sequence[str], reminders: Sequence[str], lang: str,
                       capped_at: Optional[int] = None) -> List[str]:
    lines: List[str] = []
    if applied:
        lines.append(render("pp_check_bonus", data_lang(lang), talents=", ".join(talent_display(k) for k in applied)))
        if capped_at is not None:
            lines.append(render("pp_check_bonus_capped", lang, max=capped_at))
    for k in reminders:
        lines.append(render("pp_check_reminder", data_lang(lang), talent=talent_display(k), summary=talent_summary(k)))
    return lines


# --- Luck on a roll (2.8, 2.20) --------------------------------------------------------------------

def luck_prompt_lines(roll, lang: str) -> List[str]:
    """Extra lines for the Spend Luck prompt: the Pulp improvement rule and the per-roll cap."""
    lines: List[str] = []
    if roll.rules.ruleset == PULP and roll.subject_kind == "skill":
        lines.append(render("pp_luck_no_check", lang))
    if roll.rules.luck_cap:
        lines.append(render("pp_luck_cap", lang, cap=roll.rules.luck_cap))
    return lines


# --- refusals ---------------------------------------------------------------------------------------

def needs_pulp_text(inv: Investigator, campaign_name: Optional[str], lang: str) -> str:
    if campaign_name:
        return render("pp_needs_pulp_campaign", lang, campaign=campaign_name)
    return render("pp_needs_pulp_hero", lang, name=inv.name)


# --- confirmations (2.2-2.6, talents 1.8) ----------------------------------------------------------

def confirm_text(p, lang: str) -> str:
    """The confirmation for one Luck action, with its arithmetic, from ``PulpService.preview`` (a
    PulpPreview: the plan the action would execute, computed by the action's own terms). The
    service raised any refusal before this point and decides again on Confirm."""
    name, luck, cost, after = p.investigator_name, p.luck, p.cost, p.luck_after
    if p.kind == "scratch":
        body = render("pp_confirm_scratch", lang, name=name, cost=cost, luck=luck, after=after, hp=p.hp,
                      max=p.hp_max)
    elif p.kind == "avoid_death":
        body = render("pp_confirm_avoid_death", lang, name=name, luck=luck, hp=p.hp, max=p.hp_max, min=p.luck_min)
    elif p.kind == "ignore_fumble":
        body = render("pp_confirm_ignore_fumble", lang, name=name, cost=cost, luck=luck, after=after)
    elif p.kind == "halve_sanity":
        if p.halved:
            parts = [render("pp_confirm_halve", lang, name=name, loss=p.sanity_loss, cost=p.halve_cost,
                            half=p.sanity_half)]
        elif not p.halve_allowed:
            parts = [render("pp_confirm_halve_off", lang, name=name, loss=p.sanity_loss)]
        else:           # the player chose the Resilient talent alone
            parts = [render("pp_confirm_resilient_only", lang, name=name, loss=p.sanity_loss)]
        if p.resilient_points:
            parts.append(render("pp_confirm_resilient", lang, points=p.resilient_points, before=p.sanity_half,
                                after=p.sanity_loss_after))
        who = render("pp_san_keeper" if p.campaign_name else "pp_san_self", lang)
        parts.append(render("pp_confirm_sanity_total", lang, luck=luck, cost=cost, after=after, loss=p.sanity_loss,
                            final=p.sanity_loss_after, who=who))
        body = "\n".join(parts)
    elif p.kind == "stay_conscious":
        body = render("pp_confirm_conscious", lang, name=name, round=p.round_number, cost=cost,
                      seq=", ".join(str(c) for c in p.round_costs), luck=luck, after=after)
    elif p.kind == "talent_spend":
        key = p.talent_key or ""
        body = render("pp_confirm_talent", data_lang(lang), talent=talent_display(key), name=name,
                      summary=talent_summary(key), luck=luck, cost=cost, after=after)
    else:  # pragma: no cover - programming error
        raise ValueError(p.kind)
    scope = (render("pp_scope_campaign", lang, campaign=p.campaign_name) if p.campaign_name
             else render("pp_scope_personal", lang))
    # DX5: in a campaign the outcome follows the roll visibility in force when Confirm is pressed (DX1),
    # so the footer is true whichever way it stands; outside a campaign the result is always posted.
    footer = "pp_confirm_footer_campaign" if p.campaign_id is not None else "pp_confirm_footer"
    return "\n".join([body, scope, render(footer, lang)])


# --- outcomes (numbers from the service result) ----------------------------------------------------

def outcome_text(res, lang: str, campaign_name: Optional[str] = None) -> str:
    """Public text for a PulpActionResult of the six Luck actions."""
    k = res.kind
    common = dict(name=res.investigator_name, before=res.luck_before, cost=res.luck_cost, after=res.luck_after)
    if k == "scratch":
        text = render("pp_done_scratch", lang, die=res.dice[0] if res.dice else "-", hp_before=res.hp_before,
                      heal=res.heal, hp_after=res.hp_after, max=res.hp_max, **common)
    elif k == "avoid_death":
        text = render("pp_done_avoid_death", lang, die=res.dice[0] if res.dice else "-",
                      bonus=R.AVOID_DEATH_HEAL_BONUS, hp_before=res.hp_before, heal=res.heal, hp_after=res.hp_after,
                      max=res.hp_max, **common)
    elif k == "ignore_fumble":
        text = render("pp_done_ignore_fumble", lang, **common)
    elif k == "halve_sanity":
        lines = [render("pp_done_sanity", lang, loss=res.sanity_loss, final=res.sanity_loss_after, **common)]
        if res.halved:
            half = res.sanity_loss_after + res.resilient_points
            lines.append(render("pp_done_sanity_halved", lang, loss=res.sanity_loss, half=half,
                                cost=res.luck_cost - res.resilient_points))
        if res.resilient_points:
            lines.append(render("pp_done_sanity_resilient", lang, points=res.resilient_points))
        lines.append(render("pp_san_keeper" if campaign_name else "pp_san_self", lang))
        text = "\n".join(lines)
    elif k == "stay_conscious":
        text = render("pp_done_conscious", lang, round=res.round_number, **common)
    elif k == "talent_spend":
        text = render("pp_done_talent", data_lang(lang), talent=talent_display(res.talent_key or ""), **common)
    else:  # pragma: no cover - programming error
        raise ValueError(k)
    if campaign_name:
        text += "\n" + render("pp_campaign_tag", lang, campaign=campaign_name)
    return text


# --- Luck recovery (2.9) -----------------------------------------------------------------------------

def _recovery_formula(res) -> str:
    return "2D10+10" if res.recovery_beat_luck else "1D10+5"


def recovery_text(res, lang: str) -> str:
    """One hero's Luck recovery: the 1D100, the comparison, the dice and the total."""
    flat = 10 if res.recovery_beat_luck else 5
    verdict = render("pp_recover_higher" if res.recovery_beat_luck else "pp_recover_not_higher", lang)
    lines = [render("pp_recover_line", lang, name=res.investigator_name, roll=res.recovery_roll,
                    luck=res.luck_before, verdict=verdict, formula=_recovery_formula(res),
                    dice=" + ".join(str(d) for d in res.recovery_dice), flat=flat)]
    if res.lucky_die is not None:
        lines.append(render("pp_recover_lucky", lang, die=res.lucky_die))
    if res.luck_after < res.luck_before + res.luck_gain:
        lines.append(render("pp_recover_capped", lang, before=res.luck_before, gain=res.luck_gain,
                            sum=res.luck_before + res.luck_gain, after=res.luck_after, max=R.LUCK_MAX))
    else:
        lines.append(render("pp_recover_total", lang, before=res.luck_before, gain=res.luck_gain,
                            after=res.luck_after))
    return "\n".join(lines)


def recovery_table(recovery, campaign_name: str, lang: str) -> str:
    """The Keeper's table for a CampaignRecovery: one row per hero. Each row's dice show every term of
    its formula, the flat part and the Lucky die included, so they add up to the gain (CX5). The table
    has no length limit of its own: it is sent through ``split_message`` (CX9)."""
    lines = [render("pp_recover_table_title", lang, campaign=campaign_name)]
    for r in recovery.results:
        terms = [str(d) for d in r.recovery_dice] + [str(10 if r.recovery_beat_luck else 5)]
        formula = {code: _recovery_formula(r) for code in ("en", "zh")}
        if r.lucky_die is not None:
            terms.append(str(r.lucky_die))
            formula = {code: f"{formula[code]} + {render('pp_recover_lucky_term', code)}" for code in ("en", "zh")}
        lines.append("• " + render("pp_recover_row", lang, name=r.investigator_name, roll=r.recovery_roll,
                                   luck=r.luck_before, formula=formula, dice=" + ".join(terms), gain=r.luck_gain,
                                   before=r.luck_before, after=r.luck_after))
    if not recovery.results:
        lines.append(render("pp_recover_none", lang))
    if recovery.skipped:
        lines.append(render("pp_recover_skipped", lang, n=len(recovery.skipped)))
    return "\n".join(lines)


# --- wounds (2.16) and healing (2.15) ----------------------------------------------------------------

def wound_text(name: str, w, campaign_name: Optional[str], lang: str) -> str:
    lines = [render("pp_wound_head", lang, name=name, hp=w.hp_before, max=w.max_hp, damage=w.damage,
                    after=w.hp_after),
             render(f"pp_wound_{w.outcome}", lang, max=w.max_hp),
             render("pp_wound_rule", lang),
             render("pp_wound_note_campaign" if campaign_name else "pp_wound_note_personal", lang)]
    return "\n".join(lines)


def heal_text(res, lang: str) -> str:
    """A healing result (``PulpService.heal``): the dice or the day's amount, the arithmetic up to the
    maximum, and whether the sheet changed or the Keeper applies it. Numbers from the result only."""
    name, amount, hp, hp_max, new_hp = res.investigator_name, res.heal_amount, res.hp_before, res.hp_max, res.hp_after
    if res.heal_kind == "natural":
        base = amount - (1 if res.medicine_success else 0)
        parts = render("pp_heal_quick", lang) if res.quick_healer else ""
        if res.medicine_success:
            parts += render("pp_heal_med", lang)
        lines = [render("pp_heal_natural", lang, name=name, base=base, parts=parts, amount=amount)]
    else:
        how = (render("pp_heal_dice", lang, die=res.dice[0], amount=amount) if res.dice
               else render("pp_heal_extreme", lang, amount=amount))
        lines = [render(f"pp_heal_{res.heal_kind}", lang, name=name, how=how)]
    if hp + amount > hp_max:
        lines.append(render("pp_heal_hp_capped", lang, hp=hp, amount=amount, sum=hp + amount, max=hp_max,
                            new=new_hp))
    else:
        lines.append(render("pp_heal_hp", lang, hp=hp, amount=amount, new=new_hp, max=hp_max))
    # CX2: the Keeper adds what the hero actually gains (capped at the maximum), not the rolled amount
    lines.append(render("pp_heal_applied", lang) if res.applied else render("pp_heal_keeper", lang, amount=res.heal))
    return "\n".join(lines)


# --- roll tables (3.1-3.3, 4.3) and random talents (1.8) ----------------------------------------------

def table_text(tr, lang: str) -> str:
    table = data.tables()[tr.table_key]
    text = render("pp_table_line", data_lang(lang), table=table.name, die=tr.die, roll=tr.roll, entry=tr.entry.name,
                  summary=tr.entry.summary)
    if tr.table_key == "insane_talents":
        text += "\n" + render("pp_table_insane_hint", lang)
    return text


def random_talents_text(rolled, lang: str, wanted: Optional[int] = None) -> str:
    """The rolled talents; when fewer than ``wanted`` came back (the hero holds the rest, CX14), says so."""
    order = {int(t["d4"]): t["name"] for t in data._raw("talents.json")["tables"]}
    lines = [render("pp_table_random_title", lang)]
    for r in rolled:
        lines.append("• " + render("pp_table_random_line", data_lang(lang), t=r.table_roll,
                                   table=order.get(r.table_roll, "?"), e=r.entry_roll, talent=talent_display(r.key),
                                   summary=talent_summary(r.key)))
    if wanted is not None and len(rolled) < wanted:
        lines.append(render("pp_table_random_fewer", lang, n=len(rolled), wanted=wanted))
    return "\n".join(lines)


# --- talents on the sheet (1.8, 2.19, 3.3) -------------------------------------------------------------

def talents_text(inv: Investigator, lang: str) -> str:
    lines = [render("pp_talents_title", lang, name=inv.name)]
    if not inv.talents:
        lines.append(render("pp_talents_none", lang))
    line_lang = data_lang(lang)
    for k in inv.talents:
        kind = talent_kind(k)
        line = "• " + render("pp_talent_line", line_lang, talent=talent_display(k),
                             kind=render(f"pp_talent_kind_{kind}", line_lang), summary=talent_summary(k))
        t = data.talent(k)
        if t is not None and _fixed_cost(t) is not None:
            line += render("pp_talent_cost", line_lang, cost=t.luck_cost)
        lines.append(line)
    return "\n".join(lines)


def talent_change_text(change, lang: str, names: Optional[NamesByLang] = None) -> str:
    code = "pp_talent_added" if change.added else "pp_talent_removed"
    lines = [render(code, data_lang(lang), talent=talent_display(change.talent_key),
                    kind=render(f"pp_talent_kind_{change.kind}", data_lang(lang)), name=change.investigator.name)]
    for skill, before, after in change.skill_changes:
        lines.append("• " + render("pp_talent_skill_change", lang, names, skill=skill, before=before, after=after))
    return "\n".join(lines)


# --- campaign rules, Keeper detail ------------------------------------------------------------------

def rules_pulp_summary(rules: CampaignRules, lang: str) -> str:
    """The Pulp settings of a rule profile ('' for a standard 7e profile)."""
    if rules.ruleset != PULP:
        return ""
    on, off = render("rules_on", lang), render("rules_off", lang)
    cap = str(rules.luck_cap) if rules.luck_cap else render("pp_rules_no_cap", lang)
    fumble = (render("pp_rules_luck_cost", lang, n=rules.pulp_fumble_cost) if rules.pulp_fumble_cost
              else render("pp_rules_not_allowed", lang))
    return render("pp_rules_pulp", lang, cap=cap, talents=rules.pulp_talents,
                  avoid=on if rules.pulp_avoid_death else off, halve=on if rules.pulp_halve_san else off,
                  fumble=fumble)


def keeper_pulp_field(inv: Investigator, lang: str, limit: int = FIELD_LIMIT) -> Optional[Tuple[str, str]]:
    """Keeper Console detail: a Pulp hero's archetype and talents (None for standard 7e). DX6: the lines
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
    """DX2: what a Pulp Luck event's campaign history line adds for the Keeper, from the stored
    ``pulp_events.detail_json`` the event refers to: the Sanity loss asked and resulting (halved,
    Resilient points), the dice and hit points healed, the round stayed conscious, the talent used, the
    recovery roll and gain. '' when there is nothing to add (ignoring a fumble says so already)."""
    if not detail:
        return ""
    try:
        d = json.loads(detail)
    except ValueError:
        return ""
    k = kind[len("pulp_"):] if kind.startswith("pulp_") else kind
    dice = d.get("dice") or []
    if k == "scratch":
        return render("ev_pulp_detail_scratch", lang, die=dice[0] if dice else "-", heal=d.get("heal", 0))
    if k == "avoid_death":
        return render("ev_pulp_detail_avoid_death", lang, die=dice[0] if dice else "-",
                      bonus=R.AVOID_DEATH_HEAL_BONUS, heal=d.get("heal", 0))
    if k == "halve_sanity":
        text = render("ev_pulp_detail_halve_sanity", lang, loss=d.get("sanity_loss"), final=d.get("sanity_loss_after"))
        extras = ([render("ev_pulp_detail_halved", lang)] if d.get("halved") else []) + (
            [render("ev_pulp_detail_resilient", lang, points=d["resilient_points"])] if d.get("resilient_points") else [])
        return text + (f" ({', '.join(extras)})" if extras else "")
    if k == "stay_conscious":
        return render("ev_pulp_detail_stay_conscious", lang, round=d.get("round_number"))
    if k == "talent_spend":
        return talent_display(d.get("talent_key") or "")
    if k == "recover_luck":
        return render("ev_pulp_detail_recover_luck", lang, roll=d.get("recovery_roll"), gain=d.get("luck_gain", 0))
    return ""


# --- reference (own words; docs/PULP.md "ref" items) ---------------------------------------------------

def reference_text(topic: str, lang: str) -> str:
    title = render("pp_ref_title", lang, topic=render(f"pp_reftopic_{topic}", lang))
    return title + "\n" + render(f"pp_ref_{topic}", lang)


__all__ = [
    "EMBED_LIMIT", "MESSAGE_LIMIT", "REFERENCE_TOPICS", "TABLES", "TALENT_KINDS", "check_talent_lines", "data_lang",
    "split_message", "check_talents", "confirm_text",
    "FIELD_LIMIT", "heal_text", "keeper_pulp_field", "luck_cost_talents", "luck_prompt_lines", "needs_pulp_text",
    "outcome_text", "pulp_event_detail",
    "random_talents_text", "recovery_table", "recovery_text", "reference_text", "rules_pulp_summary",
    "ruleset_name", "table_text", "talent_change_text", "talent_display", "talent_kind", "talent_summary",
    "talents_text", "wound_text",
]
