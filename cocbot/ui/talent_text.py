"""Talent names, effect tags and instructions shared by checks, sheets and Pulp actions."""
from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple

from cocbot.characters.models import Investigator
from engine.text.i18n import NamesByLang, render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from engine.text.limits import MESSAGE
from engine.text.post_text import data_lang, split_groups

TALENT_KINDS = ("pulp", "insane")


# --- names -----------------------------------------------------------------------------------------

def talent_display(key: str) -> str:
    """A talent's name: a pulp talent, an insane talent, or the key itself. A held talent
    (characters.models.HeldTalent) with its choice made shows it ("Psychic Power: Telekinesis")."""
    t = data.talent(key)
    shown = getattr(key, "shown", None)
    if t is not None:
        return f"{t.name}: {shown}" if shown else t.name
    entry = R.insane_talents().get(key)
    return entry.name if entry is not None else key


def choice_missing(key: str, lang: str) -> str:
    """" (choice not made yet)" after a held talent that asks for a choice not made, else ''."""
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


# --- the two tags and talent parts (docs/PULP.md "Talents in play") ---------------------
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
    """The Luck a manual part costs: its own ``luck`` (Master of Disguise's die), or, for a manual part
    of a talent with a fixed Luck cost used at the talent_luck moment, that cost (paid with ``/pulp talent_luck``)."""
    if part.luck:
        return int(part.luck)
    t = data.talent(key) if key else None
    if t is not None and part.mode == "manual" and "talent_luck" in part.on:
        return _fixed_cost(t)
    return None


def keeper_applies(*, roll=None, context=None) -> bool:
    """The one decision for who changes a resource a manual line names. The Keeper, when the hero is a
    participant of the campaign here: for a stored roll, its Luck scope is the campaign; for a Pulp action, it
    resolved a campaign context (or reports that campaign's name, which only a participant's action does). The
    player otherwise, including a Keeper's or an outsider's personal hero rolling in a campaign channel."""
    if roll is not None:
        return getattr(roll, "luck_scope", None) == "campaign"
    return bool(context)


def part_name(key: str, part) -> str:
    """A talent part as a player chooses it: the talent's name, and the part's short label when the
    talent has two parts to choose between ("Beady Eye (small target)")."""
    name = talent_display(key)
    label_ = getattr(part, "label", None) if part is not None else None
    return f"{name} ({label_})" if label_ else name


def who_line(part, lang: str, campaign: bool) -> str:
    """Who changes the resource a manual part's ``how`` changes: the Keeper for a hero in a campaign,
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
    """A manual part's text and what the player does: its ``how`` (and who changes the resource it changes), or
    that the bot has not applied it and what it gives. On a /check message: a part with a button says
    to press it if it applies (``button="button"``); one whose button did not fit says to declare it next time
    (``button="overflow"``); a declare part names the ``/check declare:`` option and that the bot takes its Luck then.
    A part with a Luck cost says so, except on the payment's own receipt (``luck_note=False``).
    on a /check message a part with two effects (the Keeper's choice) has no button: the line says it is
    named before the roll with ``/check declare:``.
    ``can_pay=False`` (no Luck scope for the hero here) leaves out the "declare it" hint of a part that costs Luck,
    which /check would refuse."""
    if on_check and R.keeper_choice(part.apply) and not part.how:
        # a part with two effects has no button after the roll: it is named before the roll
        # (the part's text in data/pulp/talents.json says when it is picked, not who picks)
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
    """A manual part's line, then its failure consequence: after a failed roll it is the emphasised
    line, worded as applying if the talent was invoked and the failure stands (a Luck spend may still
    turn the roll into a success, and the line stays true). ``judged`` (the roll's number and required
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


def _difficulty(difficulty: str) -> Dict[str, str]:
    return {c: render(f"diff_{difficulty}", c) for c in ("en", "zh")}


def _both(code: str, **params) -> Dict[str, str]:
    return {c: render(code, c, **params) for c in ("en", "zh")}


# --- talents on the sheet (1.8, 2.19, 3.3) -------------------------------------------------------------

def _list_part_text(part, lang: str, key: Optional[str] = None, campaign: bool = False) -> str:
    """A part as /pulp talents lists it: its text, what the player does (or what it gives) and who changes the
    resource it changes, the fields as wording, its Luck cost and its failure consequence."""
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
    # These manual parts have automatic effects for a specific command option.
    if key in ("rapid_fire", "insane_strength"):
        code = "tr1_rapid" if key == "rapid_fire" else "tr1_strength"
        return [render(code, lang, tag=tag("auto"))]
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
    """Each talent part by part, each part with its tag (creation parts with a plain marker) and the
    command where it is used. ``campaign``: the hero is in a campaign here (who changes a resource)."""
    head, groups = _talent_groups(inv, lang, campaign)
    return "\n".join(head + [line for g in groups for line in g])


def talents_messages(inv: Investigator, lang: str, campaign: bool = False, limit: int = MESSAGE) -> List[str]:
    """``talents_text`` as the messages /pulp talents sends: split only between talents."""
    head, groups = _talent_groups(inv, lang, campaign)
    return split_groups(head, groups, limit=limit)


def talent_change_text(change, lang: str, names: Optional[NamesByLang] = None) -> str:
    """The receipt of a talent added or removed. What the bot changed on adding a talent (its automatic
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
    """A change written to a campaign's history says so, for the Keeper (the bot writes it)."""
    n = len(getattr(change, "campaigns", ()) or ())
    return [render("wn_talent_history" if n == 1 else "wn_talent_history_n", lang, n=n)] if n else []
