"""Text for Pulp Cthulhu at the table: /check talent dice, Luck spends, recovery, wounds,
healing, roll tables, talents and the own-words reference (no Discord dependency).

Outcome texts show only numbers the service returned. Confirmations show the plan returned by
PulpService.preview (the action's own terms, nothing written); PulpService decides again when
the player confirms, and refuses when the hero, campaign, Luck or cost differ from what the
confirmation showed (DX1). Rules basis: docs/PULP.md (items cited).
"""
from __future__ import annotations

import json
from typing import Dict, Iterable, List, Optional, Sequence, Tuple

from cocbot.campaigns.rules import CampaignRules
from cocbot.characters.models import Investigator
from cocbot.i18n import Msg, NamesByLang, label, localize, render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.rulesets import PULP

# /pulp table choices (3.1-3.3, 4.3, 1.8) and /pulp reference topics (items marked "ref").
TABLES = ("bout_real_time", "bout_summary", "insane_talents", "failed_casting", "random_talents",
          "bout_real_time_7e", "bout_summary_7e", "phobias", "manias")      # sweep S: the 7e bouts and the lists
REFERENCE_TOPICS = ("luck", "healing", "dying", "combat", "psychic", "casting", "dual_wielding", "mooks", "cash",
                    "sanity", "firearms")
_REF_KEYS = {"firearms": ("b16d_reftopic_firearms", "b16d_ref_firearms", "b16d_ref_title")}  # batch 16 D: both rulesets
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
    """A talent's name: a pulp talent, an insane talent, or the key itself. Lane Hc: a held talent
    (characters.models.HeldTalent) with its choice made shows it ("Psychic Power: Telekinesis")."""
    t = data.talent(key)
    shown = getattr(key, "shown", None)
    if t is not None:
        return f"{t.name}: {shown}" if shown else t.name
    entry = R.insane_talents().get(key)
    return entry.name if entry is not None else key


def choice_missing(key: str, lang: str) -> str:
    """Lane Hc: " (choice not made yet)" after a held talent that asks for a choice not made, else ''."""
    t = data.talent(key)
    if t is None or not t.choice or getattr(key, "note", None) or not hasattr(key, "note"):
        return ""
    return f" ({render('hc_missing_mark', lang)})"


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


# --- the two tags and talent parts (lane T1; docs/PULP.md "Talents in play") ---------------------
# Every line that shows a talent's effect in play starts with one of two tags: the bot did this (auto) or
# yours to apply (manual). A talent with several parts shows one line per part, each with its own tag.

def tag(mode: str) -> Dict[str, str]:
    """The tag for a part's mode (auto, manual, creation) in each language, as a render parameter."""
    return {code: render(f"pp_tag_{mode}", code) for code in ("en", "zh")}


def tag_mark(mode: str) -> str:
    """The tag's emoji alone (the sheet's per-talent marks): the first word of the English tag."""
    return render(f"pp_tag_{mode}", "en").split()[0]


def held_parts(talent_keys: Iterable[str], moment: str) -> List[R.HeldPart]:
    """The parts of the held talents (pulp and insane) that matter at ``moment``, in holding order."""
    return [R.HeldPart(k, p) for k in dict.fromkeys(talent_keys) for p in R.talent_parts(k) if moment in p.on]


def _apply_text(part, lang: str) -> str:
    names = [render(f"pp_apply_{a}", lang) for a in part.apply]
    if len(names) >= 2:
        return render("pp_part_gives_choice", lang, a=names[0], b=names[1])
    return render("pp_part_gives_one", lang, a=names[0]) if names else ""


def part_luck(key: Optional[str], part) -> Optional[int]:
    """The Luck a manual part costs (lane T3, V2): its own ``luck`` (Master of Disguise's die), or, for a manual part
    of a talent with a fixed Luck cost used at the talent_luck moment, that cost (paid with ``/pulp talent_luck``)."""
    if part.luck:
        return int(part.luck)
    t = data.talent(key) if key else None
    if t is not None and part.mode == "manual" and "talent_luck" in part.on:
        return _fixed_cost(t)
    return None


def keeper_applies(*, roll=None, context=None) -> bool:
    """Lane T4, W4: the one decision for who changes a resource a manual line names. The Keeper, when the hero is a
    participant of the campaign here: for a stored roll, its Luck scope is the campaign; for a Pulp action, it
    resolved a campaign context (or reports that campaign's name, which only a participant's action does). The
    player otherwise, including a Keeper's or an outsider's personal hero rolling in a campaign channel."""
    if roll is not None:
        return getattr(roll, "luck_scope", None) == "campaign"
    return bool(context)


def part_name(key: str, part) -> str:
    """Lane T4, W3: a talent part as a player chooses it: the talent's name, and the part's short label when the
    talent has two parts to choose between ("Beady Eye (small target)")."""
    name = talent_display(key)
    label_ = getattr(part, "label", None) if part is not None else None
    return f"{name} ({label_})" if label_ else name


def who_line(part, lang: str, campaign: bool) -> str:
    """Lane T3, V7: who changes the resource a manual part's ``how`` changes: the Keeper for a hero in a campaign,
    the player outside one (as the Sanity and healing lines decide). '' for a part that changes none."""
    if not part.resource:
        return ""
    if part.resource == "san" and "check:SAN" in part.on:     # Resilient: the loss goes to the button or /pulp sanity
        return render("pp_part_who_resilient_keeper" if campaign else "pp_part_who_resilient_self", lang)
    return render("pp_part_who_keeper" if campaign else "pp_part_who_self", lang,
                  res={c: render(f"res_{part.resource}", c) for c in ("en", "zh")})


def _how(key, part, lang):
    if key == "iron_liver":
        return render("fx18z_drink", lang)
    if key == "insane_understanding":
        return render("fx18w_answered", lang)
    return render("fx18p_before", lang) if key == "insane_constitution" else part.how


