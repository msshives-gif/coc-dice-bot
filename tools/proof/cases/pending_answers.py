"""One real opening per stored decision, crossed with different delivery histories."""
from dataclasses import dataclass
from types import SimpleNamespace


@dataclass
class Answer:
    posts: object
    key: str | int
    who: object = "hero"
    feed: tuple = ()
    index: int | None = None
    fields: dict | None = None
    confirm: bool = False

    async def send(self, g, actor):
        if self.key == "form":
            return await g.submit(self.posts, actor, self.feed, **self.fields)
        if self.index is not None:
            return await g.option(self.posts, self.key, self.index, actor, self.feed)
        return await g.press(self.posts, self.key, actor, feed=self.feed)


async def wounds(g, kind):
    r, k = g.r, g.r.K
    if kind in ("con.dying", "con.standard", "con.hourly"):
        post = await r.initial(g, "dying")
        if kind == "con.hourly":
            post = await r.heal(g)
            await g.keep("day")
        return Answer(post, "con_button", feed=r.dice(21))
    if kind in ("con.wound", "con.major", "wake", "week", "conscious", "round"):
        hit = await g.cmd("adjust", hp="-6" if g.standard else "-12")
        if kind.startswith("con."):
            return Answer(hit, "con_button", feed=r.dice(75))
        post = await g.press(hit, "con_button", feed=r.dice(85))
        if kind == "wake":
            return Answer(await r.heal(g), "wake_button", k)
        if kind == "week":
            menu = await g.press(await g.keep("recovery"), "~Bob", k)
            return Answer(menu, "select", k, r.dice(22)+(2, 3), index=1)
        if kind == "conscious":
            return Answer(post, "conscious_button", confirm=True)
        ask = await g.press(post, "conscious_button")
        return Answer(await g.press(ask, "confirm_button"), "fall_button")
    if kind == "san.roll":
        dying = await r.initial(g, "dying")
        ask = await g.press(dying, "avoid_button")
        return Answer(await g.press(ask, "confirm_button", feed=(3,)), "san_button", feed=r.dice(45))
    if kind in ("heal", "heal.again"):
        await g.cmd("adjust", hp="-4")
        await g.cmd("adjust", hp="-3", who="third")
        if kind == "heal.again":
            await r.heal(g)
        roll = await g.check("First Aid", 30, "peer")
        menu = await g.press(roll, "heal_button", "peer")
        if kind == "heal":
            return Answer(menu, "select", "peer", (2,), index=1)
        return Answer(await g.option(menu, "select", who="peer"), "~Heal anyway", "peer", (2,))
    if kind.startswith("fatal."):
        await r.initial(g, "dying")
        failed = await g.check("First Aid", 80, "peer")
        form = await g.press(failed, "push_button", "peer")
        pushed = await g.submit(form, "peer", r.dice(90), line="Try surgery")
        menu = await g.press(pushed, "fatal_button", "peer")
        if kind == "fatal.pick":
            return Answer(menu, "select", "peer", index=0)
        return Answer(await g.option(menu, "select", who="peer"), "die", k)
    if kind == "rest":
        await g.cmd("adjust", hp="-4")
        return Answer(await g.keep("day"), "rest_button", k)
    if kind == "typed.zero":
        return Answer(await r.question(g, "zero", {}), "kill", k)
    if kind == "magic":
        return Answer(await r.question(g, "shortfall", {}), "pay")
    if kind == "tough":
        return Answer(await r.question(g, "tough", {}), "confirm_button")
    if kind in ("receipt", "spend"):
        g.talent("tough_guy")
        if kind == "spend":
            return Answer(await g.cmd("pulp talent_luck", "tough_guy"), "confirm_button")
        return Answer(await r.pay_tough(g), "soak_button",
                      fields=dict(damage="8", off="5"))
    g.talent("insane_constitution")
    if kind == "typed.resist":
        return Answer(await g.cmd("adjust", hp="-7"), "resist")
    if kind == "preview":
        return Answer(await g.cmd("pulp wound", 7, False), 0)
    return Answer(await g.cmd("pulp wound", 7), "take")


