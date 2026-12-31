"""New choices offered by branches off the original table stories."""
from cases import mosh_downtime, mosh_receipts, mosh_table as table
from cases._mosh_ways import other_player, reach, screens


async def half_damage(g):
    post, key = await reach(g, (table.exposure,), "Roll damage", 1, False)
    await g.press(post, key, feed=[5])


async def loss(g, second):
    script = table.separate_dice if second else mosh_receipts.healer_left
    post, key = await reach(g, (script,), "Side effect", 2 if second else 1, False)
    await g.press(post, key, who="peer", feed=[2, 2])


async def death(g, second):
    script = table.save_routes if second else table.limits
    post, key = await reach(g, (script,), "Death Save", 3 if second else 1, False)
    return await g.press(post, key, feed=[10])


async def revealed(g, second):
    await g.press(await death(g, second), "Check vitals · one turn")


async def booking(g):
    post, key = await reach(g, (mosh_downtime.setbacks,), "Confirm · pay 8 cr", 1, False)
    await g.press(post, key)


async def joined_booking(g, price, story=mosh_downtime.skilled):
    # The new seat before payment gives the follow-up roll a different event.
    post, key = await reach(g, (story,), f"Confirm · pay {price} cr", 1, False)
    await other_player(g, "hero")
    await g.press(post, key)


async def paid_close(g):
    await joined_booking(g, 6, mosh_downtime.close)


async def published(g):
    post, key = await reach(g, (table.carry,), "Reveal", 1, False)
    for _ in range(2):
        await g.press(post, key, who=table.WARDEN)


async def typed(g):
    await g.press(await g.cmd("sheet"), "Enter a finished sheet")


def register(add):
    show = screens(add)
    show(half_damage, "Review damage · 2", "Review damage · 3")
    for second in (False, True):
        show((loss, second), "Score loss", "Score loss [+]", "Score loss [−]", at=1 + second, who="peer")
        # Both saves belong to solo sheets, even the second in a linked channel.
        show((death, second), "Check vitals · one turn", at=3 if second else 1, other="peer")
    show(booking, "Roll Glee", "Roll Glee [+]", "Roll Glee [−]", at=7, feed=(73, 73))
    show(published, "Post again", who=table.WARDEN)
    show(typed, "Enter a finished sheet", values=("Sage",))
    for second in (False, True):
        show((revealed, second), "Roll duration", "Lose Max Health", "Lose Max Health [+]", "Lose Max Health [−]")
    for price in (8, 4):
        show((joined_booking, price), "Roll Glee", "Roll Glee [+]", "Roll Glee [−]",
             at=1 if price == 8 else 2, feed=(73, 73))
    for story in (table.alternatives, table.partial_treatment):
        show(story, "Take dose", "Take dose [+]", "Take dose [−]", who="peer", feed=(2, 2, 2, 2))
    show(paid_close, "Roll Glee", "Roll Glee [+]", "Roll Glee [−]", feed=(73, 73))
