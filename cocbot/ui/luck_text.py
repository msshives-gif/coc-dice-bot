"""Luck prompts, spending confirmations, outcomes and recovery reports.

Outcome texts show only numbers the service returned. Confirmations show the plan returned by
PulpService.preview (the action's own terms, nothing written); PulpService decides again when
the player confirms, and refuses when the hero, campaign, Luck or cost differ from what the
confirmation showed. Rules basis: docs/PULP.md (items cited).
"""
from __future__ import annotations

from typing import List, Optional, Sequence

from cocbot.characters.models import Investigator
from engine.text.i18n import localize, render, timestamp
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP
from engine.text.post_text import data_lang
from cocbot.ui.talent_text import keeper_applies, manual_part_lines, moment_lines, tag, talent_display
from cocbot.ui.wound_text import state_lines

EMBED_LIMIT = 4000             # embed description as the Pulp prompts use it


# --- Luck on a roll (2.8, 2.20) --------------------------------------------------------------------

def luck_prompt_lines(roll, lang: str) -> List[str]:
    """Extra lines for the Spend Luck prompt: the improvement rule (both rulesets, Keeper Rulebook
    p. 99 and Pulp Cthulhu p. 62) and the per-roll cap."""
    lines: List[str] = []
    if roll.subject_kind == "skill" or getattr(getattr(roll, "combined", None), "kind", None) == "skill":
        lines.append(render("pp_luck_no_check" if roll.rules.ruleset == PULP else "tr3_luck_no_check", lang))
    if roll.rules.luck_cap:
        lines.append(render("pp_luck_cap", lang, cap=roll.rules.luck_cap))
    return lines


# --- refusals ---------------------------------------------------------------------------------------

def needs_pulp_text(inv: Investigator, campaign_name: Optional[str], lang: str) -> str:
    if campaign_name:
        return render("pp_needs_pulp_campaign", lang, campaign=campaign_name)
    return render("pp_needs_pulp_hero", lang, name=inv.name)


# --- confirmations (2.2-2.6, talents 1.8) ----------------------------------------------------------

