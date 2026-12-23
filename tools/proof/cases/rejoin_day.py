"""What a Keeper reads after a change is undone or the day is started again.

gain: a return to the same campaign on a game day whose Sanity only rose (gain.twice: two such returns): the join
post says what the bot counts against from the return (a fifth of the Sanity then) and the threshold from the day's
first recorded Sanity.
reverted_loss: a failed SAN roll's loss entered, then reverted in History: the Console's waiting list says the loss was
reverted (enter it again, or leave it) and that the roll still failed, rather than asking for an involuntary action.
battered_gone: a bout rolled for an insanity whose loss was then reverted: its Battered Apply changes nothing, and its
refusal sends the Keeper to no command that would judge the halving as a hit."""
from types import SimpleNamespace


def _here(g):
    g.ch = g.r.rs.LAMP_CH if g.standard else g.r.rs.TABLE


async def gain_then_return(g):
    hero = SimpleNamespace(id=g.uid("hero"), bot=False)
    _here(g)
    await g.keep("adjust", g.name["hero"], san="+5")
    ask = await g.keep("remove", hero, reason="Break")
    if ask.has("confirm_button"):
        await g.press(ask, "confirm_button", g.r.K)
    await g.keep("invite", hero)
    await g.cmd("campaign join", g.name["hero"])
    await g.keep("sheet", g.name["hero"])


async def gain_twice(g):
    """Two returns on one day, each after a gain: the second post's day figure is still the day's first Sanity."""
    await gain_then_return(g)
    await gain_then_return(g)


async def revert_newest(g):
    k = g.r.K
    ask = await g.option(await g.panel(True), "revert_select", who=k)
    await g.press(ask, "confirm_button", k)


async def reverted_loss(g):
    k = g.r.K
    _here(g)
    form = await g.press(await g.check("SAN", 89), "sanity_button", k)
    await g.submit(form, k, loss="1/3", creature="")
    await g.keep("panel")
    await revert_newest(g)
    await g.keep("panel")


async def battered_gone(g):
    k = g.r.K
    _here(g)
    await g.keep("adjust", g.name["hero"], san="-9")
    table = await g.cmd("pulp table", g.r.play.choice("bout_summary"), g.name["hero"], who=k, feed=(3, 6))
    await revert_newest(g)
    await g.press(table, "apply_button", k)


def register(add):
    add("gain", gain_then_return)
    add("gain.7e", gain_then_return, std=True)
    add("gain.zh", gain_then_return, zh=True)
    add("gain.twice", gain_twice)
    add("reverted_loss", reverted_loss)
    add("reverted_loss.7e", reverted_loss, std=True)
    add("battered_gone", battered_gone)