async def combat(g, kind):
    r, k = g.r, g.r.K
    if kind == "damage.zero":
        return Answer(await r.question(g, "killing", {}), "kill", k)
    if kind == "damage.resist":
        return Answer(await r.question(g, "constitution", {}), "resist")
    if kind.startswith("damage."):
        route = {"damage.ring": "blast", "damage.auto": "sweep", "damage.hits": "shots"}.get(kind, "single")
        post = await r.attack(g, route)
        if kind == "damage.armour":
            return Answer(await g.press(post, "armour_button", k), "form", k, fields=dict(points="2"))
        menu = await g.press(post, "apply_button", k)
        if kind in ("damage.post", "damage.target"):
            return Answer(menu, "select", k, index=1)
        choice = await g.option(menu, "select", index=1, who=k)
        if kind == "damage.ring":
            return Answer(choice, "~Half", k)
        return Answer(choice, "select", k, index=1)
    if kind == "bonus":
        roll = await g.check("65", 33, k, weapon="list:blackjack")
        return Answer(await g.press(roll, "damage_buttons.0", k), "form", k, (3, 2), fields=dict(bonus="1D4"))
    if kind == "npc":
        return Answer(await r.npc_form(g), "form", k, (3,), fields=dict(formula="d6", impales=True, last_bonus=False))
    if kind == "tie":
        roll = await r.opposed(g, "Brawl", 4, "Brawl", 5, weapon="Kitchen knife")
        return Answer(roll, "luck_button", "peer")
    if kind in ("swap", "defence"):
        roll = await r.opposed(g, "Brawl", 34, "45", 4, k, weapon="Club")
        return Answer(roll, "~Fought back" if kind == "defence" else "~The other side attacked", k)
    if kind == "run.verdict":
        return Answer(await r.augmented_shot(g), "~Hit", k)
    if kind == "run.end":
        g.talent("insanely_hard_to_hit")
        return Answer(await g.check("Dodge", 11, extra=(1,), declare="insanely_hard_to_hit"), "~End of fight")
    if kind == "injury":
        g.talent("insane_constitution")
        return Answer(await g.press(await r.injury(g), "~Apply", k), "take")
    return Answer(await r.injury(g), "~Apply", k)


async def rolls(g, kind):
    r, k = g.r, g.r.K
    if kind == "tick":
        return Answer(await g.check("Spot Hidden", 35), "tick_button")
    if kind == "luck":
        return Answer(await r.question(g, "luck", {}), "option_buttons.1")
    if kind == "push":
        form = await g.press(await g.check("Spot Hidden", 88), "push_button")
        return Answer(form, "form", feed=r.dice(45), fields=dict(line="Look behind the curtain"))
    if kind == "roll.effect":
        g.talent("power_lifter")
        return Answer(await g.check("STR", 99), "apply_buttons.0", feed=(2,))
    if kind == "roll.bout":
        g.talent("insane_recall")
        roll = await g.check("EDU", 90, extra=(8,), declare="insane_recall")
        return Answer(roll, "bout_buttons.0", k, (3, 4))
    if kind == "talent":
        roll = await r.question(g, "effect", {})
        await g.press(roll, "pick_buttons.bonus_die", k)
        return Answer(roll, "roll_with_button", feed=(5, 4, 2))
    if kind == "psychic.amount":
        choice = await g.cmd("pulp talent_add", "psychic_power", r.play.choice("pulp"))
        await g.option(choice, 0, index=4)
        g.skill("Telekinesis", 55)
        roll = await g.check("Telekinesis", 25)
        return Answer(await g.press(roll, "psychic_button"), "form", fields=dict(amount="3"))
    if kind == "psychic.hit":
        g.talent("insane_constitution")
    await r.divination(g)
    await g.press(g.posts, "confirm_button")
    roll = await g.check("Divination", 30)
    if kind == "psychic.pay":
        return Answer(roll, "psychic_button", feed=(6,))
    pay = await g.press(roll, "psychic_button", feed=(6,))
    if kind == "psychic":
        return Answer(pay, "con_button", feed=r.dice(20))
    return Answer(await g.press(pay, "con_button"), "take", feed=r.dice(20))