def manual_detail(part, lang: str, luck_note: bool = True, on_check: bool = False, button: Optional[str] = None, *,
                  key: Optional[str] = None, campaign: bool = False, offered: Optional[str] = None,
                  can_pay: bool = True) -> str:
    """A manual part's text and what the player does: its ``how`` (and who changes the resource it changes, V7), or
    that the bot has not applied it and what it gives. On a /check message (lane T2, U5): a part with a button says
    to press it if it applies (``button="button"``); one whose button did not fit says to declare it next time
    (``button="overflow"``); a declare part names the ``/check declare:`` option and that the bot takes its Luck then.
    A part with a Luck cost says so (V2), except on the payment's own receipt (``luck_note=False``).
    Lane Tk, K1: on a /check message a part with two effects (the Keeper's choice) has no button: the line says it is
    named before the roll with ``/check declare:``.
    W5: ``can_pay=False`` (no Luck scope for the hero here) leaves out the "declare it" hint of a part that costs Luck,
    which /check would refuse."""
    if on_check and R.keeper_choice(part.apply) and not part.how:
        # lane Tk, K1: a part with two effects has no button after the roll: it is named before the roll (lane Tk2, Z5:
        # the part's text in data/pulp/talents.json says when it is picked, not who picks)
        return " ".join((part.text, render("tk_part_declare_first", lang)))
    bits = [part.text]
    if part.how:
        bits += [_how(key, part, lang), who_line(part, lang, campaign)]
    elif on_check and button == "button":
        bits += [render("pp_part_press", lang), _apply_text(part, lang)]
    else:
        bits.append(render("pp_part_not_applied", lang))
        if part.apply:
            bits.append(_apply_text(part, lang))
        if on_check and button == "overflow":
            bits.append(render("pp_part_no_room", lang))
    unpayable = on_check and bool(part.luck) and not can_pay
    if part.declare and not unpayable:
        bits.append(render("pp_part_declare_check" if on_check else "pp_part_declare", lang))
    luck = part_luck(key, part)
    if luck and luck_note and not unpayable:
        bits.append(render("pp_part_luck_declared" if on_check and part.declare else "pp_part_luck", lang, luck=luck))
    if part.no_improvement:
        bits.append(render("pp_part_no_improvement", lang))
    return " ".join(b for b in bits if b)


def manual_part_lines(key: str, part, lang: str, failed: bool = False, luck_note: bool = True, on_check: bool = False,
                      button: Optional[str] = None, campaign: bool = False, offered: Optional[str] = None,
                      can_pay: bool = True, judged: Optional[Tuple[int, str]] = None) -> List[str]:
    """A manual part's line, then its failure consequence (T3): after a failed roll it is the emphasised
    line, worded as applying if the talent was invoked and the failure stands (a Luck spend may still
    turn the roll into a success, and the line stays true). Lane T5, Y2: ``judged`` (the roll's number and required
    difficulty) words the emphasis of a part with its own number (``versus``) as judged against that number."""
    dl = data_lang(lang)
    name = talent_display(key)
    lines = [render("pp_part_line", dl, tag=tag("manual"), talent=name,
                    text=manual_detail(part, dl, luck_note, on_check, button, key=key, campaign=campaign,
                                       offered=offered, can_pay=can_pay))]
    if part.on_fail and failed and part.versus and judged is not None:
        lines.append(render("pp_part_failed_versus", dl, tag=tag("manual"), talent=name, versus=part.versus,
                            number=f"{judged[0]:02d}", difficulty=_difficulty(judged[1]), text=part.on_fail))
    elif part.on_fail:
        lines.append(render("pp_part_failed" if failed else "pp_part_on_fail", dl, tag=tag("manual"), talent=name,
                            text=part.on_fail))
    return lines


def moment_lines(talent_keys: Iterable[str], moment: str, lang: str, campaign: bool = False) -> List[str]:
    """Manual lines for every held part with ``moment`` (wound: Tough Guy, Stout Constitution, Insane
    constitution; sanity_loss: Hardened). Automatic parts at a moment are shown by that surface with its numbers."""
    out: List[str] = []
    for h in held_parts(talent_keys, moment):
        if h.part.mode == "manual":
            out.extend(manual_part_lines(h.talent, h.part, lang, campaign=campaign))
    return out


# --- /check (plan.md decision; docs/PULP.md 1.8; T2a-T5) --------------------------------------------

def check_talents(rules: CampaignRules, target) -> Tuple[int, Tuple[str, ...], Tuple[str, ...]]:
    """Talent dice for a /check target: rules.check_modifiers for the rolling hero, only while
    the Pulp ruleset is in force for the roll (no hero or a standard 7e profile: nothing)."""
    inv = getattr(target, "investigator", None)
    if inv is None or rules.ruleset != PULP:
        return 0, (), ()
    return R.check_modifiers(inv.talents, target.kind, target.key, getattr(target, "alias", ""))


def _auto_die_lines(dl: str, added: Sequence[str], not_added: Sequence[Tuple[str, object]],
                    capped_at: Optional[int]) -> List[str]:
    """The automatic talent die: one line naming the talents that added it; or, not added, one line at the
    bonus-dice limit (T5) or one line per part when the player turned talent dice off (T4)."""
    lines: List[str] = []
    if added:
        lines.append(render("pp_check_die_auto", dl, tag=tag("auto"),
                            talents=", ".join(talent_display(k) for k in dict.fromkeys(added))))
    if not_added:
        if capped_at is not None:
            names = ", ".join(talent_display(k) for k in dict.fromkeys(k for k, _ in not_added))
            lines.append(render("pp_check_die_capped", dl, tag=tag("manual"), talents=names, max=capped_at))
        else:
            for k, part in not_added:
                lines.append(render("pp_check_die_off", dl, tag=tag("manual"), talent=talent_display(k),
                                    text=getattr(part, "text", "")))
    return lines


def talent_check_lines(talent_keys: Sequence[str], subject_kind: str, subject_key: Optional[str], lang: str, *,
                       dice_on: bool = True, capped_at: Optional[int] = None, failed: bool = False,
                       alias: str = "", campaign: bool = False) -> List[str]:
    """The talent lines of one /check before anything is recorded, every one tagged: the automatic die (added;
    not added because the player turned talent dice off, T4; not added at the bonus-dice limit, T5), then one
    manual line per manual part on this subject, pulp and insane (T3), each with its failure consequence. The
    roll message itself is built from the recorded rows by ``roll_talent_lines`` with the same pieces."""
    auto, manual = R.check_parts(talent_keys, subject_kind, subject_key, alias)
    dl = data_lang(lang)
    pairs = [(h.talent, h.part) for h in auto]
    if not dice_on:
        lines = _auto_die_lines(dl, (), pairs, None)
    elif capped_at is not None:
        lines = _auto_die_lines(dl, (), pairs, capped_at)
    else:
        lines = _auto_die_lines(dl, [k for k, _ in pairs], (), None)
    for h in manual:
        lines.extend(manual_part_lines(h.talent, h.part, lang, failed=failed, on_check=True, campaign=campaign))
    return lines