def confirm_text(p, lang: str, talents: Sequence[str] = (), manual: bool = True) -> str:
    """The confirmation for one Luck action, with its arithmetic, from ``PulpService.preview`` (a
    PulpPreview: the plan the action would execute, computed by the action's own terms). The
    service raised any refusal before this point and decides again on Confirm. ``talents``: the hero's held talents,
    whose manual parts at the sanity_loss moment follow a Sanity confirmation (Hardened). manual=False:
    a talent's payment whose manual part the caller does itself (Tough Guy paid on the hit's own post)
    names no step for the player."""
    campaign = keeper_applies(context=p.campaign_name)       # set only for a participant's action
    name, luck, cost, after = p.investigator_name, p.luck, p.cost, p.luck_after
    if p.kind == "scratch":
        body = render("pp_confirm_scratch", lang, name=name, cost=cost, luck=luck, after=after, hp=p.hp,
                      max=p.hp_max)
    elif p.kind == "avoid_death":
        body = render("pp_confirm_avoid_death", lang, name=name, luck=luck, hp=p.hp, max=p.hp_max, min=p.luck_min)
        held = getattr(p, "held_states", None)          # Luck for nothing, said plainly
        if held is not None and "dying" not in held and "dead" not in held:
            body = render("s1_avoid_not_dying", lang, name=name) + "\n" + body
    elif p.kind == "ignore_fumble":
        body = render("pp_confirm_ignore_fumble", lang, name=name, cost=cost, luck=luck, after=after)
    elif p.kind == "halve_sanity":
        if p.halved:
            parts = [render("pp_confirm_halve", lang, name=name, loss=p.sanity_loss, cost=p.halve_cost,
                            half=p.sanity_half)]
        elif p.hardened_half is not None:
            parts = [render("b16n_hardened_halved", lang, name=name, rolled=p.sanity_loss, loss=p.hardened_half)]
        elif not p.halve_allowed:
            parts = [render("pp_confirm_halve_off", lang, tag=tag("auto"), name=name, loss=p.sanity_loss)]
        else:           # the player chose the Resilient talent alone
            parts = [render("pp_confirm_resilient_only", lang, tag=tag("auto"), name=name, loss=p.sanity_loss)]
        if p.resilient_points:
            parts.append(render("pp_confirm_resilient", lang, tag=tag("auto"), points=p.resilient_points,
                                before=p.sanity_half, after=p.sanity_loss_after))
        # SAN rises only when the loss was taken already (the Keeper's "Sanity loss" button)
        restores = p.san_before is not None and p.san_after is not None and p.san_after > p.san_before
        who = render("rs3_san_back" if restores else "pp_san_bot", lang, tag=tag("auto"), old=p.san_before,
                     new=p.san_after)
        parts.append(render("pp_confirm_sanity_total", lang, luck=luck, cost=cost, after=after, loss=p.sanity_loss,
                            final=p.sanity_loss_after, who=who))
        parts += moment_lines(talents, "sanity_loss", lang, campaign)
        body = "\n".join(parts)
    elif p.kind == "stay_conscious":
        body = render("pp_confirm_conscious", lang, name=name, round=p.round_number, cost=cost,
                      seq=", ".join(str(c) for c in p.round_costs), luck=luck, after=after)
    elif p.kind == "talent_spend":
        key = p.talent_key or ""
        lines = [render("pp_confirm_talent", data_lang(lang), tag=tag("auto"), talent=talent_display(key), name=name,
                        luck=luck, cost=cost, after=after)]
        if getattr(p, "talent_roll", None) is not None:      # Heavy Hitter names the attack it goes to
            lines.append(render("fx13c_hh_for", lang, id=p.talent_shown, subject=p.talent_roll_subject or "?",
                                natural=f"{int(p.talent_roll_natural or 0):02d}"))
        rest = talent_luck_lines(key, lang, campaign) if manual and not getattr(p, "talent_roll", None) else []
        if rest:
            lines += [render("pp_confirm_talent_yours", lang)] + rest
        body = "\n".join(lines)
    else:  # pragma: no cover - programming error
        raise ValueError(p.kind)
    warned = [localize(w, lang) for w in getattr(p, "warnings", ())]      # first, as Avoid death's
    if warned:
        body = "\n".join(warned + [body])
    scope = (render("pp_scope_campaign", lang, campaign=p.campaign_name) if p.campaign_name
             else render("pp_scope_personal", lang))
    # the result is always posted in the channel, in a campaign too
    return "\n".join([body, scope, render("pp_confirm_footer", lang)])


def talent_luck_lines(key: str, lang: str, campaign: bool = False) -> List[str]:
    """What stays with the player after a talent's Luck is paid: one manual line per manual part
    at the talent_luck moment (no "costs Luck" note: this is the payment)."""
    return [line for p in R.talent_parts(key) if p.mode == "manual" and "talent_luck" in p.on
            for line in manual_part_lines(key, p, lang, luck_note=False, campaign=campaign)]


# --- outcomes (numbers from the service result) ----------------------------------------------------

