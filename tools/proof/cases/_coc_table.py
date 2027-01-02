"""Five presses on a campaign screen, keeping the original edition and inputs."""
from dataclasses import dataclass
import re

from cases import _coc_effects as effects, _coc_findings as defects
from cases._coc_changes import changes
from cases._coc_ways import answer, locate, prepare, recovered, send, submit


@dataclass
class Choice:
    outcome: str
    index: int = 0
    member: int | None = None


def sets():
    from cases import _coc_campaign, _coc_keeper

    groups = {}

    def show(name, source, step, action, caption, outcome, *, who="keeper", other="peer",
             alternate=None, std=False, zh=False, fields=None, feed=(), index=0, member=None):
        suffix = (".std" if std else ".pulp") + ("_zh" if zh else "")
        setup = source, step, std, zh
        previous, checks = groups.setdefault(name + suffix, (setup, []))
        assert previous == setup and (not checks or checks[0][-1] == alternate), name
        checks.append((action, caption, who, Choice(outcome, index, member), fields, feed, other, alternate))

    _coc_campaign.register(show)
    _coc_keeper.register(show)
    from cases import _coc_keeper_rules
    _coc_keeper_rules.register_controls(show)
    from cases import _coc_f5
    _coc_f5.register(show)
    from cases import _coc_waiting
    _coc_waiting.register(show)
    from cases import _coc_lists
    _coc_lists.register(show)
    from cases import _coc_restored
    _coc_restored.register(show)
    return groups


FINDINGS = {name: defects.REASONS[code] for name, (code, _) in defects.EXPECTED.items() if code == "R1" and not name.startswith("creation.")}


def register(add, include_findings=False):
    from cases import _coc_f5
    _coc_f5.stories(add)
    from cases import _coc_campaign, _coc_keeper, _coc_keeper_rules
    _coc_keeper_rules.register(add)
    for std in (False, True):
        from cases import _coc_lists, _coc_waiting
        for zh in (False, True):
            suffix = ("std" if std else "pulp") + ("_zh" if zh else "")
            add("keeper.party.proxy." + suffix, _coc_keeper.proxy, std=std, zh=zh)
        add("waiting.rolls." + ("std" if std else "pulp"), _coc_waiting.rolls, std=std)
        add("lists.exchange." + ("std" if std else "pulp"), _coc_lists.exchange, std=std)
        add("campaign.commands." + ("std" if std else "pulp"), _coc_campaign.commands, std=std)
    from cases._coc_again import COPIES
    groups = sets()
    assert FINDINGS.keys() <= groups.keys()
    for name, ((source, step, std, zh), checks) in groups.items():
        for way in ("used", "fresh", "alternate", "copies"):
            if way == "copies" and name not in COPIES:
                continue
            if way != "alternate" or checks[0][-1]:
                if source in (_coc_f5.five, _coc_keeper_rules.five):
                    add(name + "." + way, source, checks[0], way, std=std, zh=zh)
                    continue
                skip = None if include_findings else quarantine(name)
                if not (way == "fresh" and skip == "fresh after a restart"):
                    add(name + "." + way, run, source, step, checks, way, skip, std=std, zh=zh)


def quarantine(name):
    if name in FINDINGS:
        return defects.WAYS[defects.EXPECTED[name][0]]


def check(g, row, outcome, data):
    from cases import _coc_campaign

    if outcome.startswith(("keeper.", "party.")):
        from cases import _coc_keeper
        return _coc_keeper.check(g, row, outcome, data)
    effects.messages(row)
    if outcome.startswith("restored."):
        from cases import _coc_restored
        return _coc_restored.check(g, row, outcome, data)
    if outcome.startswith("lists."):
        from cases import _coc_lists
        return _coc_lists.check(g, row, outcome, data)
    if outcome.startswith("waiting."):
        from cases import _coc_waiting
        return _coc_waiting.check(g, row, outcome, data)
    _coc_campaign.check(g, row, outcome, data)


def inert(row, hidden=None):
    # Re-showing a menu or opening another confirmation can change waiting
    # questions. No seat, link, rule, sheet, roll or event may change.
    assert not row["dice"] and all(k.split("/")[0] in ("decision", "waiting") or
                                   (k.startswith("campaign/") and k.endswith("/computed"))
                                   for k in row["facts"]), row
    if hidden:
        receipt = effects.messages(row)[-1]
        assert not row["facts"] and receipt["private"] and receipt["to"] == "keeper"
        assert f"#⟨{hidden}⟩" in receipt["content"]
        assert "/rolls" in receipt["content"] and re.search("Already rolled|已掷过", receipt["content"])
    receipts = (r"no open choice for you|没有你待处理的选项|replaced by a newer one|/keeper party|/adjust|"
                r"award set|Loss set|withdrew this offer|receiver declined|Sharing is off|Phobias")
    if not effects.controls(row) and not re.search(receipts, effects.text(row)):
        effects.inert(row)