def roll_talent_lines(display, roll, lang: str, bout_done: bool = False, consequence_line=None) -> List[str]:
    """The talent lines of a roll message, from the recorded rows (lane T2, U2): the automatic die, each declared
    part (applied by the bot; its failure consequence, for the Keeper, when the roll did not meet its required
    difficulty), each part applied after the roll (who applied it, the roll it replaces), then the held manual
    parts on the subject not used on the roll, worked out now: press its button / declare it next time / its how.
    ``display`` is a cocbot.pulp.roll_talents.TalentDisplay. Every line that depends on the outcome reads the roll as
    it stands now (lane T3, V10: after Luck turns a failure into a success, no failure is emphasised). ``bout_done``: the
    Keeper rolled the bout of this roll's chain (lane Nt, T6), so a failed part that calls for one says it was applied."""
    from cocbot.pulp.roll_talents import consequence
    dl = data_lang(lang)
    campaign = keeper_applies(roll=roll)                     # lane T4, W4
    can_pay = getattr(roll, "luck_scope", "personal") != "none"   # W5: the hero has Luck here
    rows = list(display.rows)
    auto = [t for t in rows if t.how == "auto"]
    combined = getattr(roll, "combined", None)
    if combined and any(combined.auto_keys):
        from cocbot.rolls.combined import first_name
        lines = []
        for i, (name, bp) in enumerate(((first_name(roll), roll.bonus_penalty), (combined.label, combined.bp))):
            keys = combined.auto_keys[i]
            added = combined.auto[i]
            skipped = [(t.talent_key, t.part) for t in auto if t.talent_key in keys and not t.effect]
            for line in _auto_die_lines(dl, keys if added else (), skipped, R.MAX_DICE if bp >= R.MAX_DICE else None):
                lines.append(f"{name} · {line}")
    else:
        not_added = [t for t in auto if not t.effect]
        capped = (R.MAX_DICE if not_added and display.roll_dice.get(not_added[0].roll_id, 0) >= R.MAX_DICE else None)
        lines = _auto_die_lines(dl, [t.talent_key for t in auto if t.effect],
                                [(t.talent_key, t.part) for t in not_added], capped)
    for t in rows:
        name = part_name(t.talent_key, t.part)              # lane T5, Y3: a labelled part is named with its label
        effect = render(f"pp_apply_{t.effect}", dl) if t.effect else ""
        if t.how == "declared":
            if combined and combined.declared:
                from cocbot.rolls.combined import first_name
                subject = first_name(roll) if combined.declared == 1 else combined.label
                name = f"{name} · {subject}"
            part = t.part
            if t.talent_key == "insane_appearance" and not campaign:
                key = combined.key if combined and combined.declared == 2 else roll.subject_key
                if key not in part.subjects:
                    lines.append(render("fx18w_looks", lang))
            if not t.effect:      # lane T3, V4: a declared part that changes nothing on the dice (recorded only)
                lines.append(render("pp_rt_declared_none", dl, tag=tag("manual"), talent=name))
                if part is not None:          # lane T4, W2: what the table still needs: the part's text and how
                    lines.append(render("pp_part_line", dl, tag=tag("manual"), talent=name, text=" ".join(
                        b for b in (part.text, _how(t.talent_key, part, dl), who_line(part, dl, campaign)) if b)))
            else:
                lines.append(render("pp_rt_declared_luck" if t.luck_cost else "pp_rt_declared", dl, tag=tag("auto"),
                                    talent=name, effect=effect, luck=t.luck_cost))
            from cocbot.pulp.runs import run_key      # batch 16, lane T: a run's end says it (cocbot.pulp.runs.lines)
            if consequence_line:
                lines.append(consequence_line)
                continue
            if getattr(roll, "pushed_by", None) or getattr(roll, "replaced_by", None):
                continue
            if part is not None and part.on_fail and not run_key(t.talent_key):
                due, versus, number = consequence(part, roll)
                if due and bout_done and part.fail_bout:
                    lines.append(render("nt_rt_bout_applied", dl, tag=tag("manual"), talent=name))
                elif due and part.fail_bout and campaign and getattr(roll, "campaign_id", None) is not None:
                    # sweep S, S10: Roll the bout below does all of it; the Keeper takes nothing by hand
                    lines.append(render("sw_s_recall_button", dl, tag=tag("manual"), talent=name,
                                        san=part.fail_san or 0))
                elif versus:                    # W2: judged by hand against the part's own number, said so
                    lines.append(render("pp_rt_failed_versus" if due else "pp_rt_met_versus", dl, tag=tag("manual"),
                                        talent=name, versus=versus, number=f"{number:02d}",
                                        difficulty=_difficulty(roll.difficulty), text=part.on_fail))
                elif due:
                    lines.append(render("pp_rt_failed_keeper", dl, tag=tag("manual"), talent=name, text=part.on_fail))
        elif t.how == "applied":
            # a row of an earlier roll in the chain (the roll a pushed roll follows) names that roll, not this one
            lines.append(render("pp_rt_applied" if t.roll_id == roll.id else "pp_rt_applied_earlier", dl,
                                tag=tag("auto"), talent=name, effect=effect, actor=t.actor_user_id,
                                old=t.replaces_roll_id, new=t.roll_id))
    buttons = {(c.talent_key, c.part_id): c.effect for c in display.buttons}
    for h in display.manual:
        state = ("button" if (h.talent, h.part.id) in buttons
                 else "overflow" if (h.talent, h.part.id) in display.overflow else None)
        due, _, number = consequence(h.part, roll)     # lane T5, Y2: the same decision for a part not declared
        lines.extend(manual_part_lines(h.talent, h.part, lang, failed=due, on_check=True, button=state,
                                       campaign=campaign, offered=buttons.get((h.talent, h.part.id)), can_pay=can_pay,
                                       judged=(number, roll.difficulty)))
    return lines


def _difficulty(difficulty: str) -> Dict[str, str]:
    return {c: render(f"diff_{difficulty}", c) for c in ("en", "zh")}


def apply_button_label(choice, lang: str) -> str:
    """A button's label (at most 80 characters): the talent and the effect it applies."""
    return label("rt_button", lang, 80, talent=part_name(choice.talent_key, choice.part),
                 effect={c: render(f"pp_apply_{choice.effect}", c) for c in ("en", "zh")})


def declare_choice_label(choice, lang: str) -> str:
    """A ``/check declare:`` autocomplete entry (at most 100 characters): talent, effect, and its Luck cost or that
    it is said before the roll."""
    part = choice.part
    extra = ""
    if part is not None and part.luck:
        extra = render("rt_choice_luck", lang, luck=part.luck)
    elif part is not None and part.declare:
        extra = render("rt_choice_declare", lang)
    if getattr(choice, "keeper", False):          # lane Tk, K4: one entry, the Keeper picks the effect
        return label("tk_choice_keeper", lang, 100, talent=part_name(choice.talent_key, part))
    effect = f"pp_apply_{choice.effect}" if choice.effect else "rt_effect_declared_none"   # lane T3, V4
    return label("rt_choice", lang, 100, talent=part_name(choice.talent_key, part),
                 effect={c: render(effect, c) for c in ("en", "zh")}, extra=extra)


def row_mode(t) -> str:
    """Lane T4, W9: the tag of a recorded talent row, as the roll message tags it: the bot acted (an automatic die
    added, a declared or applied effect) or the table does (an automatic die not added, a declared part the bot only
    records)."""
    return "auto" if t.effect else "manual"


def _both(code: str, **params) -> Dict[str, str]:
    return {c: render(code, c, **params) for c in ("en", "zh")}


