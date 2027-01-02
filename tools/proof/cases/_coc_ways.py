"""Keep the published edition through a challenge, a repeat and real restart dispatch."""
import importlib
from pathlib import Path
import json
import re
from unittest.mock import patch

import screens
from cases._coc_outcomes import bind
from cases import _coc_effects as effects


# Explicit command and receipt paths exercised by _coc_routes.
PRIOR_DIRECTIONS = set(Path(__file__).with_name("coc_prior_directions.txt").read_text("utf8").splitlines())


class Reached(Exception):
    pass


async def reach(g, script, args, step):
    """Run a story only up to publication. Take the address from the actual offer,
    before an in-place edit can rebind a live item to a different edition.
    """
    perform = g.perform

    async def until(*a, **kw):
        result = await perform(*a, **kw)
        if g.n == step:
            raise Reached
        return result

    with patch.object(g, "perform", until):
        try:
            await script(g, *args)
        except Reached:
            return
    raise AssertionError((script, step))


def locate(g, action, caption):
    for kind, label in sorted(g.hits):
        if kind != "offered":
            continue
        p, e, i, callback, text, person = json.loads(label[8:])
        if callback == action and re.sub("⟨[^⟩]*⟩", "⟨⟩", text or "") == caption:
            return p, e, i, person
    raise AssertionError((action, caption))


def answer(g, target, fields=None, *, option=0, member=None):
    p, e, i, _ = target
    view, msg, items = g.views[p, e]
    if i is None:
        # A reused Modal object may now be bound to its second post.
        address = g.form_addresses[p, e].copy()
        data = dict(submit=address, fields=screens.form_inputs(view, fields))
    else:
        item = items[i]
        data = dict(press=g.editions[p, e, i].copy())
        if member is not None:
            data["choose"] = screens.choices(item, g.uid(member))
        elif hasattr(item, "options"):
            data["choose"] = screens.choices(item, item.options[option].value)
    return g.reader.ids.text(data)


def displayed(g, target):
    """Check the wire ID on the current message, not the old View's children."""
    p, e, i, _ = target
    _, message, _ = g.views[p, e]
    if i is None:
        return False  # a submitted modal isn't a persistent button
    custom_id = g.posted_ids[p, e, i]
    assert custom_id
    if message.view is None:
        return False
    current = max(version for post, version in g.views if post == p)
    return any(getattr(item, "custom_id", None) == custom_id and not item.disabled
               and g.posted_ids.get((p, current, index)) == custom_id
               and not g.editions[p, current, index]["disabled"]
               for index, item in enumerate(message.view.children))


def reenter(g, target, saved):
    fresh = answer(g, target, {})
    for part in ("fields", "choose"):
        if part in saved:
            fresh[part] = saved[part]
    return fresh


async def send(g, data, player, feed, *, old=False):
    action = data.copy()
    if old:
        address = action.pop("submit" if "submit" in action else "press")
        action.update(dead=address, old=True, components="index" in address, ready=False, replace=False)
    # Inspect the actual step delta, including event rows, before the next press.
    with patch.object(g, "emit", wraps=g.emit) as emitted:
        await g.perform(g.game.actor(g.r, player), action, feed)
        return emitted.call_args.args[0]


async def cost(g, which):
    # The old A/B setup accepted /adjust inside the command. Added stories
    # issue the confirmation as a separate interaction.
    await g.r.divination(g)
    await g.press(g.posts, "confirm_button")
    roll = await g.check("Divination", 30)
    bill = await g.press(roll, "psychic_button", feed=(6,))
    if which == "price":
        await g.press(roll, "luck_button")
    if which == "con_price":
        con = await g.press(bill, "con_button", feed=g.r.dice(60))
        await g.press(con, "luck_button")


async def console_reopen(g, kind):
    button, _ = g.r.console_forms[kind]
    await g.restart(await g.press(await g.panel(), button, g.r.K), "form", g.r.K)