def target_on(g, page, action, label, outcome):
    if page is None:
        return locate(g, action, label)
    view, msg, item = page.get("hidden_button" if outcome == "party.hidden" else "picked_button")
    address = g.address(view, msg, item)
    assert address["label"] == label and g.control_action(view, item) == action
    return address["post"], address["edition"], address["index"], g.person(item, msg)


async def way_back(g, command, step, data, owner, feed, label, outcome, action):
    from cases import _coc_keeper

    page = None
    if command == "/keeper party":
        # For a public invitation the reply asks the player to enlist the Keeper.
        # The Keeper reissues the invitation, the original player still answers.
        page = await _coc_keeper.party(g, step)
    elif command == "/adjust":
        await g.cmd("adjust", mp="2", who=owner)
    else:
        assert command == "/character edit"
        await g.edit(g.r.HERO)
    target = target_on(g, page, action, label, outcome)
    assert target[3] == owner
    fresh = answer(g, target, {})
    for key in ("fields", "choose"):
        if key in data:
            fresh[key] = data[key]
    check(g, await send(g, fresh, owner, feed), outcome, fresh)


async def finish(g, row, data, owner, feed, label, outcome, action, step):
    """A displayed replacement is an intermediate step. Take the same action there."""
    if outcome == "lists.picker":
        # No sheet was stored. Walk the replacement list back to the same
        # investigator, open Give, then choose the original recipient.
        give = "转让" if g.lang == "zh" else "Give"
        assert give in effects.text(row) and not row["facts"] and not row["dice"]
        assert all(m["private"] and m["to"] == owner for m in effects.messages(row))
        menu = recovered(row, {"Your investigators", "你的调查员"})
        assert menu and menu[-1] == owner
        choice = answer(g, menu)
        assert choice["choose"][0]["label"].removeprefix("⭐ ") == g.name["hero"]
        card = await send(g, choice, owner, feed)
        row = await send(g, answer(g, recovered(card, {give})), owner, feed)
        check(g, row, "lists.give", data)
    if not effects.controls(row) and not row["dice"] and not row["facts"]:
        # These ephemeral screens explicitly retire with the old bot. The
        # followup must tell this user exactly where to start again.
        command = ("/keeper party" if outcome.startswith("party.") else
                   "/adjust" if outcome.startswith("keeper.player.") else
                   "/character edit" if outcome == "lists.stop" else None)
        if command:
            last = effects.messages(row)[-1]
            assert last["private"] and last["to"] == owner and command in last["content"], row
            return await way_back(g, command, step, data, owner, feed, label, outcome, action)
    for _ in range(3):
        if row["dice"] or effects.facts(row, "history") or effects.facts(row, "dismissal"):
            break
        if "fields" in data:
            opener = recovered(row, {"Reopen form", "重新打开表单"})
            if opener:
                row = await send(g, answer(g, opener), owner, feed)
            if opener or any(m["kind"] == "send_modal" for m in row["messages"]):
                row = await submit(g, row, owner, feed, saved=data["fields"])
            break
        target = recovered(row, {label}) or recovered(row, {"Resume", "继续"})
        if not target:
            break
        again = answer(g, target)
        if "choose" in data and ("choose" in again or outcome == "lists.picker"):
            again["choose"] = data["choose"]
        row = await send(g, again, owner, feed)
        if again["press"]["label"] == label:
            break
    check(g, row, outcome, data)