def roll_talent_field(rows, roll, lang: str) -> Optional[str]:
    """/rolls detail (lane T2, U6): each talent row of the roll's chain (its tag, how, talent and part, effect, Luck
    paid), then the link to the roll it replaces or the roll that replaced it. None when there is nothing to say.
    Lane T4, W9: every row is tagged like every other surface, and a row carries English-only data (the talent's
    name), so bilingual mode shows it once, in English, as the roll message does (``data_lang``)."""
    dl = data_lang(lang)
    lines = []
    for t in rows:
        effect = (_both(f"pp_apply_{t.effect}") if t.effect
                  else _both("rt_effect_declared_none" if t.how == "declared" else "rt_effect_none"))
        luck = _both("rt_row_luck", luck=t.luck_cost) if t.luck_cost else ""
        lines.append(render("rt_row", dl, tag=tag(row_mode(t)), roll=t.roll_id, how=_both(f"rt_how_{t.how}"),
                            talent=part_name(t.talent_key, t.part), effect=effect, luck=luck))
    if getattr(roll, "replaces", None):
        lines.append(render("rt_replaces", lang, id=roll.replaces))
    if getattr(roll, "replaced_by", None):
        lines.append(render("rt_replaced_by", lang, id=roll.replaced_by))
    return "\n".join(lines) if lines else None


