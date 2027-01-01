"""Keeper command switches at the pre-rules-screen interface."""
from cases._coc_effects import facts, messages
from cases._coc_ways import send


async def switches(g):
    svc = g.r.CampaignService(g.db)
    other, = g.db.execute("SELECT campaign_id FROM campaign_records WHERE campaign_id<>?", (g.cid,)).fetchone()
    untouched = svc.channel_rules(other)
    choose = g.r.play.choice
    options = dict(critical_max=4, fumble=choose("only_100"), luck_spending=False,
                   luck_cap=choose(10), other_rulesets=True, skill_cap=67, talent_pick=choose("player"),
                   improvement=choose("failure"), packages=False, age=False, modern=True,
                   mythos_hardened=True, creation_log=False)
    if not g.standard:
        options.update(talents=3, certain_death=False, halve_sanity=False, fumble_cost=choose(25), low_hp=True)
    for who in ("peer", "assistant"):
        g.require_player("peer")
        row = await send(g, dict(command="keeper rules", options={"critical_max": 4}), who, ())
        assert not row["facts"] and not row["dice"]
        assert all(m["private"] and m["to"] == who and not m.get("controls") for m in messages(row))
    before, _ = svc.channel_rules(g.cid)
    await g.keep("rules", **options)
    version, rules = svc.channel_rules(g.cid)
    assert version == before + 1, g.line
    mapping = dict(other_rulesets="allow_other_ruleset", improvement="improvement_on", packages="experience_packages",
                   age="age_modifiers", modern="modern_game", talents="pulp_talents", certain_death="pulp_avoid_death",
                   halve_sanity="pulp_halve_san", fumble_cost="pulp_fumble_cost", low_hp="pulp_low_hp")
    for key, value in options.items():
        assert getattr(rules, mapping.get(key, key)) == getattr(value, "value", value), key
    assert any(not m.get("private") and ("Lamp" if g.standard else "Masks") in str(m) for m in g.line["messages"])
    await g.restart()
    assert svc.channel_rules(g.cid) == (version, rules)
    await g.keep("rules", ruleset=choose("pulp" if g.standard else "coc7e"), creation_log=True)
    changed, switched = svc.channel_rules(g.cid)
    assert changed == version + 1 and switched.ruleset == ("pulp" if g.standard else "coc7e") and switched.creation_log
    assert svc.channel_rules(other) == untouched


async def visibility(g):
    g.setup.append(["reserves"])
    g.game.prepare(g, g.setup[-1:])
    hero = g.reader.ids.get("hero", g.iid["hero"])
    cid = g.reader.ids.get("campaign", g.cid)
    for quiet in (True, False):
        for command, options in (("adjust", dict(mp="-1")), ("change", dict(what="CON", value="+2"))):
            row = await send(g, dict(command="keeper " + command, options=dict(
                investigator=g.name["hero"], quiet=quiet, **options)), "keeper", ())
            public = [m for m in messages(row) if not m.get("private")]
            assert bool(public) != quiet and all(m["channel"] == g.ch for m in public)
            field, amount = ("mp", -1) if command == "adjust" else ("CON", 2)
            assert [(e["campaign"], e["hero"], e["field"], int(e["newValue"]) - int(e["oldValue"]))
                    for e in facts(row, "history")] == [(cid, hero, field, amount)], row


def register(add):
    for std in (True, False):
        for zh in (True, False):
            for function in (switches, visibility):
                add("keeper.rules." + function.__name__ + (".std" if std else ".pulp") + ("_zh" if zh else ""),
                    function, std=std, zh=zh)