def outcome_text(res, lang: str, campaign_name: Optional[str] = None, talents: Sequence[str] = (),
                 insanity_line: bool = True, manual: bool = True, *, archive=False) -> str:
    """Public text for a PulpActionResult of the six Luck actions; a Sanity receipt ends with the held talents'
    manual parts at the sanity_loss moment (Hardened)."""
    k = res.kind
    common = dict(name=res.investigator_name, before=res.luck_before, cost=res.luck_cost, after=res.luck_after)
    if k == "scratch":
        text = render("pp_done_scratch" if archive else "con1d_scratch", lang, die=res.dice[0] if res.dice else "-", hp_before=res.hp_before,
                      heal=res.heal, hp_after=res.hp_after, max=res.hp_max, **common)
    elif k == "avoid_death":
        text = render("pp_done_avoid_death" if archive else "con1d_avoid_death", lang, die=res.dice[0] if res.dice else "-",
                      bonus=R.AVOID_DEATH_HEAL_BONUS, hp_before=res.hp_before, heal=res.heal, hp_after=res.hp_after,
                      max=res.hp_max, **common)
    elif k == "ignore_fumble":
        text = render("pp_done_ignore_fumble" if archive else "con1d_ignore_fumble", lang, **common)
    elif k == "halve_sanity":
        lines = [render("pp_done_sanity" if archive else "con1d_sanity", lang, loss=res.sanity_loss, final=res.sanity_loss_after, **common)]
        if res.hardened_half is not None:
            lines.append(render("b16n_hardened_halved", lang, name=res.investigator_name, rolled=res.sanity_loss,
                                loss=res.hardened_half))
        if res.halved:
            half = res.sanity_loss_after + res.resilient_points
            lines.append(render("pp_done_sanity_halved", lang, loss=res.sanity_loss, half=half,
                                cost=res.luck_cost - res.resilient_points))
        if res.resilient_points:
            lines.append(render("pp_done_sanity_resilient", lang, tag=tag("auto"), points=res.resilient_points))
        if res.san_before is not None and res.san_after is not None:     # the bot applied the loss
            if archive:
                lines.append(render("pp_san_bot", lang, tag=tag("auto"), old=res.san_before, new=res.san_after))
            from cocbot.ui.quick_adjust_text import SANITY_REMINDER_LOSS
            if res.san_before - res.san_after >= SANITY_REMINDER_LOSS and insanity_line:   # not with Roll INT
                lines.append(render("qa_san_insanity", lang, loss=res.san_before - res.san_after))
        lines += moment_lines(talents, "sanity_loss", lang, keeper_applies(context=campaign_name))
        text = "\n".join(lines)
    elif k == "stay_conscious":
        text = render("pp_done_conscious" if archive else "con1d_conscious", lang, round=res.round_number, **common)
        # (p. 61): what the round bought, and who puts the mark back
        if getattr(res, "campaign_id", None) is None:
            text += "\n" + render("sw_w_conscious_personal", lang, name=res.investigator_name)
        elif getattr(res, "states", ()):
            text += "\n" + render("sw_w_conscious_lifted", lang, name=res.investigator_name)
        else:
            text += "\n" + render("sw_w_conscious_kept", lang, name=res.investigator_name)
    elif k == "talent_spend":
        key = res.talent_key or ""
        done = [render("pp_done_talent" if archive else "con1d_spend", data_lang(lang), tag=tag("auto"), talent=talent_display(key), **common)]
        if getattr(res, "talent_roll", None) is not None:    # the attack the payment went to
            done.append(render("fx13c_hh_done_for", lang, id=res.talent_shown))
        text = "\n".join(done + (talent_luck_lines(key, lang, keeper_applies(context=campaign_name))
                                  if manual and not getattr(res, "talent_roll", None) else []))       # as confirm_text's manual
    else:  # pragma: no cover - programming error
        raise ValueError(k)
    text += state_lines(getattr(res, "states", ()), lang)       # e.g. Avoiding Certain Death ends Dying
    if campaign_name:
        text += "\n" + render("pp_campaign_tag", lang, campaign=campaign_name)
    return text


# --- Luck recovery (2.9) -----------------------------------------------------------------------------

def _recovery_formula(res) -> str:
    return "2D10+10" if res.recovery_beat_luck else "1D10+5"


def recovery_text(res, lang: str) -> str:
    """One hero's Luck recovery: the 1D100, the comparison, the dice and the total (the standard 7e roll
    when the result says so)."""
    if getattr(res, "recovery_rule", None) == "coc7e":
        if not res.recovery_beat_luck:
            return render("lk_recover_line_none", lang, name=res.investigator_name, roll=res.recovery_roll,
                          luck=res.luck_before)
        lines = [render("lk_recover_line_gain", lang, name=res.investigator_name, roll=res.recovery_roll,
                        luck=res.luck_before, die=res.recovery_dice[0] if res.recovery_dice else res.luck_gain)]
        if res.luck_after < res.luck_before + res.luck_gain:
            lines.append(render("cs_s_recover_capped", lang, max=R.LUCK_MAX, real=res.luck_after - res.luck_before))
        return "\n".join(lines)
    flat = 10 if res.recovery_beat_luck else 5
    verdict = render("pp_recover_higher" if res.recovery_beat_luck else "pp_recover_not_higher", lang)
    lines = [render("pp_recover_line", lang, name=res.investigator_name, roll=res.recovery_roll,
                    luck=res.luck_before, verdict=verdict, formula=_recovery_formula(res),
                    dice=" + ".join(str(d) for d in res.recovery_dice), flat=flat)]
    if res.lucky_die is not None:
        lines.append(render("pp_recover_lucky", lang, tag=tag("auto"), sides=R.lucky_die_sides(), die=res.lucky_die))
    if getattr(res, "talents_suspended", False):        # Lucky held, not added (Amnesia)
        lines.append(render("am_lucky_off", lang, name=res.investigator_name))
    if res.luck_after < res.luck_before + res.luck_gain:
        lines.append(render("cs_s_recover_capped", lang, max=R.LUCK_MAX, real=res.luck_after - res.luck_before))
    return "\n".join(lines)


