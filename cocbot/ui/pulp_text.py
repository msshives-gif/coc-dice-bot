"""Text for Pulp Cthulhu at the table: /check talent dice, Luck spends, recovery, wounds,
healing, roll tables, talents and the own-words reference (no Discord dependency).

Outcome texts show only numbers the service returned. The confirmation previews use the pure
rule functions in cocbot.pulp.rules and the rule profile in force, and raise the service's
own refusal messages early; PulpService re-checks everything when the player confirms, so
a preview can never change what is charged. Rules basis: docs/PULP.md (items cited).
"""
from __future__ import annotations

from typing import List, Optional, Sequence, Tuple

from cocbot.campaigns.rules import CampaignRules
from cocbot.characters.models import Investigator
from cocbot.characters.service import InvalidState, ValidationError
from cocbot.i18n import Msg, NamesByLang, render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP

# /pulp table choices (3.1-3.3, 4.3, 1.8) and /pulp reference topics (items marked "ref").
TABLES = ("bout_real_time", "bout_summary", "insane_talents", "failed_casting", "random_talents")
REFERENCE_TOPICS = ("luck", "healing", "dying", "combat", "psychic", "casting", "dual_wielding", "mooks", "cash",
                    "sanity")
TALENT_KINDS = ("pulp", "insane")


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
        lines.append(render("pp_check_bonus", lang, talents=", ".join(talent_display(k) for k in applied)))
        if capped_at is not None:
            lines.append(render("pp_check_bonus_capped", lang, max=capped_at))
    for k in reminders:
        lines.append(render("pp_check_reminder", lang, talent=talent_display(k), summary=talent_summary(k)))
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


def _need(luck: int, cost: int) -> None:
    if luck < cost:
        raise InvalidState(Msg("pulp_luck_short", need=cost, have=luck))


def _hp(inv: Investigator) -> Tuple[int, int]:
    hp, hp_max = inv.hp, inv.derived().hp_max
    if hp is None or hp_max is None:
        raise InvalidState(Msg("pulp_hp_unknown"))
    return int(hp), int(hp_max)


# --- confirmations (2.2-2.6, talents 1.8) ----------------------------------------------------------

