"""Campaign options and consequences for the Keeper's preview and locked save."""
from engine.table.campaign_rules import Check, Rules, Switch
from engine.text.i18n import Msg, render
from engine.text.post_text import escape_typed

from cocbot.campaigns import rules
from cocbot.campaigns.creation import draft_limits, heroes_over_talents
from cocbot.db import repo_investigators as repo
from cocbot.rulesets import COC7E, PULP


def _pulp(values):
    return values["ruleset"] == PULP


def _standard(values):
    return not _pulp(values) or values["allow_other_ruleset"]


def _switch(key, affects="rolls", *, values=(False, True), bounds=None, visible=None, detail=""):
    kind = "number" if bounds else "flag"
    return Switch(key, "sw_k_rule_" + key, affects, kind, values,
                  low=bounds and bounds[0], high=bounds and bounds[1], visible=visible,
                  detail=detail, hidden="cr_standard_only" if visible is _standard else "cr_pulp_only")


SWITCHES = (
    Switch("ruleset", "sw_k_rule_ruleset", "rolls", "choice", (COC7E, PULP), ("cr_7e", "cr_pulp"), detail="cr_creation"),
    _switch("critical_max", values=(), bounds=rules.CRITICAL_MAX_RANGE),
    _switch("fumble", values=rules.FUMBLE_MODES),
    _switch("luck_spending"),
    _switch("luck_cap", bounds=(0, 25), values=rules.LUCK_CAPS),
    _switch("pulp_talents", "creation", bounds=rules.PULP_TALENTS_RANGE, values=(), visible=_pulp),
    _switch("pulp_avoid_death", visible=_pulp),
    _switch("pulp_halve_san", visible=_pulp),
    _switch("pulp_fumble_cost", bounds=(0, 25), values=rules.PULP_FUMBLE_COSTS, visible=_pulp),
    _switch("pulp_low_hp", "creation", visible=_pulp),
    _switch("talent_pick", values=rules.TALENT_PICK_MODES, visible=_pulp),
    _switch("improvement_on", values=rules.IMPROVEMENT_MODES),
    _switch("allow_other_ruleset", "join"),
    _switch("skill_cap", "creation", bounds=(0, rules.SKILL_CAP_RANGE[1]),
            values=(0, *range(rules.SKILL_CAP_RANGE[0], rules.SKILL_CAP_RANGE[1] + 1))),
    _switch("experience_packages", "join", detail="cr_creation"),
    _switch("age_modifiers", "creation", visible=_standard),
    _switch("mythos_hardened", "sheets"),
    _switch("modern_game", "creation", detail="cr_modern_scope"),
    _switch("creation_log", "posts"),
)


def adjust(previous, values, explicit):
    if _pulp(values) and not _pulp(previous) and "luck_spending" not in explicit:
        values["luck_spending"] = True


def check(tx, campaign, before, after):
    from cocbot.campaigns import hardened
    from cocbot.campaigns.service import CampaignService
    from cocbot.pulp import states
    from cocbot.pulp.condition_text import names_text

    svc = CampaignService(tx)
    changed = {k for k in after if after[k] != before[k]}
    warnings, subjects = [], []
    block = None
    if "ruleset" in changed and _pulp(after) and after["luck_spending"] and not before["luck_spending"]:
        warnings.append(Msg("cr_luck"))
    if changed.intersection({"ruleset", "allow_other_ruleset", "pulp_low_hp"}):
        heroes = [i for p in svc.active_participants(campaign) if (i := repo.get(tx, p.investigator_id))]
        others = [escape_typed(i.name) for i in heroes if i.ruleset != after["ruleset"]]
        if (others and not after["allow_other_ruleset"]
                and changed.intersection({"ruleset", "allow_other_ruleset"})):
            name = "cr_pulp" if _pulp(after) else "cr_7e"
            block = Msg("rules_ruleset_mixed", ruleset={c: render(name, c) for c in ("en", "zh")},
                        who=", ".join(others))
        if "pulp_low_hp" in changed:
            for hero in heroes:
                if hero.is_pulp and bool(hero.low_pulp_hp) != after["pulp_low_hp"]:
                    subjects.append(hero.id)
                    warnings.append(Msg("cr_keep_hp", name=escape_typed(hero.name)))
    if after["pulp_talents"] < before["pulp_talents"]:
        for name, count in heroes_over_talents(tx, campaign, after["pulp_talents"]):
            subjects.append((name, count))
            warnings.append(Msg("cr_keep_talents", name=escape_typed(name), n=count))
    if "ruleset" in changed:
        for iid, name, key, details in draft_limits(tx, campaign, after):
            subjects.append(("draft", iid))
            if "low" in details:
                mode = "cr_low" if details.pop("low") else "cr_full"
                details["mode"] = {c: render(mode, c) for c in ("en", "zh")}
            warnings.append(Msg(key, name=escape_typed(name), **details))
        for iid, who, mark in states.ruleset_marks(svc, campaign, after["ruleset"]):
            subjects.append((iid, mark))
            if mark:
                warnings.append(Msg("cr_remove", name=escape_typed(who[0]),
                                    mark={c: states.state_name(mark.key, c) for c in ("en", "zh")}))
            else:
                warnings.append(Msg("cr_dying", name=escape_typed(who[0])))
        for iid, who, hp, keys in states.unfit_all(svc, campaign, pulp=_pulp(after)):
            subjects.append((iid, hp, keys))
            warnings.append(Msg("cr_remove", name=escape_typed(who[0]),
                                mark={c: names_text(keys, c) for c in ("en", "zh")}))
    if "mythos_hardened" in changed and after["mythos_hardened"]:
        for iid, name in hardened.candidates(svc, campaign):
            subjects.append(iid)
            warnings.append(Msg("cr_mark", name=escape_typed(name)))
    if changed.intersection({"pulp_low_hp", "pulp_talents", "skill_cap"}):
        warnings.append(Msg("cr_finish"))
    return Check(tuple(warnings), bool(subjects), block, subjects=tuple(subjects))


def creation_logs(tx, cid, before, count):
    """Only a log toggle supplies a reason on the rules event. The JSON omits this preference."""
    rows = tx.execute("SELECT reason FROM events WHERE campaign_id=? AND kind='rules' "
                      "ORDER BY event_id DESC LIMIT ?", (cid, count)).fetchall()
    enabled = before["creation_log"]
    for (reason,) in reversed(rows):
        if reason:
            enabled = not enabled
        yield {"creation_log": enabled}
    for _ in range(count - len(rows)):
        yield {"creation_log": enabled}


def switches():
    return Rules(SWITCHES, check, rules.from_json, adjust, creation_logs, "cr_sheets_warning")
