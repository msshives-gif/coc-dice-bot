"""Permanent secret references, consecutive public numbers and compact check inputs."""
from cases._roll_lookup import reply
from cases.eote_campaign import GM, cast, confirm, notified
from cases.eote_table import messages, private, scalar


async def references(g):
    await cast(g)
    await confirm(g, "test", "hero", subject="First", pool="1 Min", feed=[1])
    first = scalar(g, "SELECT test_id FROM tests")
    assert f"#{first}" in messages(g)
    await confirm(g, "gm test", subject="Cloud", pool="1 REE", feed=[1])
    hidden = scalar(g, "SELECT max(test_id) FROM tests")
    code = scalar(g, "SELECT shown_id FROM tests WHERE visibility='concealed'")
    assert len(code) == 6 and not code.isdecimal()
    assert f"#{code}" in messages(g) and f"#{hidden}" not in messages(g)
    assert all(code not in str(m) and "Cloud" not in str(m) for m in g.line["messages"] if not m["private"])
    for who in ("hero", "peer"):
        await g.cmd("rolls", who=who, code="ffeeaa")
        absent = reply(g)
        private(g)
        await g.cmd("rolls", who=who, code=code)
        assert reply(g) == absent
        await g.cmd("rolls", who=who, roll=hidden)
        assert reply(g) == absent
    g.at(987)
    await g.cmd("rolls", who=GM, code="ffeeaa")
    absent = reply(g)
    await g.cmd("rolls", who=GM, code=code)
    assert reply(g) == absent
    g.at(965)
    await confirm(g, "gm session", feed=[1])
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    assert f"#{first+1}" in messages(g) and f"#{first+2}" not in messages(g)
    await g.cmd("rolls", who=GM)
    assert f"#{code}" in messages(g) and f"#{first+1}" in messages(g)
    await g.cmd("rolls", roll=first+1)
    assert "Session Destiny" in messages(g) and "Cloud" not in messages(g)
    copy = await g.cmd("rolls", who=GM, code=code)
    assert copy.has("Reveal") and "Cloud" in messages(g)
    retry = await g.perform(GM, dict(press=g.address(*copy.get("Reveal")), channel_failure="lost_reply"))
    assert retry.has("Post again") and f"/rolls code:{code}" in messages(g)
    await g.restart(retry, "Post again", who=GM)
    assert f"#{code}" in messages(g) and "Cloud" in messages(g)
    await g.cmd("rolls", code=code)
    assert "Cloud" in messages(g) and f"#{code}" in messages(g)
    await confirm(g, "test", "hero", subject="Last", pool="1 Min", feed=[1])
    assert f"#{first+2}" in messages(g)


async def inputs(g):
    n = await cast(g)
    for command, who in (("test", "hero"), ("gm test", GM)):
        await g.cmd(command, sheet=n, subject="kite_mending", difficulty="still", adjustments="1 bad", who=who)
        private(g)
        assert "upgrade ability (upa)" in messages(g) and "remove boost (reb)" in messages(g)
        await g.cmd(command, subject="Rain", pool="1 unknown", who=who)
        private(g)
        assert "Mint (min)" in messages(g) and "Tide (tid)" in messages(g)
    assert not scalar(g, "SELECT count(*) FROM tests")
    await confirm(g, "test", "hero", subject="Rain", pool="1 min 1 Soo 1 Moo 1 sTo 1 ree 1 sun 1 tid",
                  feed=[1]*7)
    await confirm(g, "gm test", subject="Blank", pool="1 Mint", adjustments="  ", feed=[1])
    guide = await g.option(await g.cmd("help"), g.r.MENU, 0)
    assert "downgrade difficulty (dod)" in messages(g)
    await g.press(guide, "Next")
    assert "Tide (tid)" in messages(g)


def register(add):
    add("references", references)
    add("inputs", inputs)