def roll_event_detail(detail: Optional[str], lang: str) -> str:
    """Lane T4, W10; lane T5, Y1: what the Keeper's record of a private roll adds (from roll_talents.keeper_record,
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
        out.append(render("ev_rt_replaced_by", dl, tag=tag("auto"), new=d["replaced_by"]))
    for r in d.get("rows", ()):
        part = next((p for p in R.talent_parts(r.get("talent", "")) if p.id == r.get("part")), None)
        name = part_name(r.get("talent", ""), part)
        effect = _both(f"pp_apply_{r['effect']}") if r.get("effect") else _both("rt_effect_declared_none")
        if r.get("how") == "applied":
            out.append(render("ev_rt_applied", dl, tag=tag("auto"), talent=name, effect=effect, old=r.get("replaces")))
            continue
        if r.get("roll", d.get("roll")) == d.get("roll"):
            out.append(render("ev_rt_declared", dl, tag=tag("auto" if r.get("effect") else "manual"), talent=name,
                              effect=effect))
        if r.get("due") and part is not None and part.on_fail:
            against = _both("ev_rt_against", versus=r["versus"]) if r.get("versus") else ""
            out.append(render("ev_rt_keeper", dl, tag=tag("manual"), talent=name, against=against, text=part.on_fail))
    return " · ".join(out)


def check_talent_lines(rules: CampaignRules, target, lang: str, *, dice_on: bool = True,
                       capped_at: Optional[int] = None, failed: bool = False) -> List[str]:
    """``talent_check_lines`` for the rolling hero while the Pulp ruleset is in force for the roll."""
    inv = getattr(target, "investigator", None)
    if inv is None or rules.ruleset != PULP:
        return []
    return talent_check_lines(inv.talents, target.kind, target.key, lang, dice_on=dice_on, capped_at=capped_at,
                              failed=failed, alias=getattr(target, "alias", ""))


# --- Luck on a roll (2.8, 2.20) --------------------------------------------------------------------

def luck_prompt_lines(roll, lang: str) -> List[str]:
    """Extra lines for the Spend Luck prompt: the improvement rule (fix FX16C, FC-7: both rulesets, Keeper Rulebook
    p. 99 and Pulp Cthulhu p. 62) and the per-roll cap."""
    lines: List[str] = []
    if roll.subject_kind == "skill" or getattr(getattr(roll, "combined", None), "kind", None) == "skill":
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

def confirm_text(p, lang: str, talents: Sequence[str] = (), manual: bool = True) -> str:
    """The confirmation for one Luck action, with its arithmetic, from ``PulpService.preview`` (a
    PulpPreview: the plan the action would execute, computed by the action's own terms). The
    service raised any refusal before this point and decides again on Confirm. ``talents``: the hero's held talents,
    whose manual parts at the sanity_loss moment follow a Sanity confirmation (lane T3, V3: Hardened). manual=False
    (batch 16 P1-6): a talent's payment whose manual part the caller does itself (Tough Guy paid on the hit's own post)
    names no step for the player."""
    campaign = keeper_applies(context=p.campaign_name)       # lane T4, W4: set only for a participant's action
    name, luck, cost, after = p.investigator_name, p.luck, p.cost, p.luck_after
    if p.kind == "scratch":
        body = render("pp_confirm_scratch", lang, name=name, cost=cost, luck=luck, after=after, hp=p.hp,
                      max=p.hp_max)
    elif p.kind == "avoid_death":
        body = render("pp_confirm_avoid_death", lang, name=name, luck=luck, hp=p.hp, max=p.hp_max, min=p.luck_min)
        held = getattr(p, "held_states", None)          # lane S1, H5: Luck for nothing, said plainly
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
        # lane Rs2; lane Rs3: SAN rises only when the loss was taken already (the Keeper's "Sanity loss" button)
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
        if getattr(p, "talent_roll", None) is not None:      # fx13c: Heavy Hitter names the attack it goes to
            lines.append(render("fx13c_hh_for", lang, id=p.talent_roll, subject=p.talent_roll_subject or "?",
                                natural=f"{int(p.talent_roll_natural or 0):02d}"))
        rest = talent_luck_lines(key, lang, campaign) if manual else []
        if rest:
            lines += [render("pp_confirm_talent_yours", lang)] + rest
        body = "\n".join(lines)
    else:  # pragma: no cover - programming error
        raise ValueError(p.kind)
    warned = [localize(w, lang) for w in getattr(p, "warnings", ())]      # lane Wn: first, as Avoid death's (S1)
    if warned:
        body = "\n".join(warned + [body])
    scope = (render("pp_scope_campaign", lang, campaign=p.campaign_name) if p.campaign_name
             else render("pp_scope_personal", lang))
    # DX5, lane Kv: the result is always posted in the channel, in a campaign too
    return "\n".join([body, scope, render("pp_confirm_footer", lang)])


def talent_luck_lines(key: str, lang: str, campaign: bool = False) -> List[str]:
    """T2b: what stays with the player after a talent's Luck is paid: one manual line per manual part
    at the talent_luck moment (no "costs Luck" note: this is the payment)."""
    return [line for p in R.talent_parts(key) if p.mode == "manual" and "talent_luck" in p.on
            for line in manual_part_lines(key, p, lang, luck_note=False, campaign=campaign)]


# --- outcomes (numbers from the service result) ----------------------------------------------------

def outcome_text(res, lang: str, campaign_name: Optional[str] = None, talents: Sequence[str] = (),
                 insanity_line: bool = True, manual: bool = True) -> str:
    """Public text for a PulpActionResult of the six Luck actions; a Sanity receipt ends with the held talents'
    manual parts at the sanity_loss moment (lane T3, V3: Hardened)."""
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
        if res.hardened_half is not None:
            lines.append(render("b16n_hardened_halved", lang, name=res.investigator_name, rolled=res.sanity_loss,
                                loss=res.hardened_half))
        if res.halved:
            half = res.sanity_loss_after + res.resilient_points
            lines.append(render("pp_done_sanity_halved", lang, loss=res.sanity_loss, half=half,
                                cost=res.luck_cost - res.resilient_points))
        if res.resilient_points:
            lines.append(render("pp_done_sanity_resilient", lang, tag=tag("auto"), points=res.resilient_points))
        if res.san_before is not None and res.san_after is not None:     # lane Rs2: the bot applied the loss
            lines.append(render("pp_san_bot", lang, tag=tag("auto"), old=res.san_before, new=res.san_after))
            from cocbot.ui.quick_adjust_text import SANITY_REMINDER_LOSS
            if res.san_before - res.san_after >= SANITY_REMINDER_LOSS and insanity_line:   # lane S2: not with Roll INT
                lines.append(render("qa_san_insanity", lang, loss=res.san_before - res.san_after))
        lines += moment_lines(talents, "sanity_loss", lang, keeper_applies(context=campaign_name))
        text = "\n".join(lines)
    elif k == "stay_conscious":
        text = render("pp_done_conscious", lang, round=res.round_number, **common)
        # sweep W, W2 (p. 61): what the round bought, and who puts the mark back
        if getattr(res, "campaign_id", None) is None:
            text += "\n" + render("sw_w_conscious_personal", lang, name=res.investigator_name)
        elif getattr(res, "states", ()):
            text += "\n" + render("sw_w_conscious_lifted", lang, name=res.investigator_name)
        else:
            text += "\n" + render("sw_w_conscious_kept", lang, name=res.investigator_name)
    elif k == "talent_spend":
        key = res.talent_key or ""
        done = [render("pp_done_talent", data_lang(lang), tag=tag("auto"), talent=talent_display(key), **common)]
        if getattr(res, "talent_roll", None) is not None:    # fx13c: the attack the payment went to
            done.append(render("fx13c_hh_done_for", lang, id=res.talent_roll))
        text = "\n".join(done + (talent_luck_lines(key, lang, keeper_applies(context=campaign_name)) if manual
                                  else []))       # batch 16 P1-6: as confirm_text's manual
    else:  # pragma: no cover - programming error
        raise ValueError(k)
    text += state_lines(getattr(res, "states", ()), lang)       # lane S1: e.g. Avoiding Certain Death ends Dying
    if campaign_name:
        text += "\n" + render("pp_campaign_tag", lang, campaign=campaign_name)
    return text


def state_lines(changes, lang: str, stabilised: bool = False) -> str:
    """Lane S1: the lines for the states a change set or removed ("" when none), led by a newline. ``stabilised``:
    healing that ended Dying says the hero is stabilised."""
    if not changes:
        return ""
    from cocbot.pulp.states import change_lines, dying_removed
    lines = change_lines(changes, lang)
    if stabilised:
        lines += [render("s1_stabilised", lang, name=c.name) for c in dying_removed(changes)]
        # sweep W, W8 (pp. 66-67): back from the edge of death, a Sanity roll (0/1) follows
        lines += [render("sw_w_saved_san_typed", lang, name=c.name) for c in dying_removed(changes)
                  if not getattr(c, "std", False)]
    return "".join("\n" + line for line in lines)


# --- Luck recovery (2.9) -----------------------------------------------------------------------------

def _recovery_formula(res) -> str:
    return "2D10+10" if res.recovery_beat_luck else "1D10+5"


def recovery_text(res, lang: str) -> str:
    """One hero's Luck recovery: the 1D100, the comparison, the dice and the total (lane Lk: the standard 7e roll
    when the result says so)."""
    if getattr(res, "recovery_rule", None) == "coc7e":
        if not res.recovery_beat_luck:
            return render("lk_recover_line_none", lang, name=res.investigator_name, roll=res.recovery_roll,
                          luck=res.luck_before)
        lines = [render("lk_recover_line_gain", lang, name=res.investigator_name, roll=res.recovery_roll,
                        luck=res.luck_before, die=res.recovery_dice[0] if res.recovery_dice else res.luck_gain)]
        if res.luck_after < res.luck_before + res.luck_gain:
            lines.append(render("pp_recover_capped", lang, before=res.luck_before, gain=res.luck_gain,
                                sum=res.luck_before + res.luck_gain, after=res.luck_after, max=R.LUCK_MAX))
        else:
            lines.append(render("pp_recover_total", lang, before=res.luck_before, gain=res.luck_gain,
                                after=res.luck_after))
        return "\n".join(lines)
    flat = 10 if res.recovery_beat_luck else 5
    verdict = render("pp_recover_higher" if res.recovery_beat_luck else "pp_recover_not_higher", lang)
    lines = [render("pp_recover_line", lang, name=res.investigator_name, roll=res.recovery_roll,
                    luck=res.luck_before, verdict=verdict, formula=_recovery_formula(res),
                    dice=" + ".join(str(d) for d in res.recovery_dice), flat=flat)]
    if res.lucky_die is not None:
        lines.append(render("pp_recover_lucky", lang, tag=tag("auto"), sides=R.lucky_die_sides(), die=res.lucky_die))
    if getattr(res, "talents_suspended", False):        # B10 fix, T6: Lucky held, not added (Amnesia)
        lines.append(render("am_lucky_off", lang, name=res.investigator_name))
    if res.luck_after < res.luck_before + res.luck_gain:
        lines.append(render("pp_recover_capped", lang, before=res.luck_before, gain=res.luck_gain,
                            sum=res.luck_before + res.luck_gain, after=res.luck_after, max=R.LUCK_MAX))
    else:
        lines.append(render("pp_recover_total", lang, before=res.luck_before, gain=res.luck_gain,
                            after=res.luck_after))
    return "\n".join(lines)


def recovery_table(recovery, campaign_name: str, lang: str, standard: bool = False) -> str:
    """The Keeper's table for a CampaignRecovery: one row per hero. Each row's dice show every term of
    its formula, the flat part and the Lucky die included, so they add up to the gain (CX5). The table
    has no length limit of its own: it is sent through ``split_message`` (CX9). ``standard`` (lane Lk): the
    campaign plays standard 7e (also read from the rows), so the title and rows are the 7e roll's."""
    standard = standard or any(getattr(r, "recovery_rule", None) == "coc7e" for r in recovery.results)
    lines = [render("lk_recover_table_title" if standard else "pp_recover_table_title", lang, campaign=campaign_name)]
    sides = R.lucky_die_sides()
    for r in recovery.results:
        if getattr(r, "recovery_rule", None) == "coc7e":
            if r.recovery_beat_luck:
                row = render("lk_recover_row_gain", lang, name=r.investigator_name, roll=r.recovery_roll,
                             luck=r.luck_before, die=r.recovery_dice[0] if r.recovery_dice else r.luck_gain,
                             gain=r.luck_gain, before=r.luck_before, after=r.luck_after)
                if r.luck_after < r.luck_before + r.luck_gain:      # closing sweep S, S-5: the gain received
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
        row = render("pp_recover_row", lang, name=r.investigator_name, roll=r.recovery_roll,
                     luck=r.luck_before, formula=formula, dice=" + ".join(terms), gain=r.luck_gain,
                     before=r.luck_before, after=r.luck_after)
        if r.luck_after < r.luck_before + r.luck_gain:          # closing sweep S, S-5: the gain received
            row += render("cs_s_recover_capped", lang, max=R.LUCK_MAX, real=r.luck_after - r.luck_before)
        lines.append("• " + row)
        if r.lucky_die is not None:     # T2d: the Lucky die on its own tagged line (the row keeps every term, CX5)
            lines.append(render("pp_recover_row_lucky", lang, tag=tag("auto"), name=r.investigator_name, sides=sides,
                                die=r.lucky_die))
        if getattr(r, "talents_suspended", False):      # B10 fix, T6: Lucky held, not added (Amnesia)
            lines.append(render("am_lucky_off", lang, name=r.investigator_name))
    if not recovery.results:
        lines.append(render("pp_recover_none", lang))
    if recovery.skipped:
        lines.append(render("pp_recover_skipped", lang, n=len(recovery.skipped)))
    return "\n".join(lines)