async def sanity(g, kind):
    r, k = g.r, g.r.K
    if kind == "san.talent":
        roll = await g.check("SAN", 90)
        form = await g.press(roll, "sanity_button", k)
        loss = await g.submit(form, k, loss="0/10", creature="")
        await g.press(loss, "~The Mythos", k)
        await g.keep("change", g.name["hero"], "Cthulhu Mythos", "6")
        await g.press(await g.press(loss, "reduce_button"), "confirm_button")
        ask = await g.option(await g.panel(True), "revert_select", who=k)
        return Answer(await g.press(ask, "confirm_button", k), "~insane talent", k, (4,))
    if kind == "party":
        readout = await g.keep("party", "SAN")
        form = await g.press(readout, "loss_button", k)
        await g.submit(form, k, loss="1/1D6", creature="")
        return Answer(await g.press(readout, "all_button", k), "roll_button", feed=r.dice(35))
    if kind == "belief":
        await g.keep("change", g.name["hero"], "Believer", "no")
        await g.cmd("character skill", "Cthulhu Mythos", 3, g.name["hero"])
        return Answer(await g.press(await g.edit(), "belief_button"), "confirm_button")
    if kind == "belief.first":
        return Answer(await r.loss(g), "~First-hand", k)
    if kind == "belief.luck":
        return Answer(await r.question(g, "belief", {}), "~Convert", k)
    if kind == "loss":
        return Answer(await g.press(await g.check("SAN", 89), "sanity_button", k), "form", k,
                      (4,), fields=dict(loss="1/1D6", creature=""))
    if kind == "reduce":
        return Answer(await r.question(g, "reduce", {}), "confirm_button")
    if kind == "bout":
        return Answer(await r.question(g, "bout", {}), "over_button", k)
    if kind == "amnesia":
        table = await g.cmd("pulp table", r.play.choice("bout_summary"), g.name["hero"], who=k, feed=(1, 3))
        return Answer(table, "crisis_button", feed=r.dice(20))
    if kind == "table.mark":
        return Answer(await r.table(g, "bout"), "condition_button", k)
    if kind.startswith("table"):
        if kind == "table.hit":
            g.talent("insane_constitution")
            return Answer(await g.press(await r.table(g, "casting"), "apply_button", k), "take")
        return Answer(await r.table(g, "casting"), "apply_button", k)
    if kind == "recovery":
        return Answer(await r.question(g, "day", {}), 0, k)
    if kind == "therapy.month":
        return Answer(await r.question(g, "month", {}), "go", k)
    if kind.startswith("therapy"):
        await g.cmd("adjust", who="peer", san="-5")
        await g.check("INT", 30, "peer", (7,))
        roll = await g.check("Psychoanalysis", 65)
        menu = await g.press(roll, "therapy_button", k)
        if kind == "therapy":
            return Answer(menu, "select", k, index=1)
        await g.option(menu, "select", 1, k)
        await g.keep("day")
        return Answer(await r.buy(g, roll), "treat_button", feed=(2,))
    if kind in ("develop", "self_help"):
        await g.cmd("adjust", san="-3")
        phase = await g.keep("development")
        if kind == "develop":
            return Answer(phase, "~Ada")
        return Answer(await g.press(phase, "~Ada"), "~Self-help", feed=r.dice(20)+(2,))
    post = await g.cmd("adjust", san="-5")
    if kind == "int":
        return Answer(post, "~Roll INT", feed=r.dice(30)+(4,))
    post = await g.check("INT", 30, extra=(4,))
    if kind == "mythos":
        return Answer(post, "~The Mythos", k)
    if kind == "san.bout":
        return Answer(post, "~real time", k, (3, 4))
    return Answer(await g.press(post, "~insane talent", k, feed=(4,)), "~Add")


async def membership(g, kind):
    r, k = g.r, g.r.K
    if kind == "campaign.leave":
        return Answer(await g.cmd("campaign leave"), "confirm_button")
    if kind == "campaign.remove":
        return Answer(await g.keep("remove", member(g)), "confirm_button", k)
    if kind == "campaign.end":
        return Answer(await g.keep("end"), "confirm_button", k)
    if kind == "campaign.luck":
        return Answer(await g.keep("luck_recovery"), "confirm_button", k)
    if kind == "join":
        await r.travel(g, "pending", False)
        return Answer(await g.option(await g.keep("panel"), "requests", who=k), 0, k)
    if kind == "join.offer":
        await g.leave()
        page = await r.numbers(g, await g.submit(await g.cmd("character create"), **r.BIO), "manual")
        offer = await g.press(await g.press(page, "finish_button"), 0)
        return Answer(offer, "join_button")
    if kind == "console":
        return Answer(await r.question(g, "console", {}), "confirm_button", k)
    button, fields = r.console_forms[kind.split(".")[1]]
    return Answer(await g.press(await g.panel(), button, k), "form", k, fields=fields)


async def personal(g, kind):
    r = g.r
    if kind in ("personal", "undo"):
        await r.initial(g, "dying")
    await g.leave()
    g.ch = r.rs.LOUNGE
    if kind == "personal.heal":
        await g.cmd("adjust", hp="-7")
        return Answer(await g.check("First Aid", 23), "heal_button", feed=(2,))
    if kind == "personal.luck":
        await g.cmd("pulp recover")
        return Answer(await g.cmd("pulp recover"), "confirm_button")
    post = await g.cmd("adjust", hp="-4")
    if kind == "undo":
        return Answer(await g.press(post, "kill"), "undo")
    return Answer(post, "kill")