async def party_warning(g):
    await g.r.initial(g, "dying")
    panel = await g.keep("party", "Luck")
    await g.press(panel, "pick", g.r.K, (str(g.iid["hero"]),))
    await g.press(panel, "picked_button", g.r.K)


async def morgan(g):
    # Same captions as phone_steps, on a finished investigator who can take the awards.
    await g.form(await g.edit(), "bio_button", name_input="Morgan")
    await g.cmd("pulp table", g.r.play.choice("random_talents"), "Morgan", who=g.r.K,
                feed=(2, 3, 3, 5, 4, 1, 1, 2))


async def pushed(g):
    await g.cmd("language", g.r.play.choice("both"))
    await g.r.push(g, await g.check("Spot Hidden", 75), 11)


async def crowded(g, pages=False):
    g.setup.append(["crowded_cast"])
    g.game.prepare(g, g.setup[-1:])
    post = await g.r.attack(g, "single")
    menu = await g.press(post, "apply_button", g.r.K)
    if pages:
        keeper = g.r.K
        await g.option(await g.press(menu, "~More targets", keeper), "select", 1, keeper)
        blast = await g.r.attack(g, "blast")
        for index in range(1, 11):
            await g.option(await g.press(blast, "apply_button", keeper), "select", index, keeper)
        await g.restart()
        await g.press(await g.detail(keeper), 2, keeper)


async def fatal(g):
    from cases import ledger_views

    await ledger_views.write(g, "fatal")
    keeper = g.r.K
    for who in ("hero", "peer", keeper):
        await g.cmd("language", g.r.play.choice("zh"), who=who)
    history = await g.press(await g.keep("panel"), "~团记录", keeper)
    ask = await g.option(history, "revert_select", who=keeper)
    await g.press(ask, "confirm_button", keeper)


def story(g, name):
    if name == "crowded_pages":
        return crowded, (True,)
    if name == "party_warning":
        return party_warning, ()
    if name in ("crowded", "fatal"):
        return (crowded if name == "crowded" else fatal), ()
    if name in ("morgan", "pushed"):
        return (morgan if name == "morgan" else pushed), ()
    family, suffix = name.split(".", 1)
    if family == "console_reopen":
        return console_reopen, (suffix,)
    if family == "cost":
        return cost, (suffix,)
    if family.isupper():
        case, = (c for c in g.r.cases if c[0] == name)
        return case[2], case[3]
    matches = []

    def select(key, script, *args, **options):
        if key == suffix:
            matches.append((script, args))

    importlib.import_module("cases." + family).register(select)
    match, = matches
    return match


async def prepare(g, source, step):
    from cases import rejoin_day

    if isinstance(source, str) and source.startswith("return."):
        from cases import witness_play
        (original, at, _, _), (control,) = witness_play.sets()[source[7:]]
        await prepare(g, original, at)
        return await g.detail(control[2], g.reader.ids.raw[f"r{step}"])
    if isinstance(source, tuple):
        # Continue just the successful path to a second screen.
        before, at, control, recovered = source
        await prepare(g, before, at)
        action, label, owner, _, fields, feed, *_ = control
        data = answer(g, locate(g, action, label), fields)
        if recovered:
            await g.restart()
        await send(g, data, owner, feed, old=recovered)
    else:
        script, args = (rejoin_day.reverted_loss, ()) if source == "reverted" else story(g, source)
        await reach(g, script, args, step)