def recovery_table(recovery, campaign_name: str, lang: str, standard: bool = False, *, archive=False) -> str:
    """The Keeper's table for a CampaignRecovery: one row per hero. Each row's dice show every term of
    its formula, the flat part and the Lucky die included, so they add up to the gain. The table
    has no length limit of its own: it is sent through ``split_message``. ``standard``: the
    campaign plays standard 7e (also read from the rows), so the title and rows are the 7e roll's."""
    standard = standard or any(getattr(r, "recovery_rule", None) == "coc7e" for r in recovery.results)
    lines = [render("lk_recover_table_title" if standard else "pp_recover_table_title", lang, campaign=campaign_name)]
    sides = R.lucky_die_sides()
    for r in recovery.results:
        if getattr(r, "recovery_rule", None) == "coc7e":
            if r.recovery_beat_luck:
                row = render("lk_recover_row_gain" if archive else "con1d_lk_gain", lang, name=r.investigator_name, roll=r.recovery_roll,
                             luck=r.luck_before, die=r.recovery_dice[0] if r.recovery_dice else r.luck_gain,
                             gain=r.luck_gain, before=r.luck_before, after=r.luck_after)
                if r.luck_after < r.luck_before + r.luck_gain:      # the gain received
                    row += render("cs_s_recover_capped", lang, max=R.LUCK_MAX, real=r.luck_after - r.luck_before)
            else:
                row = render("lk_recover_row_none", lang, name=r.investigator_name, roll=r.recovery_roll,
                             luck=r.luck_before)
            lines.append("• " + row)
            continue
        terms = [str(d) for d in r.recovery_dice] + [str(10 if r.recovery_beat_luck else 5)]
        formula = _recovery_formula(r)
        if r.lucky_die is not None:
            terms.append(str(r.lucky_die))
            formula = f"{formula} + 1D{sides}"
        row = render("pp_recover_row" if archive else "con1d_pp_gain", lang, name=r.investigator_name, roll=r.recovery_roll,
                     luck=r.luck_before, formula=formula, dice=" + ".join(terms), gain=r.luck_gain,
                     before=r.luck_before, after=r.luck_after)
        if r.luck_after < r.luck_before + r.luck_gain:          # the gain received
            row += render("cs_s_recover_capped", lang, max=R.LUCK_MAX, real=r.luck_after - r.luck_before)
        lines.append("• " + row)
        if r.lucky_die is not None:     # the Lucky die on its own tagged line (the row keeps every term)
            lines.append(render("pp_recover_row_lucky", lang, tag=tag("auto"), name=r.investigator_name, sides=sides,
                                die=r.lucky_die))
        if getattr(r, "talents_suspended", False):      # Lucky held, not added (Amnesia)
            lines.append(render("am_lucky_off", lang, name=r.investigator_name))
    for name in recovery.dead:
        lines.append("• " + render("s3_rest_row_dead", lang, name=name))
    if not recovery.results and not recovery.dead:
        lines.append(render("pp_recover_none", lang))
    if recovery.skipped:
        lines.append(render("pp_recover_skipped", lang, n=len(recovery.skipped)))
    return "\n".join(lines)


def recent_recovery_text(last, lang: str, *, campaign: Optional[str] = None, name: Optional[str] = None) -> str:
    """The warning before a Luck recovery run again within twelve hours: when (Discord shows the time in the
    reader's own zone) and by whom the last one was made. ``last``: (created_at, user_id) from
    ``PulpService.last_recovery``."""
    at, who = last
    when, at_text = timestamp(at, "R"), timestamp(at)
    if campaign is not None:
        return render("lk_recent_campaign", lang, campaign=campaign, when=when, at=at_text, who=f"<@{who}>")
    return render("lk_recent_hero", lang, name=name, when=when, at=at_text, who=f"<@{who}>")