async def sheet(g, kind):
    r = g.r
    if kind == "sheet.resources":
        await g.leave()
        return Answer(await g.press(await g.edit(), "resources_button"), "form", fields=dict(hp_input="6"))
    if kind == "sheet.skill":
        return Answer(await g.press(await g.edit(), "skill_button"), "form",
                      fields=dict(skill_input="Listen", value_input="63"))
    page = await g.submit(await r.new_sheet(g, "free"), **r.BIO)
    if kind == "sheet.ruleset":
        return Answer(await g.press(page, "rules_button"), "confirm_button")
    if kind == "sheet.characteristics":
        return Answer(await r.edit_form(g, page, "chars1"), "form", fields=dict(STR="55", DEX="60"))
    if kind == "sheet.roll":
        return Answer(await r.characteristics(g, page), "roll_button", feed=r.ROLLS)
    if kind == "sheet.method":
        return Answer(await g.form(await r.characteristics(g, page), "quick_fire_button", box=r.QUICK[g.standard]), "save_button")
    page = await r.numbers(g, page, "manual")
    if kind == "sheet.finish":
        return Answer(await g.press(page, "finish_button"), 0)
    age = await g.press(page, "creation_button")
    age = await g.form(age, "age_buttons.ag_btn_age", age_input="45")
    split = await g.form(age, "age_buttons.ag_btn_split", STR="2", CON="2", DEX="1")
    if kind == "sheet.step":
        return Answer(split, "age_buttons.ag_btn_save", feed=(99, 3, 10))
    await g.press(split, "age_buttons.ag_btn_save", feed=(99, 3, 10))
    return Answer(await g.form(await g.edit(r.HERO), "bio_button", age_input="25"), 0)


def member(g, player="hero"):
    return SimpleNamespace(id=g.uid(player), bot=False)


async def rejoin(g, kind):
    # Follow the selected patient, opponent or victim through the roster change.
    if kind in ("heal", "damage.post", "damage.target", "damage.ring", "damage.auto", "damage.hits"):
        player = "third"
    elif kind in ("tie", "therapy", "therapy.month", "therapy.recorded", "damage.armour"):
        player = "peer"
    else:
        player = "hero"
    user = member(g, player)
    ask = await g.keep("remove", user, reason="Break")
    if ask.has("confirm_button"):
        await g.press(ask, "confirm_button", g.r.K)
    await g.keep("panel")
    await g.keep("invite", user)
    await g.cmd("campaign join", g.name[player], who=player)
    await g.keep("panel")
    await g.keep("sheet", g.name[player])