async def run(g, source, step, checks, way):
    """Press exactly the original input. No code path after restart calls a retained callback."""
    from cases import rejoin_day

    if g.scenario.startswith(("witness_play.wounds.rejoin_", "witness_play.tables.rejoin_",
                              "witness_play.luck.rejoin_")):
        g.setup.append(["reserves"])
        g.game.prepare(g, g.setup[-1:])
    bilingual_damage = any(label.startswith("Roll damage:") and " / 掷伤害" in label for _, label, *_ in checks)
    if bilingual_damage or source == "return.combat.more.revolver.pulp_zh" or (source == "luck_offers.price.both" and step == 3):
        g.setup.append(["long_roll_numbers"])
        g.game.prepare(g, g.setup[-1:])
    if source == "return.wounds.more.heal.std_zh" or any("open:heal" in c[3] or "pulp_heal" in c[3] or "heal.again" in c[0] for c in checks):
        g.setup.append(["second_patient"])
        g.game.prepare(g, g.setup[-1:])
    await prepare(g, source, step)
    if source == "A.typed.both.late":
        assert not any("Apply Tough Guy" in (c.get("label") or "")
                       for m in g.line["messages"] for c in m.get("controls", ()))
    saved = []
    for action, label, owner, effect, fields, feed, other, alternate in checks:
        # Keep Check from before the revert, then bind Enter to the new edition.
        if source == "reverted" and saved:
            if g.lang == "zh":
                keeper = g.r.K
                history = await g.press(await g.panel(), "~记录", keeper)
                ask = await g.option(history, "revert_select", who=keeper)
                await g.press(ask, "confirm_button", keeper)
            else:
                await rejoin_day.revert_newest(g)
        target = locate(g, action, label)
        if source == "reverted" and saved:
            old = saved[0][0]["press"]
            assert target[0] == old["post"] and target[1] > old["edition"] and displayed(g, target)
        assert target[3] == owner or (target[3] == "!hero" and owner == "peer"), (label, target, owner)
        data = answer(g, target, fields)
        if "HealPickView._picked" in action:
            p, e, i, _ = target
            assert len(g.views[p, e][2][i].options) >= 2
            assert g.name["hero"] in data["choose"][0]["label"]
        # At weekly recovery the Keeper picks the dice and the roll belongs to Bob.
        roller = "hero" if "event:wound_recovery" in effect.split() else owner
        uid = str(g.uid(g.game.actor(g.r, roller)))
        hero = g.reader.ids.get("hero", g.iid.get(roller))
        saved.append((data, owner, feed, other, alternate, (effect, label, uid, hero, bind(g, label, data, effect))))

    if way == "alternate":
        for data, owner, feed, other, alternate, expected in saved:
            assert alternate and alternate != owner
            if alternate in g.players:
                g.require_player(alternate)
            row = await send(g, data, alternate, feed)
            # A damage ruling records the actual Keeper. A CON roll still belongs
            # to the wounded investigator even when the Keeper starts it.
            if any(part in expected[0] for part in ("armour:", "fact:defence", "fact:damage",
                                                     "fact:verdict", "fact:runEnd")):
                uid = str(g.uid(g.game.actor(g.r, alternate)))
                expected = (*expected[:2], uid, *expected[3:])
            effects.check(row, *expected)
        return

    if way in ("used", "copies"):
        loss_forms = []
        for data, owner, feed, other, _, expected in saved:
            g.require_player(other)
            assert other != owner
            effects.refusal(await send(g, data, other, feed))
            from cases._coc_again import require

            first = await send(g, data, owner, feed)
            effects.check(first, *expected)
            repeat = await send(g, data, owner, feed)
            effects.inert(repeat)
            if source == "reverted":
                effects.check(repeat, *expected)
            if source == "reverted" and way == "copies":
                # Both editions open the same loss. Obtain all copies before
                # submitting any, then allow only one application across them.
                loss_forms.extend((first, repeat))
            else:
                await require(g, first, repeat, way)
        if loss_forms:
            from cases._coc_again import follow_offers
            await follow_offers(g, loss_forms, set())
        if way == "copies":
            return

    previous = g.bot
    await g.restart()
    assert g.bot is not previous
    for data, owner, feed, other, _, expected in saved:
        address = data.get("press")
        message = g.views[address["post"], address["edition"]][1] if address else None
        public = message is not None and not message.flags.ephemeral
        challenge = await send(g, data, other, feed, old=True)
        public_cleanup(challenge)
        result = await send(g, data, owner, feed, old=True)
        # A stored action can legitimately update its public record or open a form.
        if public and not result["facts"] and not result["dice"] and result["messages"][0]["kind"] != "send_modal":
            public_cleanup(result)
        if way == "used":
            effects.inert(result)
            if source == "reverted":
                effects.check(result, *expected)
            if g.scenario == "witness_play.combat.roll_damage_club.std.used":
                receipt, = result["messages"]
                assert receipt["private"] and "already rolled" in receipt["content"]
                assert "Club" in receipt["content"] and "= **10**" in receipt["content"]
        else:
            await finish(g, result, data, owner, feed, expected)


