"""Invitations, reservations and private warnings."""
from cases._made import notified
from cases.eote_campaign import GM, cast, confirm, person
from cases.eote_checks import SKILL, both_owners, pair, quiet


async def invited(g):
    await pair(g)
    named, = await g.autocomplete("test", "against", "com Bud")
    await confirm(g, "test", "hero", subject=SKILL, difficulty="ripple", against=named, feed=[3]*3)
    notified(g, "peer")


async def warning(g, failed):
    n = await cast(g)
    prompt = await g.cmd("cast adjust", sheet=n, field="strain", amount=1, reason="Wind", who=GM)
    fault = dict(channel_failure="refused", refuse_once="followup") if failed else dict(cannot_view=g.uid("hero"))
    await g.perform(GM, dict(press=g.address(*prompt.get("Confirm")), **fault))
    assert not any((m.get("mentions") or {}).get("users") for m in g.line["messages"])
    note = "confirm notification" if failed else "see the channel"
    assert any(m["private"] and note in str(m) and f"<@{g.uid('hero')}>" in str(m) for m in g.line["messages"])


async def held_point(g):
    sheet = await cast(g)
    await confirm(g, "destiny set", light=2, dark=2, reason="Drift")
    await g.cmd("gm assistant", who=GM, player=person(g, "peer"), enabled=True)
    await confirm(g, "destiny reserve", "peer", sheet=sheet)
    notified(g, "hero")
    post = await confirm(g, "gm test", sheet=sheet, subject="kite_mending", difficulty="still", feed=[1]*4)
    quiet(g)
    await g.restart(post, "Reveal", who=GM)
    both_owners(g)
    await g.press(post, "Reveal", who=GM)
    quiet(g)


def register(add):
    add("held_point", held_point)
    add("invited", invited)
    add("denied", warning, False)
    add("failed", warning, True)