def recent_recovery_text(last, lang: str, *, campaign: Optional[str] = None, name: Optional[str] = None) -> str:
    """Lane Lk: the warning before a Luck recovery run again within twelve hours: when (Discord shows the time in the
    reader's own zone) and by whom the last one was made. ``last``: (created_at, user_id) from
    ``PulpService.last_recovery``."""
    from datetime import datetime, timezone
    at, who = last
    try:
        stamp = int(datetime.strptime(at, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc).timestamp())
        when, at_text = f"<t:{stamp}:R>", f"<t:{stamp}:f>"
    except ValueError:
        when, at_text = at, at
    if campaign is not None:
        return render("lk_recent_campaign", lang, campaign=campaign, when=when, at=at_text, who=f"<@{who}>")
    return render("lk_recent_hero", lang, name=name, when=when, at=at_text, who=f"<@{who}>")


# --- wounds (2.16) and healing (2.15) ----------------------------------------------------------------

def wound_line_code(w) -> str:
    """The line naming a hit's outcome; a small hit on a hero already at 0 is not called "not dying" (the hero may be
    Dying or Dead already)."""
    if w.outcome == "unconscious" and getattr(w, "hp_before", None) == 0:
        return "s1_wound_zero_small"
    return f"pp_wound_{w.outcome}"


def wound_text(name: str, w, campaign_name: Optional[str], lang: str, talents: Sequence[str] = (),
               applied: bool = False, judged: bool = False, already_dead: bool = False) -> str:
    """T2c: after the arithmetic, a manual line for every held part at the wound moment (damage the
    player lowers before entering it: Tough Guy, Stout Constitution, Insane constitution). Lane Rs2: ``applied``
    when the hit points were lowered, else the text is a lookup that changed nothing."""
    lines = [render("pp_wound_head", lang, name=name, hp=w.hp_before, max=w.max_hp, damage=w.damage,
                    after=w.hp_after),
             render("fx18f3_dead" if already_dead else wound_line_code(w), lang, max=w.max_hp),
             render("pp_wound_rule", lang),
             render("pp_wound_note_applied" if applied else "s1_wound_note_zero" if judged else "pp_wound_note_lookup",
                    lang)]
    if w.outcome == "dead" and campaign_name is None:   # sweep W, W8: in a campaign the Dead mark's lines say it
        lines.append(render("sw_w_blaze", lang))
    return "\n".join(lines + moment_lines(talents, "wound", lang, keeper_applies(context=campaign_name)))


def heal_text(res, lang: str) -> str:
    """A healing result (``PulpService.heal``): the dice or the day's amount, the arithmetic up to the
    maximum, and that it was saved (lane Rs2: in a campaign too) or changed nothing. Numbers from the result only."""
    name, amount, hp, hp_max, new_hp = res.investigator_name, res.heal_amount, res.hp_before, res.hp_max, res.hp_after
    if res.heal_kind == "natural":
        base = amount - (1 if res.medicine_success else 0)
        parts = render("pp_heal_med", lang) if res.medicine_success else ""
        lines = [render("pp_heal_natural", lang, name=name, base=base, parts=parts, amount=amount)]
        if res.quick_healer:            # T2d: the automatic part on its own tagged line
            lines.append(render("pp_heal_quick", lang, tag=tag("auto"), per_day=base, normal=R.NATURAL_PER_DAY))
        if getattr(res, "talents_suspended", False):    # lane Am: Quick Healer held, not counted (Amnesia)
            lines.append(render("am_heal_quick_off", lang, name=name))
    else:
        how = (render("pp_heal_dice", lang, die=res.dice[0], amount=amount) if res.dice
               else render("pp_heal_extreme", lang, amount=amount))
        lines = [render(f"pp_heal_{res.heal_kind}", lang, name=name, how=how)]
    if hp + amount > hp_max:
        lines.append(render("pp_heal_hp_capped", lang, hp=hp, amount=amount, sum=hp + amount, max=hp_max,
                            new=new_hp))
    else:
        lines.append(render("pp_heal_hp", lang, hp=hp, amount=amount, new=new_hp, max=hp_max))
    # lane Rs2: the healing is written in a campaign too (logged in its history)
    if not res.heal:
        lines.append(render("pp_heal_at_max", lang))
    else:
        lines.append(render("pp_heal_applied_campaign" if res.campaign_id is not None else "pp_heal_applied", lang))
    return "\n".join(lines) + state_lines(getattr(res, "states", ()), lang, stabilised=True)    # lane S1


# --- roll tables (3.1-3.3, 4.3) and random talents (1.8) ----------------------------------------------