def public_cleanup(result):
    """A dead press must leave the original post intact and answer only its presser."""
    assert not result["facts"] and not result["dice"]
    reply, = result["messages"]
    assert reply["kind"] == "send_message" and reply["private"] and reply["to"] == result["actor"]


def recovered(row, wanted):
    """Use only controls published by this reply, including a new edition of an old post."""
    for kind, description in row["coverage"]:
        if kind == "offered":
            p, e, i, _, label, person = json.loads(description[8:])
            if re.sub("⟨[^⟩]*⟩", "⟨⟩", label or "") in wanted:
                return p, e, i, person


async def finish(g, row, original, owner, feed, expected):
    effect, label, *_ = expected
    if row["dice"] or any(k.split("/")[0] not in {"decision", "waiting", "campaign"} for k in row["facts"]):
        return effects.check(row, *expected)
    if not effects.controls(row) and re.search(r"/rolls|/check|/keeper party|/keeper recovery|/pulp talents|restart|重启", effects.text(row), re.I):
        effects.inert(row)
        if g.scenario.startswith("witness_play.combat.follow.jam."):
            assert "/rolls roll:⟨r1⟩" in effects.text(row)
            await g.detail(owner, g.reader.ids.raw["r1"])
            assert "/pulp shrug_fumble" in str(g.line["messages"])
            bill = await send(g, dict(command="pulp shrug_fumble", options={}), owner, ())
            effects.check(bill, *expected)
            from cases._coc_waiting import check
            check(g, bill, "waiting.jam", {})
            return
        if g.scenario.startswith(("witness_play.rolls.follow.page", "witness_play.rolls.extra.pages.",
                                  "witness_play.rolls.extra.resume")):
            assert "/rolls" in effects.text(row)
            page = await g.detail(g.game.actor(g.r, owner))
            if label.startswith("Resume ("):
                number = int(re.search(r"\d+", label)[0])
                for _ in range(min(number - 1, 13 - number)):
                    page = await g.press(page, 2 if number <= 6 else 1, g.r.K)
            target = recovered({"coverage": g.hits}, {label})
            assert target and target[3] == owner, (label, g.hits)
            effects.check(await send(g, answer(g, target), owner, feed), *expected)
            return
        if g.scenario.startswith("witness_play.combat.follow.notice_soak."):
            assert "输入伤害" in effects.text(row)
            address, = [a for a in g.editions.values() if a.get("label") == "输入伤害"]
            receipt = await send(g, {"press": address}, owner, feed, old=True)
            target = recovered(receipt, {"输入伤害"})
            assert target and target[3] == owner
            opened = await send(g, answer(g, target), owner, feed)
            result = await submit(g, opened, owner, feed, saved=original["fields"])
            return effects.check(result, *expected)
        if g.scenario.startswith("witness_play.combat.follow.notice_stray."):
            assert "/rolls roll:⟨r2⟩" in effects.text(row)
            await g.detail(owner, g.reader.ids.raw["r2"])
            target = recovered({"coverage": g.hits}, {label})
            assert target and target[3] == owner, (label, g.hits)
            return effects.check(await send(g, answer(g, target), owner, feed), *expected)
        name = g.scenario.removeprefix("witness_play.").removesuffix(".fresh")
        assert name in PRIOR_DIRECTIONS, ("follow the directions before claiming recovery", name)
        from cases._coc_routes import follow
        return await follow(g, name, row, original, owner, feed, expected)

    async def press(target, result, *, retry=False):
        assert target, (label, effects.text(result))
        action = answer(g, target)
        if retry and "choose" in original and "choose" in action:
            action["choose"] = original["choose"]
        return await send(g, action, owner, feed)

    # A restarted editor returns to the weapons screen, one level above
    # magazine size. Its own Back button has a different destination.
    if effect.startswith(("ammo:", "reload:", "buttons:Weapons")) and recovered(row, {"Reload", "装填"}):
        row = await press(recovered(row, {"Reload", "装填"}), row)
        if "fields" not in original:
            row = await submit(g, row, owner, feed, fields={"#0": "18"})
            row = await press(recovered(row, {label}), row, retry=True)
        else:
            row = await submit(g, row, owner, feed, saved=original["fields"])
        return effects.check(row, *expected)

    # The control may live behind an intermediate Resume button. A recovered
    # question still needs its original answer, even if its caption changed.
    resumed = recovered(row, {"Resume", "继续"})
    if resumed:
        row = await press(resumed, row)
    if "fields" in original:
        opener = recovered(row, {"Reopen form", "重新打开表单", "Reduce with Luck"})
        if opener:
            row = await press(opener, row)
            row = await submit(g, row, owner, feed, saved=original["fields"])
        effects.check(row, *expected)
        if not opener and effects.controls(row):
            await follow_screen(g, row, owner, feed, expected)
        return

    names = {label}
    if label.startswith(("Check SAN loss", "查看理智损失（", "Enter Sanity loss", "输入理智损失（")):
        assert [m["kind"] for m in row["messages"]] == ["send_modal"]
        return effects.check(row, *expected)
    if not label:
        names.add("Spend Luck on a roll…")
    if " · #" in label:
        names.add(label.split(" · #")[0])
    if label.startswith("Tough Guy"):
        names.add("Tough Guy (10 Luck) · Target with talent")
    # A live Next button can remain on the *next* page. Test the stage
    # transition before operating the page again.
    target = recovered(row, names)
    if target and not effect.startswith("stage:"):
        paid_copy = g.scenario.startswith(("witness_play.combat.ignore_the_fumble_", "witness_play.combat.follow.jam."))
        if paid_copy:
            prompt = next(m for m in row["messages"] if m["post"] == target[0])
            assert prompt["private"] and ("Nothing was saved by this press" in prompt["content"] or "未保存" in prompt["content"])
        row = await press(target, row, retry=True)
        if "choose" in original and "choose" not in row["input"]:
            target = next((json.loads(v[8:]) for k, v in row["coverage"] if k == "offered"), None)
            assert target
            row = await press((*target[:3], target[-1]), row, retry=True)
        effects.check(row, *expected)
        if g.scenario.startswith("witness_play.combat.follow.jam."):
            from cases._coc_waiting import check
            check(g, row, "waiting.jam", {})
        if paid_copy:
            confirm = recovered(row, {"Confirm", "确认"})
            result = await press(confirm, row)
            receipt, = [m for m in result["messages"] if m.get("post") == prompt["post"]]
            assert receipt["private"] and not receipt["controls"]
            assert receipt["content"] in ("✅ Luck spent on roll #⟨r1⟩.", "✅ 已为检定 #⟨r1⟩ 花费幸运。")
            event, = effects.facts(result, "history")
            assert (event["kind"], event["oldValue"], event["newValue"]) == ("pulp_ignore_fumble", "50", "40")
            assert "saved nothing" not in receipt["content"] and "未保存" not in receipt["content"]
        return
    effects.check(row, *expected)
    if not resumed and effects.controls(row):
        await follow_screen(g, row, owner, feed, expected)


