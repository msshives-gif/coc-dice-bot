"""Checks keep their place and terms, including when a question outlives its view."""
import json

from cases.eote_campaign import GM, cast, confirm, notified, person, state
from cases.eote_table import enter, messages, private, reopen, scalar


def holds(g):
    return json.loads(scalar(g, "SELECT holds FROM campaign_counts ORDER BY revision DESC LIMIT 1"))


async def typed(g, who="hero"):
    return await g.cmd("test", who=who, subject="Gale", pool="1 Mint")


async def refused(g, prompt, word, who="hero", *, restart=True):
    await (g.restart if restart else g.press)(prompt, "Confirm", who=who)
    private(g)
    assert word in messages(g), messages(g)
    assert scalar(g, "SELECT count(*) FROM tests") == 0


async def membership(g):
    await enter(g)
    n = scalar(g, "SELECT character_id FROM characters")
    await g.cmd("campaign create", name="Bay", who=GM)
    await g.cmd("gm invite", who=GM, player=person(g))
    before = await typed(g)
    await g.cmd("campaign join", sheet=str(n))
    await confirm(g, "destiny set", light=2, dark=2, reason="Breeze")
    await confirm(g, "destiny reserve", sheet=n)
    await refused(g, before, "fresh preview")
    assert len(holds(g)) == 1
    before = await typed(g)
    await confirm(g, "campaign leave", "hero")
    await refused(g, before, "no longer", restart=False)
    await g.cmd("gm invite", who=GM, player=person(g))
    await g.cmd("campaign join", sheet=str(n))
    before = await typed(g)
    story = await g.cmd("destiny story", reason="Wake")
    await confirm(g, "destiny reserve", "hero")
    await confirm(g, "gm remove", player=person(g))
    await refused(g, before, "no longer")
    await refused(g, story, "no longer")
    await g.cmd("destiny view", who=GM)
    assert f"departure · <@{g.uid('hero')}>" in messages(g)
    assert all(not (m.get("mentions") or {}).get("users") for m in g.line["messages"])
    assert not holds(g) and state(g) == dict(light=2, dark=2)


async def places(g):
    before = await typed(g, GM)
    await g.cmd("campaign create", name="Bay", who=GM)
    await refused(g, before, "fresh preview", GM)
    first = str(scalar(g, "SELECT campaign_id FROM campaign_records"))
    before = await typed(g, GM)
    await g.cmd("gm channel", who=GM, link=False)
    await refused(g, before, "fresh preview", GM, restart=False)
    await g.cmd("gm channel", who=GM, campaign=first)
    before = await typed(g, GM)
    await g.cmd("gm channel", who=GM, link=False)
    await g.cmd("campaign create", name="Lake", who=GM)
    await refused(g, before, "fresh preview", GM)
    before = await typed(g)
    await g.cmd("gm assistant", who=GM, player=person(g), enabled=True)
    await refused(g, before, "fresh preview")
    before = await typed(g)
    await g.cmd("gm assistant", who=GM, player=person(g), enabled=False)
    await refused(g, before, "no longer")
    before = await typed(g, GM)
    await confirm(g, "gm end")
    await refused(g, before, "ended", GM)


async def thread(g):
    await g.cmd("campaign create", name="Marsh", who=GM, link_channel=False)
    first = str(scalar(g, "SELECT campaign_id FROM campaign_records"))
    await g.cmd("gm channel", who=GM, campaign=first, target=g.channel(930, "forum"))
    g.at(931, "public_thread", 930)
    preview = await typed(g, GM)
    await g.cmd("gm channel", who=GM, campaign=first)
    await refused(g, preview, "fresh preview", GM)
    preview = await typed(g, GM)
    await g.cmd("gm channel", who=GM, campaign=first, link=False)
    await refused(g, preview, "fresh preview", GM)


async def answers(g):
    a = await cast(g)
    await enter(g, "peer", "Bud")
    b = a + 1
    await g.cmd("gm invite", who=GM, player=person(g, "peer"))
    await g.cmd("campaign join", sheet=str(b), who="peer")
    await confirm(g, "destiny set", light=6, dark=2, reason="Mist")
    await confirm(g, "destiny reserve", "hero")
    await g.cmd("destiny reserve", who="peer")
    assert "One point" in messages(g)
    await confirm(g, "destiny withdraw", "hero")
    await confirm(g, "destiny responders", players="target")
    await confirm(g, "destiny reserve", "hero")
    unrelated = await g.cmd("gm test", subject="Cloud", pool="1 Mint", who=GM, target=b)
    assert "stay pending" not in messages(g) and len(holds(g)) == 1
    await g.press(unrelated, "Cancel", who=GM)
    await confirm(g, "destiny reserve", "peer")
    await confirm(g, "destiny withdraw", "peer")
    assert [h["actor"] for h in holds(g)] == [str(g.uid("hero"))]
    await confirm(g, "destiny reserve", "peer")
    secret = await g.cmd("gm test", subject="Echo", pool="1 Mint", who=GM, target=b)
    assert "stay pending" in messages(g)
    await g.restart(secret, "Confirm", who=GM, feed=[1])
    assert len(holds(g)) == 2 and state(g) == dict(light=6, dark=2)
    assert all("stay pending" not in str(m) for m in g.line["messages"] if not m["private"])
    await confirm(g, "test", GM, subject="Echo", pool="1 Mint", target=b, feed=[1, 1])
    notified(g, "peer")
    assert [h["actor"] for h in holds(g)] == [str(g.uid("hero"))]
    await confirm(g, "test", GM, subject="Echo", pool="1 Mint", target=a, feed=[1, 1])
    notified(g, "hero")
    assert not holds(g) and state(g) == dict(light=4, dark=4)
    await confirm(g, "destiny responders", players="any", answers="player")
    await g.cmd("destiny view")
    assert "per eligible player" in messages(g)
    preview = await typed(g, GM)
    await confirm(g, "destiny reserve", "hero")
    await confirm(g, "destiny reserve", "peer")
    await g.cmd("destiny reserve", who="hero")
    assert "One point" in messages(g)
    fresh = await g.restart(preview, "Confirm", who=GM)
    assert len(holds(g)) == 2 and messages(g).count("one difficulty upgrade") == 2
    await g.press(fresh, "Confirm", who=GM, feed=[1, 1])
    assert state(g) == dict(light=2, dark=6) and not holds(g)
    assert scalar(g, "SELECT count(*) FROM tests") == 4
    assert sorted(u for m in g.line["messages"] for u in (m.get("mentions") or {}).get("users", [])) == [
        g.uid("hero"), g.uid("peer")]


