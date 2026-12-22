"""Reach the event writers, then try the same History as each member of the table."""
from types import SimpleNamespace


async def confirm(g, panel, who="hero", feed=()):
    return await g.press(panel, "confirm_button", who, feed=feed)


async def write(g, path):
    r, k = g.r, g.r.K
    name = g.name["hero"]
    if path == "found":
        g.ch = r.rs.LOUNGE
        await g.cmd("campaign create", "North Pier", who=k, ruleset=r.play.choice("pulp"))
        await g.keep("channel", True, target=g.channel(776655443322110099))
        await g.keep("rename", "East Pier")
        assistant = SimpleNamespace(id=776655443322110088, bot=False)
        await g.keep("assistant", assistant, True)
        await g.keep("assistant", assistant, False)
    elif path == "close":
        await g.keep("invite", SimpleNamespace(id=665544332211009988, bot=False))
        campaigns = await g.autocomplete("keeper panel", "campaign", "Masks", who=k)
        await confirm(g, await g.keep("end"), k)
        return campaigns[0]
    elif path == "deny":
        await g.leave()
        await g.cmd("campaign join", name)
        request = await g.option(await g.keep("panel"), "requests", who=k)
        await confirm(g, await g.press(request, 1, k), k)
    elif path == "low":
        await g.cmd("adjust", hp="-13")
        await g.keep("low_hp", name, True)
    elif path == "scratch":
        await g.cmd("adjust", hp="-7")
        await confirm(g, await g.cmd("pulp scratch"), feed=(3,))
        await g.cmd("pulp heal", r.play.choice("first_aid"), feed=(2,))
    elif path == "personal":
        await g.cmd("adjust", hp="-6")
        await g.leave()
        g.ch = r.rs.LOUNGE
        await g.cmd("pulp heal", r.play.choice("medicine"), feed=(2,))
        g.ch = r.rs.TABLE
    elif path == "round":
        hit = await g.cmd("adjust", hp="-12")
        stunned = await g.press(hit, "con_button", feed=r.dice(87))
        paid = await confirm(g, await g.press(stunned, "conscious_button"))
        more = await confirm(g, await g.press(paid, "next_button"))
        await g.press(more, "fall_button")
    elif path == "fatal":
        await r.initial(g, "dying")
        failed = await g.check("First Aid", 100, "peer")
        menu = await g.press(failed, "fatal_button", k)
        choice = await g.option(menu, "select", who=k)
        if choice.has("die"):
            await g.press(choice, "die", k)
    elif path == "power":
        pick = await g.cmd("pulp talent_add", "psychic_power", r.play.choice("pulp"))
        await g.option(pick, 0, index=1)
        await g.cmd("pulp talent_remove", "psychic_power")
        await g.keep("change", name, "Divination", "55")
        await r.push(g, await g.check("Divination", 85), 35)
    elif path == "insight":
        await g.keep("change", name, "talent Insane understanding", "add")
        await g.press(await g.cmd("pulp talents"), "used", k)
    elif path == "strength":
        await g.keep("change", name, "talent Power Lifter", "add")
    elif path == "refund":
        g.talent("heavy_hitter")
        result = await r.opposed(g, "Brawl", 4, "Brawl", 5, weapon="Kitchen knife")
        await confirm(g, await g.cmd("pulp talent_luck", "heavy_hitter"))
        await g.press(result, "swap_button", k)
    elif path == "award":
        await g.keep("adjust", name, luck="+49")
        panel = await g.keep("party", "Luck")
        await g.submit(await g.press(panel, "award_button", k), k, award="1D6")
        await g.press(await g.press(panel, "all_button", k), "roll_button", feed=(3,))
    elif path == "pow":
        await g.press(await g.check("Luck", 1), "pow_button", k, feed=(97, 5))
    elif path == "recall":
        g.talent("insane_recall")
        failed = await g.check("EDU", 90, extra=(8,), declare="insane_recall")
        await g.press(failed, "bout_buttons.0", k, feed=(3, 4))
    elif path == "crisis":
        for table, key in (("bout_real_time", "return_button"), ("bout_summary", "crisis_button")):
            result = await g.cmd("pulp table", r.play.choice(table), name, who=k, feed=(1, 4))
            await g.press(result, key, feed=r.dice(13))
    elif path in ("skip", "fail", "key"):
        await g.cmd("adjust", san="-10" if path == "key" else "-3")
        help_post = await g.press(await g.keep("development"), "~Roll my improvements: Ada")
        if path == "key":
            await g.press(help_post, "~Well-played", k)
            return
        await g.press(help_post, "~Skip self-help" if path == "skip" else "~Self-help", feed=r.dice(95))
    elif path == "retry":
        await g.cmd("adjust", san="-5")
        await r.push(g, await g.check("INT", 91), 22)
    elif path == "cap":
        await g.cmd("adjust", san="-5")
        onset = await g.check("INT", 20, extra=(4,))
        await g.keep("adjust", name, san="+59")
        await g.press(onset, "~The Mythos", k)
    elif path == "withdraw":
        await g.cmd("adjust", san="-5")
        onset = await g.check("INT", 20, extra=(4,))
        await g.press(onset, "~The Mythos", k)
        await confirm(g, await g.option(await g.panel(True), "revert_select", who=k), k)
    else:
        raise ValueError(path)


async def inspect_history(g, path):
    k = g.r.K
    campaign = await write(g, path)
    options = dict(campaign=campaign) if campaign else {}
    for lang in ("en", "zh"):
        if lang == "zh":
            for who in ("hero", "peer", k):
                await g.cmd("language", g.r.play.choice(lang), who=who)
        # The players try the entrance themselves and the Keeper's private control.
        for who in ("hero", "peer"):
            await g.cmd("keeper panel", who=who, **options)
        panel = await g.keep("panel", **options)
        panel = await g.press(panel, "~Refresh" if lang == "en" else "~\u5237\u65b0", k)
        key = "~Campaign history" if lang == "en" else "~\u56e2\u8bb0\u5f55"
        for who in ("hero", "peer", k):
            history = await g.press(panel, key, who)
        first = history
        while history.has("older_button") and not history.get("older_button")[2].disabled:
            history = await g.press(history, "older_button", k)
        if history.has("newer_button") and not history.get("newer_button")[2].disabled:
            await g.press(history, "newer_button", k)
        if first.has("revert_select") and lang == "zh":
            ask = await g.option(first, "revert_select", who=k)
            await confirm(g, ask, k)
            if path not in ("found", "close", "deny", "personal"):
                await g.cmd("adjust", mp="-1", reason="Lantern")
            await g.press(await g.keep("panel", **options), key, k)


def register(add):
    for path in ("found close deny low scratch personal round fatal power insight strength refund award pow "
                 "recall crisis skip fail key retry cap withdraw").split():
        add(path, inspect_history, path)