async def submit(g, row, owner, feed, *, fields=None, saved=None):
    forms = [json.loads(desc[8:]) for k, desc in row["coverage"] if k == "offered"]
    assert len(forms) == 1, ("expected one reopened form", forms, effects.text(row))
    p, e, i, _, title, person = forms[0]
    assert i is None, title
    data = answer(g, (p, e, None, person), fields or {})
    if saved is not None:
        data["fields"] = saved
    return await send(g, data, owner, feed)


async def follow_screen(g, row, owner, feed, expected):
    """The original action already opened its intended screen. Exercise it too."""
    effect, label, uid, hero, subject = expected
    if effect.startswith("form:"):
        kind = effect.split(":", 1)[1].split("|")[0]
        fields, outcome = {
            "Push": ({"line": "Try a different route"}, "push"),
            "Roll_against": ({"subject": "Dodge", "dice": "0"}, "opposed"),
            "Search": ({"#0": "pistol"}, "buttons:Back|返回"),
            "Armour": ({"points": "2"}, "armour:2"),
            "Magazine": ({"#0": "18"}, "reload:18"),
        }[kind]
        subject = bind(g, label, {}, outcome)
        result = await submit(g, row, owner, feed, fields=fields)
    else:
        if effect == "open:luck":
            target = recovered(row, {"Cancel", "取消", "Cancel / 取消"})
            outcome = "cancel:luck"
        elif effect.startswith("stage:") and effect != "stage:main":
            target = recovered(row, {"Back", "返回", "Back / 返回"})
            outcome = "stage:main"
        else:
            # These menus each have a distinct first choice in the fixture.
            first = effects.controls(row)[0]
            target = recovered(row, {first.get("label") or first.get("placeholder") or ""})
            outcome = {
                "open:damage.target": "answer_target",
                "open:table.hit": "answer:ignore zero:2",
                "stage:main": "dice fact:roll answer:selected",
                "reload:6": "ammo:6",
                "menu": "roll:CON event:wound_recovery hp:2",
                "result:Luck_roll": "result:Luck_roll",
            }.get(effect, "event:condition_add")
        assert target, (label, effect)
        if effect == "open:table.hit" and owner == "keeper" and target[3] == "hero":
            # A Keeper may apply the hit, but the resistance roll belongs to the victim.
            assert first.get("label") == "掷体质 · 疯狂体质"
            uid = str(g.uid("hero"))
            outcome = "roll:CON hp:-1 answer:resist"
        if outcome == "answer_target":
            if label.startswith("结算"):
                outcome = "open:damage.auto"
            elif " / " in label:
                outcome += " hp:-11"
            elif g.standard:
                outcome += " hp:-7"
            else:
                outcome += " hp:-8,-6,-5"
        action = answer(g, target)
        subject = bind(g, label, action, outcome)
        result = await send(g, action, owner, feed)
    effects.check(result, outcome, label, uid, hero, subject)


async def offers(g, direction):
    """Generate distinct saved questions on one roll, through real commands."""
    await g.cmd("adjust", hp="-1")
    roll = await g.check("First Aid", 31, "peer")
    for _ in range(6):
        await g.cmd("adjust", hp="-1")
        await g.press(roll, "~Heal", "peer")
    page = await g.detail("peer", 1)
    view = page.get(direction)[0]
    assert type(view).__name__ == "Offers" and view.paged and view.page_key
    assert len(view.children) == 6
    await g.restart()
    result = await g.dead(page, direction, "peer", True, components=True)
    second = result.get(-1)[0]
    assert second is not view and second._page == 1
    assert sum(hasattr(item, "options") for item in second.children) == 2
    back = await g.press(result, -2, "peer")
    assert back.get(-1)[0]._page == 0
    assert sum(hasattr(item, "options") for item in back.get(-1)[0].children) == 4