async def delivery(g):
    n = await cast(g)
    for name, options, feed in (
        ("destiny set", dict(light=2, dark=2, reason="Wind"), []),
        ("cast adjust", dict(sheet=n, field="strain", amount=1, reason="Wind"), []),
        ("gm test", dict(subject="Echo", pool="1 Mint"), [1]),
        ("gm session", {}, [1]),
    ):
        prompt = await g.cmd(name, who=GM, **options)
        if name == "gm session":
            assert "absent" in messages(g) and "/destiny set" in messages(g)
        await g.perform(GM, dict(press=g.address(*prompt.get("Confirm")), channel_failure="lost_reply"), feed=feed)
        assert sum(not m["private"] for m in g.line["messages"]) == 1
        reply = g.line["messages"][-1]
        assert reply["private"] and "Check the channel" in str(reply), messages(g)
        assert "Only you" not in str(reply) and "owner" not in str(reply)
    prompt = await g.cmd("destiny story", reason="Bridge")
    await confirm(g, "gm end")
    await g.restart(prompt, "Confirm")
    assert "ended" in messages(g)


async def lookup(g):
    n = await cast(g)
    cid = str(scalar(g, "SELECT campaign_id FROM campaign_records"))
    await reopen(g)
    assert "Delete is off" in messages(g) and "Harbor" in messages(g)
    assert await g.autocomplete("gm sheet", "sheet", "Pi", who=GM)
    assert not await g.autocomplete("gm sheet", "sheet", "Pi")
    assert await g.autocomplete("cast adjust", "sheet", "Pi", who=GM)
    assert await g.autocomplete("gm test", "target", "Pi", who=GM)
    assert await g.autocomplete("destiny withdraw", "sheet", "Pi", who=GM)
    await g.cmd("gm test", who=GM, sheet=n, subject="Dawn", pool="1 Mint")
    assert "drop sheet" in messages(g) and "drop pool" in messages(g)
    await confirm(g, "gm test", sheet=n, subject="kite_mending", difficulty="still",
                  adjustments="1 boo 1 set 1 upa 1 upd 1 doa 1 dod 1 res 1 reb",
                  reason="Sea spray", feed=[1]*4)
    assert "Sea spray" in messages(g)
    await g.cmd("gm channel", who=GM, link=False)
    assert not await g.autocomplete("gm test", "sheet", "", who=GM)
    assert await g.autocomplete("gm sheet", "sheet", "Pi", who=GM, campaign=cid)
    for command in ("gm panel", "gm invite", "gm remove", "gm assistant", "gm channel", "gm sheet",
                    "gm rename", "gm end"):
        assert await g.autocomplete(command, "campaign", "Har", who=GM)
    await g.cmd("gm sheet", who=GM, sheet=n, campaign=cid)
    await g.cmd("gm panel", who=GM, campaign=cid, player=person(g))
    await g.cmd("gm rename", who=GM, name="Glen", campaign=cid)
    await g.cmd("gm assistant", who=GM, player=person(g, "peer"), enabled=True, campaign=cid)
    private(g)
    assert "player was not told" in messages(g)
    assert await g.autocomplete("campaign leave", "campaign", "Gl")
    await confirm(g, "campaign leave", "hero", campaign=cid)
    await g.cmd("gm invite", who=GM, player=person(g), campaign=cid)
    assert await g.autocomplete("campaign join", "campaign", "Gl")
    assert await g.autocomplete("campaign join", "sheet", "Pi", campaign=cid)
    assert await g.autocomplete("test", "sheet", "Pi")
    await g.cmd("campaign join", sheet=str(n), campaign=cid)
    await confirm(g, "gm remove", player=person(g), campaign=cid, reason="New voyage")
    await confirm(g, "gm end", campaign=cid)


def register(add):
    for case in (membership, places, thread, answers, delivery, lookup):
        add(case.__name__, case)