async def run(g, source, step, checks, way, skip=None):
    if ["reserves"] not in g.setup:
        g.setup.append(["reserves"])
        g.game.prepare(g, g.setup[-1:])
    if callable(source):
        page = await source(g, step)
    else:
        page = None
        await prepare(g, source, step)
    hidden = None
    saved = []
    for action, label, owner, choice, fields, feed, other, alt in checks:
        target = target_on(g, page, action, label, choice.outcome)
        assert target[3] == owner, (label, target, owner)
        data = answer(g, target, fields, option=choice.index, member=choice.member)
        if action.startswith("discord.ui.") or g.scenario.startswith("witness_play.campaign.legacy.") or choice.outcome in (
                "waiting.end", "waiting.leave", "waiting.remove", "waiting.history"):
            data.update(unbound=True, ready=False, old=False, components=True)
        saved.append((data, owner, feed, label, choice.outcome, action, other, alt))
    for data, owner, feed, label, outcome, action, other, alt in saved:
        if way == "alternate":
            assert alt and alt != owner
            if alt in g.players:
                g.require_player(alt)
            with changes(g, outcome, label=label, target=alt):
                check(g, await send(g, data, alt, feed), outcome, data)
        if way in ("used", "copies"):
            # Another account cannot press an ephemeral screen or submit
            # its form in Discord. Keep the same defence-in-depth challenge.
            g.require_player(other)
            assert other != owner
            refusal = None if skip == "someone else" else await send(g, data, other, feed)
            if outcome == "restored.luck":
                # Each player's offer is limited to their own eligible shots.
                assert re.search("You have no shots|你在此处没有", effects.text(refusal))
                assert not refusal["facts"] and not refusal["dice"] and not effects.controls(refusal)
                assert all(m.get("private") and m["to"] == other and m["kind"] != "send_modal"
                           for m in effects.messages(refusal))
            elif refusal:
                if outcome in ("lists.accept", "lists.withdraw", "lists.decline"):
                    owner_id = str(g.uid("hero"))
                    assert effects.text(refusal) in (
                        f"Only <@667788> can accept, confirm or decline. Only <@{owner_id}> can withdraw.",
                        f"仅 <@667788> 可接受、确认或拒绝。仅 <@{owner_id}> 可撤回。"), refusal
                if outcome.startswith("waiting."):
                    defects.used_instead(refusal, "W1")
                effects.refusal(refusal)
            with changes(g, outcome, label=label, target=owner):
                row = await send(g, data, owner, feed)
                if outcome == "party.which" and refusal:
                    defects.used_instead(row, "K2")
                if data.get("unbound"):
                    await finish(g, row, data, owner, feed, label, outcome, action, step)
                else:
                    check(g, row, outcome, data)
            if outcome == "request":
                # A consumed Join is no longer on the receipt. The next
                # two presses are synthetic challenges of its old address.
                from cases._coc_ways import displayed
                at = data["press"]
                assert not displayed(g, (at["post"], at["edition"], at["index"], owner))
            if outcome == "party.hidden":
                roll, = effects.facts(row, "roll")
                event, = effects.facts(row, "history")
                assert event["kind"] == "concealed_roll" and event["hero"] == roll["hero"]
                hidden = roll["shown"]
            if skip == "again":
                continue
            repeat = await send(g, data, owner, feed)
            if outcome == "party.hidden" and repeat["dice"]:
                check(g, repeat, outcome, data)
                assert [e["kind"] for e in effects.facts(repeat, "history")] == ["concealed_roll"]
                defects.fail("K1", repeat)
            if outcome == "restored.phobia":
                assert not repeat["dice"] and not repeat["facts"] and "Phobias" in effects.text(repeat)
            elif outcome in ("party.bp", "party.diff", "party.picked"):
                check(g, repeat, outcome, data)
            else:
                inert(repeat, hidden)
            if hidden is None:
                from cases._coc_again import require
                await require(g, row, repeat, way)
    if way in ("alternate", "copies"):
        return
    previous = g.bot
    await g.restart()
    assert previous is not g.bot
    if way == "used" and skip == "after a restart":
        return
    for data, owner, feed, label, outcome, action, *_ in saved:
        with changes(g, outcome if way == "fresh" else "old", label=label, target=owner):
            row = await send(g, data, owner, feed, old=True)
            if way == "used":
                if outcome in ("request", "invited", "keeper.pay", "keeper.zero"):
                    body = effects.text(row)
                    assert not row["facts"] and not row["dice"] and "/rolls" not in body
                    assert all(m.get("private") and m["to"] == owner for m in effects.messages(row))
                    if outcome == "invited":
                        assert "Morgan" in body and "joined" in body and label.removeprefix("Join ") in body
                    elif outcome == "request":
                        assert ("Lamp" if g.standard else "Masks") in body
                        assert ("你的申请已在等待" if g.lang == "zh" else "Your request is already waiting for a Keeper") in body
                    else:
                        assert label in body and ("已选择" if g.lang == "zh" else "already chose") in body
                else:
                    inert(row, hidden)
            elif outcome == "lists.picker" and effects.text(row) in ("This is no longer available.", "此项已不可用。"):
                assert not row["dice"] and not row["facts"] and not effects.controls(row)
                defects.fail("L1", row)
            else:
                await finish(g, row, data, owner, feed, label, outcome, action, step)
        if outcome == "restored.target":
            from cases._coc_restored import apply_once
            await apply_once(g, row, owner)
        if ".dead_buttons.legacy_resume" in action:
            from cases import _coc_waiting
            await _coc_waiting.current(g, owner, way)