async def exercise(g, opener, kind, mode):
    r = g.r
    answer = await opener(g, kind)
    place = g.ch
    g.ch = r.rs.LAMP_CH if g.standard else r.rs.TABLE
    await g.keep("panel")
    if mode == "rejoin":
        if opener is personal or kind in ("sheet.resources", "join.offer"):
            # These decisions require a free investigator. Join before removing.
            await g.keep("invite", member(g))
            await g.cmd("campaign join", g.name["hero"])
            await g.keep("panel")
        await rejoin(g, kind)
    g.ch = place
    who = answer.who
    wrong = "third" if kind != "party" else 987654321123456789
    if mode == "restart":
        if kind in ("amnesia", "table", "table.mark", "table.hit"):
            await g.restart()
            await g.dead(answer.posts, answer.key, who, True, components=True, feed=answer.feed)
            await g.dead(answer.posts, answer.key, who, True, components=True)
            await g.keep("panel")
            return
        if kind == "sheet.finish":
            # Recovery verifies the original message and asks again. Answer the fresh question below.
            await g.restart()
            post = await g.dead(answer.posts, answer.key, who, True, components=True)
        else:
            if kind == "loss":
                fields = dict(loss="1/1D6", creature="Paper star")
                await g.restart()
                post = await g.dead(answer.posts, answer.key, who, True, components=True, fields=fields)
                receipt, = g.line["messages"]
                assert receipt["private"] and receipt["to"] == "keeper" and post.has("~Reopen")
                assert "0/1D6 · 1/1D6" in receipt["content"] and "Creature (optional) · Paper star" in receipt["content"]
            else:
                post = await g.restart(answer.posts, answer.key, who)
        if kind == "join.offer":
            assert "Request sent. A Keeper of **Masks**" in str(g.line["messages"])
            assert not post.has("join_button")
            assert sum(m.get("to") == "everyone" for m in g.line["messages"]) == 1
            from unittest.mock import patch
            with patch.object(g, "emit", wraps=g.emit) as emitted:
                await g.dead(answer.posts, answer.key, who, True, components=True)
            receipt, = g.line["messages"]
            assert receipt["private"] and receipt["to"] == "hero" and not emitted.call_args.args[0]["facts"]
            assert "Your request is already waiting for a Keeper of **Masks**." in receipt["content"]
            await g.keep("panel")
            return
        if kind == "sheet.characteristics":
            assert post.has("~STR, CON, SIZ, DEX, APP") and post.has("bio_button")
            assert g.line["messages"][-1]["embeds"]
            step = await g.press(post, "characteristics_button", who)
            assert all(step.has(key) for key in ("roll_button", "arrange_button", "point_buy_button", "edit_select"))
            post = await g.press(step, "edit_select", who, "chars1")
        elif kind in ("sheet.resources", "sheet.skill"):
            button = {"sheet.resources": "resources", "sheet.skill": "skill"}[kind]
            post = await g.r.edit_form(g, post, button)
        elif kind in ("campaign.end", "campaign.remove", "campaign.leave", "tick"):
            # The first press already acted. Press the original button again for the settled reply.
            await g.dead(answer.posts, answer.key, who, True, components=True)
            g.ch = r.rs.LAMP_CH if g.standard else r.rs.TABLE
            await g.keep("panel")
            return
        if post.has("~Resume"):
            post = await g.press(post, "~Resume", who)
        if answer.key == "form" and post.has("~Reopen"):
            post = await g.press(post, "~Reopen", who)
        answer.posts = post
    if mode == "live":
        await answer.send(g, wrong)
    if answer.confirm:
        first = answer.posts.get(answer.key)
    result = await answer.send(g, who)
    if kind == "receipt" and any(isinstance(view, r.discord.ui.Modal) for view, _ in result.views):
        await g.submit(result, who, **answer.fields)
    if answer.confirm and result.has("confirm_button"):
        await g.press(result, "confirm_button", who)
    if mode == "live":
        if answer.confirm:
            await g.click(first, answer.key, who)
        else:
            await g.again(who, feed=answer.feed)
        # Use another Keeper for rulings, or a Keeper alongside the player.
        # On the party post a second invited player has an answer of their own.
        rival = r.A if who == r.K else r.K
        if kind == "party":
            rival = r.E
        await g.again(rival, feed=answer.feed)
    g.ch = r.rs.LAMP_CH if g.standard else r.rs.TABLE
    await g.keep("panel")
    if mode == "rejoin" and kind in ("con.dying", "con.standard", "con.hourly"):
        await g.check("CON", 23)
        await g.keep("panel")


def register(add):
    groups = (
        (wounds, """con.dying con.standard con.hourly con.wound con.major wake week conscious round san.roll
                    heal heal.again fatal.pick fatal.rule rest typed.zero magic tough receipt spend typed.resist
                    preview wound"""),
        (combat, """damage.zero damage.resist damage.armour damage.post damage.target damage.ring damage.auto
                    damage.hits bonus npc tie swap defence run.verdict run.end injury apply.injury"""),
        (rolls, """tick luck push roll.effect roll.bout talent psychic.amount psychic.pay psychic psychic.hit"""),
        (sanity, """party belief belief.first belief.luck loss reduce bout amnesia table.mark table.hit table
                    recovery therapy.month therapy therapy.recorded develop self_help int mythos san.bout san.add san.talent"""),
        (membership, """campaign.leave campaign.remove campaign.end campaign.luck join join.offer console
                        keeper.condition keeper.adjust keeper.change"""),
        (personal, "personal personal.luck personal.heal undo"),
        (sheet, """sheet.resources sheet.skill sheet.ruleset sheet.characteristics sheet.roll sheet.method
                   sheet.finish sheet.step sheet.undo_age"""),
    )
    standard = {"con.standard", "con.hourly", "con.major", "wake", "week", "fatal.pick", "fatal.rule",
                "damage.zero", "typed.zero", "therapy.recorded", "therapy.month", "therapy", "personal", "undo"}
    for mode in ("live", "restart", "rejoin"):
        for opener, kinds in groups:
            for kind in kinds.split():
                add(f"{mode}.{kind}", exercise, opener, kind, mode, std=kind in standard or opener is sheet)

