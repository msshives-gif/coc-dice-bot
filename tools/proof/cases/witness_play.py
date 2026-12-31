"""Five attempts per play control. The two branches use independent databases."""
from cases import _coc_combat, _coc_luck, _coc_pulp, _coc_rolls, _coc_tables, _coc_wounds
from cases._coc_ways import offers, run


# Run a quarantined set with register(add, include_findings=True) during investigation.
# Keep its original assertions. The group gate also checks the exact identity of each gap.
FINDINGS = {
    "rolls.reopen.std": "defence in depth, private button: another player opens the push form",
    "rolls.reopen.pulp": "defence in depth, private button: another player opens the push form",
    "rolls.more.reopen.pulp_zh": "defence in depth, private button: another player opens the Keeper’s loss form",
    # Harness-joined Luck pages lack a restart key. Discord cannot deliver
    # the other player's private press. The actual Offers arrows run below.
    "luck.next.pulp": "harness only, no restart route and no owner check (defence in depth)",
    "luck.previous.pulp": "harness only, no restart route and no owner check (defence in depth)",
    "combat.soak.pulp": "live, mild: no reopen button after restart. Forged submit misdiagnosed (defence in depth)",
    "wounds.repost.std": "double tap only, before the view stops: two recovery posts",
    # These three offers fail only in one state. The same identities still
    # require all five checks on an eligible hit or a finished character.
    "tables.draft_eye.pulp": "live, explained: talent offered to an unfinished character",
    "tables.draft_will.pulp": "live, explained: talent offered to an unfinished character",
    "pulp.already_covered.pulp": "live, explained: no damage left on the offered hit",
    "pulp.casting.pulp": "live: every repeat rerolls the effect",
}


def sets():
    groups = {}

    def show(name, source, step, action, caption, who, effect, *, std=False, zh=False, fields=None,
             feed=(), other=None, alternate=None):
        # Either roller may settle a personal contest. In that case third challenges
        # and the other roller has a separate outcome check. On an invitation the
        # starter must be refused and both other seated players can answer.
        other = other or ("hero" if who == "peer" else "peer")
        setup = source, step, std, zh
        previous, checks = groups.setdefault(name, (setup, []))
        assert previous == setup
        checks.append((action, caption, who, effect, fields, feed, other, alternate))

    for family in (_coc_rolls, _coc_luck, _coc_combat, _coc_wounds, _coc_pulp, _coc_tables):
        family.register(show)

    def after(parent, name, action, label, effect, *, recovered=False, **kw):
        (source, step, std, zh), checks = groups[parent]
        previous = checks[0]
        who = kw.pop("who", previous[2])
        show(name, (source, step, previous, recovered), None, action, label, who, effect, std=std, zh=zh, **kw)

    from cases._coc_followups import register
    register(after)
    return groups


def register(add, include_findings=False):
    add("luck.offers.next", offers, -1)
    add("luck.offers.previous", offers, -2)
    groups = sets()
    assert FINDINGS.keys() <= groups.keys()
    for name, ((source, step, std, zh), checks) in groups.items():
        if name in FINDINGS and not include_findings:
            continue
        for way in ("used", "fresh", "alternate"):
            if way == "alternate" and not checks[0][-1]:
                continue
            add(name + "." + way, run, source, step, checks, way, std=std, zh=zh)