def table_text(tr, lang: str, campaign: bool = False, rolled: Sequence = (), about: Optional[str] = None,
               standard: bool = False) -> str:
    """One table roll. An insane talent shows its parts, each with its tag (lane T3, V6), not its summary. Lane Nt:
    ``about`` names the investigator it is about; ``rolled`` (cocbot.pulp.table_effects.roll_extras) are the dice the entry
    names, shown with the entry, then the changes they make. Fix run Y, Y7: ``standard``: about an investigator with no
    pulp talents to lose, so a bout's Amnesia is worded without them."""
    table = data.tables()[tr.table_key]
    dl = data_lang(lang)
    extra = table_extra_lines(tr.entry, rolled, about, lang)
    if tr.table_key == "insane_talents":
        lines = [render("pp_table_head", dl, table=table.name, die=tr.die, roll=tr.roll, entry=tr.entry.name)]
        lines += extra + part_list_lines(R.insane_talent_key(tr.entry.name), lang, campaign)
        return "\n".join(lines + [render("pp_table_insane_hint", lang)])
    summary = tr.entry.summary
    if tr.table_key == "bout_summary" and tr.entry.name == "Battered":
        summary = render("fx17c2_battered_summary", lang)
    if standard and tr.table_key in ("bout_real_time", "bout_summary") and str(tr.entry.name).strip().lower() == "amnesia":
        summary = render(f"fx_y_amnesia_std_{tr.table_key}", dl)
    from cocbot.campaigns.sanity_bouts import localized      # sweep S: the 7e bout tables and the lists, in both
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
            lines.append(render("fx18v_duration", lang, hours=r.total))
            continue
        if r.id == "radius":
            lines.append(render("fx18v_radius", lang, die=r.dice[0], yards=r.total))
            continue
        how = f"{r.roll} ({'+'.join(str(d) for d in r.dice)})" if len(r.dice) > 1 else r.roll
        lines.append(render("nt_dice", lang, dice=how, what=dice_unit(r.unit, r.total, lang)))
    changes = TE.changes(entry, rolled)
    if changes:
        lines.append(render("nt_changes", lang, list=change_words(changes, lang)))
    return lines


def random_talents_groups(rolled, lang: str, wanted: Optional[int] = None,
                          campaign: bool = False, about: Optional[str] = None) -> Tuple[List[str], List[List[str]], List[str]]:
    """The rolled talents as (title lines, one group per talent: its heading then its parts with their tags (lane T3,
    V6), closing lines); when fewer than ``wanted`` came back (the hero holds the rest, CX14), the closing line says so."""
    order = {int(t["d4"]): t["name"] for t in data._raw("talents.json")["tables"]}
    groups = [["• " + render("pp_table_random_line", data_lang(lang), t=r.table_roll, table=order.get(r.table_roll, "?"),
                             e=r.entry_roll, talent=talent_display(r.key))] + part_list_lines(r.key, lang, campaign)
              for r in rolled]
    tail = ([render("pp_table_random_fewer", lang, n=len(rolled), wanted=wanted)]
            if wanted is not None and len(rolled) < wanted else [])
    if wanted == 0:          # lane Ha2: a hero whose number of talents is 0 is told so, not shown a bare heading
        tail = [render("ha_table_random_zero", lang)]
    head = [render("pp_table_random_title", lang)] + ([about_line(about, lang)] if about else [])   # lane Nt
    return head, groups, tail


def random_talents_text(rolled, lang: str, wanted: Optional[int] = None, campaign: bool = False) -> str:
    head, groups, tail = random_talents_groups(rolled, lang, wanted, campaign)
    return "\n".join(head + [line for g in groups for line in g] + tail)


def random_talents_messages(rolled, lang: str, wanted: Optional[int] = None, campaign: bool = False,
                            limit: int = MESSAGE_LIMIT, about: Optional[str] = None) -> List[str]:
    """``random_talents_text`` in messages that split only between talents (V9's rule, ``split_groups``)."""
    return split_groups(*random_talents_groups(rolled, lang, wanted, campaign, about), limit=limit)


def split_groups(head: Sequence[str], groups: Sequence[Sequence[str]], tail: Sequence[str] = (),
                 limit: int = MESSAGE_LIMIT) -> List[str]:
    """Lane T3, V9: lines in messages of at most ``limit`` characters that break only between groups (one group per
    talent: its heading line, then its part lines), so no message starts with a part line whose heading is in the
    previous one. A group too long for one message is split at its line ends, its heading repeated at the start of
    each further message. Nothing is dropped (a single line longer than the limit is cut as ``split_message`` cuts)."""
    messages: List[str] = []
    current: List[str] = list(head)

    def size(lines: Sequence[str]) -> int:
        return len("\n".join(lines))

    def flush() -> None:
        nonlocal current
        if current:
            messages.extend(split_message("\n".join(current), limit))
        current = []

    for group in groups:
        group = list(group)
        if current and size(current + group) > limit:
            flush()
        if size(current + group) <= limit:
            current += group
            continue
        heading = group[0]          # too long for one message: split it, the heading starts each message
        for line in group:
            if current and size(current + [line]) > limit:
                flush()
                if line is not heading:
                    current = [heading]
            current.append(line)
    for line in tail:
        if current and size(current + [line]) > limit:
            flush()
        current.append(line)
    flush()
    return messages


# --- talents on the sheet (1.8, 2.19, 3.3) -------------------------------------------------------------

def _list_part_text(part, lang: str, key: Optional[str] = None, campaign: bool = False) -> str:
    """A part as /pulp talents lists it: its text, what the player does (or what it gives) and who changes the
    resource it changes (V7), the stage 2 fields as wording, its Luck cost (V2) and its failure consequence."""
    if part.mode != "manual":
        return part.text
    bits = [part.text, _how(key, part, lang) or _apply_text(part, lang), who_line(part, lang, campaign)]
    if part.declare:
        bits.append(render("pp_part_declare", lang))
    luck = part_luck(key, part)
    if luck:
        bits.append(render("pp_part_luck", lang, luck=luck))
    if part.no_improvement:
        bits.append(render("pp_part_no_improvement", lang))
    if part.on_fail:
        bits.append(render("pp_part_if_fails", lang, text=part.on_fail))
    return " ".join(b for b in bits if b)


def part_list_lines(key: str, lang: str, campaign: bool = False) -> List[str]:
    """A talent's parts as listed (/pulp talents, the talent tables): one line per part, its tag (creation parts with a
    plain marker) first, then its text and the commands where it is used."""
    line_lang = data_lang(lang)
    lines = []
    for p in R.talent_parts(key):
        cmds = R.part_commands(p)
        cmd = (render("pp_talent_part_cmd", line_lang, cmd=", ".join(f"`{c}`" for c in cmds))
               if cmds else "")
        lines.append(render("pp_talent_part", line_lang, tag=tag(p.mode),
                            text=_list_part_text(p, line_lang, key, campaign), cmd=cmd))
    return lines


def _talent_groups(inv: Investigator, lang: str, campaign: bool) -> Tuple[List[str], List[List[str]]]:
    head = [render("pp_talents_title", lang, name=inv.name)]
    if not inv.talents:
        head.append(render("pp_talents_none", lang))
    line_lang = data_lang(lang)
    groups = [["• " + render("pp_talent_head", line_lang, talent=talent_display(k),
                             kind=render(f"pp_talent_kind_{talent_kind(k)}", line_lang)) + choice_missing(k, line_lang)]
              + part_list_lines(k, lang, campaign)
              for k in inv.talents]
    return head, groups