def confirm_text(kind: str, inv: Investigator, rules: CampaignRules, campaign_name: Optional[str], lang: str, *,
                 loss: int = 0, resilient: int = 0, round_number: int = 0, talent_key: str = "") -> str:
    """The confirmation for one Luck action, with its arithmetic. Raises the service's refusal
    (a CharacterError carrying a Msg) when the action cannot be taken; mirrors the plans in
    PulpService, which decides again on confirm."""
    if inv.luck is None:
        raise InvalidState(Msg("pulp_luck_unknown"))
    luck, name = int(inv.luck), inv.name
    if kind == "scratch":
        cost = R.SCRATCH_COST
        hp, hp_max = _hp(inv)
        if hp >= hp_max:                          # service FX7: nothing to heal
            raise InvalidState(Msg("pulp_scratch_full", hp=hp))
        _need(luck, cost)
        body = render("pp_confirm_scratch", lang, name=name, cost=cost, luck=luck, after=luck - cost, hp=hp,
                      max=hp_max)
    elif kind == "avoid_death":
        if not rules.pulp_avoid_death:
            raise InvalidState(Msg("pulp_avoid_death_off"))
        if not R.avoid_death_eligible(luck):
            raise InvalidState(Msg("pulp_avoid_death_min", min=R.AVOID_DEATH_MIN, have=luck))
        hp, hp_max = _hp(inv)
        body = render("pp_confirm_avoid_death", lang, name=name, luck=luck, hp=hp, max=hp_max,
                      min=R.AVOID_DEATH_MIN)
    elif kind == "ignore_fumble":
        cost = rules.pulp_fumble_cost if campaign_name else R.FUMBLE_COST
        if not cost:
            raise InvalidState(Msg("pulp_fumble_off"))
        _need(luck, cost)
        body = render("pp_confirm_ignore_fumble", lang, name=name, cost=cost, luck=luck, after=luck - cost)
    elif kind == "halve_sanity":
        if loss < 1:
            raise ValidationError(Msg("pulp_number_invalid", field="Sanity loss"))
        halved = bool(rules.pulp_halve_san)
        if not halved and not resilient:
            raise InvalidState(Msg("pulp_halve_off"))
        parts = []
        if halved:
            cost, now = R.halve_sanity_loss(loss)
            parts.append(render("pp_confirm_halve", lang, name=name, loss=loss, cost=cost, half=now))
        else:
            cost, now = 0, loss
            parts.append(render("pp_confirm_halve_off", lang, name=name, loss=loss))
        if resilient:
            if "resilient" not in inv.talents:
                raise InvalidState(Msg("pulp_no_resilient"))
            if resilient > now:
                raise ValidationError(Msg("pulp_resilient_range", max=now))
            extra, after_res = R.resilient(now, resilient)
            parts.append(render("pp_confirm_resilient", lang, points=resilient, before=now, after=after_res))
            cost, now = cost + extra, after_res
        _need(luck, cost)
        who = render("pp_san_keeper" if campaign_name else "pp_san_self", lang)
        parts.append(render("pp_confirm_sanity_total", lang, luck=luck, cost=cost, after=luck - cost, loss=loss,
                            final=now, who=who))
        body = "\n".join(parts)
    elif kind == "stay_conscious":
        if round_number < 1:
            raise ValidationError(Msg("pulp_number_invalid", field="Round"))
        cost = R.stay_conscious_cost(round_number)
        _need(luck, cost)
        seq = ", ".join(str(R.stay_conscious_cost(n)) for n in range(1, max(round_number, 3) + 1))
        body = render("pp_confirm_conscious", lang, name=name, round=round_number, cost=cost, seq=seq, luck=luck,
                      after=luck - cost)
    elif kind == "talent_spend":
        t = data.talent(talent_key)
        if t is None or talent_key not in inv.talents:
            raise InvalidState(Msg("talent_not_held", key=t.name if t else talent_key))
        cost = _fixed_cost(t)
        if cost is None:
            raise InvalidState(Msg("pulp_talent_no_cost", key=t.name))
        _need(luck, cost)
        body = render("pp_confirm_talent", lang, talent=t.name, name=name, summary=t.summary, luck=luck,
                      cost=cost, after=luck - cost)
    else:  # pragma: no cover - programming error
        raise ValueError(kind)
    scope = (render("pp_scope_campaign", lang, campaign=campaign_name) if campaign_name
             else render("pp_scope_personal", lang))
    return "\n".join([body, scope, render("pp_confirm_footer", lang)])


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
        text = render("pp_done_talent", lang, talent=talent_display(res.talent_key or ""), **common)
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
    """The Keeper's table for a CampaignRecovery: one row per hero."""
    lines = [render("pp_recover_table_title", lang, campaign=campaign_name)]
    for r in recovery.results:
        lucky = f" + {r.lucky_die}" if r.lucky_die is not None else ""
        dice = " + ".join(str(d) for d in r.recovery_dice) + lucky
        lines.append("• " + render("pp_recover_row", lang, name=r.investigator_name, roll=r.recovery_roll,
                                   luck=r.luck_before, formula=_recovery_formula(r), dice=dice, gain=r.luck_gain,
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


def heal_text(name: str, h, hp: int, hp_max: int, new_hp: int, applied: bool, lang: str, *,
              quick_healer: bool = False, medicine_success: bool = False) -> str:
    if h.kind == "natural":
        base = R.QUICK_HEALER_PER_DAY if quick_healer else R.NATURAL_PER_DAY
        parts = render("pp_heal_quick", lang) if quick_healer else ""
        if medicine_success:
            parts += render("pp_heal_med", lang)
        lines = [render("pp_heal_natural", lang, name=name, base=base, parts=parts, amount=h.amount)]
    else:
        how = (render("pp_heal_dice", lang, die=h.dice[0], amount=h.amount) if h.dice
               else render("pp_heal_extreme", lang, amount=h.amount))
        lines = [render(f"pp_heal_{h.kind}", lang, name=name, how=how)]
    if hp + h.amount > hp_max:
        lines.append(render("pp_heal_hp_capped", lang, hp=hp, amount=h.amount, sum=hp + h.amount, max=hp_max,
                            new=new_hp))
    else:
        lines.append(render("pp_heal_hp", lang, hp=hp, amount=h.amount, new=new_hp, max=hp_max))
    lines.append(render("pp_heal_applied", lang) if applied else render("pp_heal_keeper", lang, amount=h.amount))
    return "\n".join(lines)


# --- roll tables (3.1-3.3, 4.3) and random talents (1.8) ----------------------------------------------

def table_text(tr, lang: str) -> str:
    table = data.tables()[tr.table_key]
    text = render("pp_table_line", lang, table=table.name, die=tr.die, roll=tr.roll, entry=tr.entry.name,
                  summary=tr.entry.summary)
    if tr.table_key == "insane_talents":
        text += "\n" + render("pp_table_insane_hint", lang)
    return text


def random_talents_text(rolled, lang: str) -> str:
    order = {int(t["d4"]): t["name"] for t in data._raw("talents.json")["tables"]}
    lines = [render("pp_table_random_title", lang)]
    for r in rolled:
        lines.append("• " + render("pp_table_random_line", lang, t=r.table_roll, table=order.get(r.table_roll, "?"),
                                   e=r.entry_roll, talent=talent_display(r.key), summary=talent_summary(r.key)))
    return "\n".join(lines)


# --- talents on the sheet (1.8, 2.19, 3.3) -------------------------------------------------------------

def talents_text(inv: Investigator, lang: str) -> str:
    lines = [render("pp_talents_title", lang, name=inv.name)]
    if not inv.talents:
        lines.append(render("pp_talents_none", lang))
    for k in inv.talents:
        kind = talent_kind(k)
        line = "• " + render("pp_talent_line", lang, talent=talent_display(k),
                             kind=render(f"pp_talent_kind_{kind}", lang), summary=talent_summary(k))
        t = data.talent(k)
        if t is not None and _fixed_cost(t) is not None:
            line += render("pp_talent_cost", lang, cost=t.luck_cost)
        lines.append(line)
    return "\n".join(lines)


def talent_change_text(change, lang: str, names: Optional[NamesByLang] = None) -> str:
    code = "pp_talent_added" if change.added else "pp_talent_removed"
    lines = [render(code, lang, talent=talent_display(change.talent_key),
                    kind=render(f"pp_talent_kind_{change.kind}", lang), name=change.investigator.name)]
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


def keeper_pulp_field(inv: Investigator, lang: str) -> Optional[Tuple[str, str]]:
    """Keeper Console detail: a Pulp hero's archetype and talents (None for standard 7e)."""
    if not inv.is_pulp:
        return None
    arch = data.archetype(inv.archetype_key) if inv.archetype_key else None
    lines = [render("pp_kp_archetype", lang, archetype=arch.name, core=inv.core_characteristic or "-") if arch
             else render("pp_kp_no_archetype", lang)]
    talents = ", ".join(talent_display(k) for k in inv.talents) or render("kp_none", lang)
    lines.append(render("pp_kp_talents", lang, talents=talents))
    return render("pp_kp_detail_pulp", lang), "\n".join(lines)


# --- reference (own words; docs/PULP.md "ref" items) ---------------------------------------------------

def reference_text(topic: str, lang: str) -> str:
    title = render("pp_ref_title", lang, topic=render(f"pp_reftopic_{topic}", lang))
    return title + "\n" + render(f"pp_ref_{topic}", lang)


__all__ = [
    "REFERENCE_TOPICS", "TABLES", "TALENT_KINDS", "check_talent_lines", "check_talents", "confirm_text",
    "heal_text", "keeper_pulp_field", "luck_cost_talents", "luck_prompt_lines", "needs_pulp_text", "outcome_text",
    "random_talents_text", "recovery_table", "recovery_text", "reference_text", "rules_pulp_summary",
    "ruleset_name", "table_text", "talent_change_text", "talent_display", "talent_kind", "talent_summary",
    "talents_text", "wound_text",
]