def talents_text(inv: Investigator, lang: str, campaign: bool = False) -> str:
    """T2f: each talent part by part, each part with its tag (creation parts with a plain marker) and the
    command where it is used. ``campaign``: the hero is in a campaign here (who changes a resource, V7)."""
    head, groups = _talent_groups(inv, lang, campaign)
    return "\n".join(head + [line for g in groups for line in g])


def talents_messages(inv: Investigator, lang: str, campaign: bool = False, limit: int = MESSAGE_LIMIT) -> List[str]:
    """``talents_text`` as the messages /pulp talents sends: split only between talents (lane T3, V9)."""
    head, groups = _talent_groups(inv, lang, campaign)
    return split_groups(head, groups, limit=limit)


def talent_change_text(change, lang: str, names: Optional[NamesByLang] = None) -> str:
    """The receipt of a talent added or removed. T2e: what the bot changed on adding a talent (its automatic
    parts at the talent_add moment: Mythos Knowledge's skill and the current SAN it lowers) is tagged."""
    code = "pp_talent_added" if change.added else "pp_talent_removed"
    dl = data_lang(lang)
    talent = talent_display(change.talent_key)
    lines = [render(code, dl, talent=talent, kind=render(f"pp_talent_kind_{change.kind}", dl),
                    name=change.investigator.name)]
    auto_add = change.added and any(p.mode == "auto" and "talent_add" in p.on
                                    for p in R.talent_parts(change.talent_key))
    if not auto_add:
        for skill, before, after in change.skill_changes:
            lines.append("• " + render("pp_talent_skill_change", lang, names, skill=skill, before=before, after=after))
        return "\n".join(lines + _history_line(change, lang))
    t = data.talent(change.talent_key)
    start = (t.effects.get("starting_skill") if t else None) or {}
    if change.skill_changes:
        for skill, before, after in change.skill_changes:
            lines.append(render("pp_talent_add_skill", lang, names, tag=tag("auto"), talent=talent, skill=skill,
                                before=before, after=after))
    elif start:
        skill = start["skill"]
        lines.append(render("pp_talent_add_skill_same", lang, names, tag=tag("auto"), talent=talent, skill=skill,
                            value=change.investigator.skills.get(skill, 0)))
    if change.san_before is not None and change.san_after is not None and change.san_after != change.san_before:
        lines.append(render("pp_talent_add_san", lang, tag=tag("auto"), talent=talent, before=change.san_before,
                            after=change.san_after))
    elif change.san_after is not None and change.san_max is not None:
        lines.append(render("pp_talent_add_san_same", lang, tag=tag("auto"), talent=talent, san=change.san_after,
                            max=change.san_max))
    if change.hardened:
        lines.append(render("b16n_hardened_set", lang, name=change.investigator.name))
    return "\n".join(lines + _history_line(change, lang))


def _history_line(change, lang: str) -> List[str]:
    """Lane Wn, W4: a change written to a campaign's history says so, for the Keeper (CX6 writes it)."""
    n = len(getattr(change, "campaigns", ()) or ())
    return [render("wn_talent_history" if n == 1 else "wn_talent_history_n", lang, n=n)] if n else []


# --- campaign rules, Keeper detail ------------------------------------------------------------------

def rules_pulp_summary(rules: CampaignRules, lang: str) -> str:
    """The Pulp settings of a rule profile ('' for a standard 7e profile)."""
    if rules.ruleset != PULP:
        return ""
    on, off = render("rules_on", lang), render("rules_off", lang)
    cap = str(rules.luck_cap) if rules.luck_cap else render("pp_rules_no_cap", lang)
    fumble = (render("pp_rules_luck_cost", lang, n=rules.pulp_fumble_cost) if rules.pulp_fumble_cost
              else render("pp_rules_not_allowed", lang))
    # lane Tk, K2: who picks a two-effect talent's effect, after the Pulp settings (each passed as a message, so a
    # bilingual summary shows each language once)
    return render("tk_rules_pulp", lang, pick=Msg(f"tk_rules_pick_{rules.talent_pick}"), pulp=Msg(
        "pp_rules_pulp", cap=cap, talents=rules.pulp_talents, avoid=on if rules.pulp_avoid_death else off,
        halve=on if rules.pulp_halve_san else off, fumble=fumble))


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
            [render("ev_pulp_detail_resilient", lang, tag=tag("auto"), points=d["resilient_points"])]
            if d.get("resilient_points") else [])
        if d.get("hardened_half") is not None:
            extras.insert(0, render("fx18r_half", lang, half=d["hardened_half"]))
        return text + (f" ({', '.join(extras)})" if extras else "")
    if k == "stay_conscious":
        return render("ev_pulp_detail_stay_conscious", lang, round=d.get("round_number"))
    if k == "talent_spend":           # lane T3, V6: the talent's effect here is the Luck the bot took
        return render("ev_pulp_detail_talent", data_lang(lang), tag=tag("auto"),
                      talent=talent_display(d.get("talent_key") or ""))
    if k == "recover_luck":
        return render("ev_pulp_detail_recover_luck", lang, roll=d.get("recovery_roll"), gain=d.get("luck_gain", 0))
    return ""


# --- reference (own words; docs/PULP.md "ref" items) ---------------------------------------------------

def reference_text(topic: str, lang: str) -> str:
    name_key, text_key, title_key = _REF_KEYS.get(topic, (f"pp_reftopic_{topic}", f"pp_ref_{topic}", "pp_ref_title"))
    title = render(title_key, lang, topic=render(name_key, lang))
    return title + "\n" + render(text_key, lang)


__all__ = [
    "EMBED_LIMIT", "MESSAGE_LIMIT", "REFERENCE_TOPICS", "TABLES", "TALENT_KINDS", "check_talent_lines", "data_lang",
    "apply_button_label", "declare_choice_label", "roll_talent_field", "roll_talent_lines",
    "held_parts", "manual_detail", "manual_part_lines", "moment_lines", "tag", "tag_mark", "talent_check_lines",
    "talent_luck_lines", "part_list_lines", "part_luck", "random_talents_groups", "random_talents_messages",
    "split_groups", "talents_messages", "who_line", "keeper_applies", "part_name", "roll_event_detail", "row_mode",
    "split_message", "check_talents", "confirm_text",
    "FIELD_LIMIT", "heal_text", "keeper_pulp_field", "luck_cost_talents", "luck_prompt_lines", "needs_pulp_text",
    "outcome_text", "pulp_event_detail",
    "random_talents_text", "recent_recovery_text", "recovery_table", "recovery_text", "reference_text", "rules_pulp_summary",
    "ruleset_name", "table_text", "talent_change_text", "talent_display", "talent_kind", "talent_summary",
    "talents_text", "wound_text",
]
