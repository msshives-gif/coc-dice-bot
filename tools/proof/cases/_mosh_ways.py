"""Exercise one live control per scenario, stopping an existing table story at its screen."""
import re
from unittest.mock import patch

import discord

# A new seat after publication is outside an offer's original recipient list.
LATE_PLAYER = "976"


class Reached(Exception):
    pass


async def reach(g, story, label, occurrence, form):
    """As in mosh_confirmations, keep the real setup and stop before the next interaction.

    Count live copies of this caption, not steps. A story can show several identical
    captions on different events, or a public post and a private lookup together.
    """
    perform = g.perform

    async def until(*args, **kwargs):
        nonlocal occurrence
        posts = await perform(*args, **kwargs)
        for view, msg in posts.views:
            modal = isinstance(view, discord.ui.Modal)
            if modal != form:
                continue
            for index, item in enumerate([view] if modal else view.children):
                if getattr(item, "disabled", False):
                    continue
                text = view.title if modal else g.r.caption(item)
                if not (label[1:] in text if label.startswith("~") else label == text):
                    continue
                occurrence -= 1
                if not occurrence:
                    page = g.r.Posts()
                    page.views.append((view, msg))
                    raise Reached(page, "form" if modal else index)
        return posts

    with patch.object(g, "perform", until):
        try:
            script, *args = story
            await script(g, *args)
        except Reached as found:
            return found.args
    raise AssertionError(f"{story} did not show {label}")


async def other_player(g, who, other=None):
    """Use an ordinary player, never the Warden who can act for the owner."""
    if not g.campaign_here():
        # After leaving, a player can still open a personal screen elsewhere.
        # Seat the challenger at the original table and return to that screen.
        links = g.db.execute("SELECT channel_id FROM campaign_links JOIN campaign_records USING(campaign_id) "
                             "WHERE status='active'").fetchall()
        if not links:  # Solo sheets and ended campaigns have no active table.
            return other or ("hero" if who == "peer" else "peer")
        (channel,), = links
        here = g.ch, g.place
        try:
            g.at(int(channel))
            return await seat(g, who, other)
        finally:
            g.ch, g.place = here
    return await seat(g, who, other)


async def seat(g, who, other):
    from cases.mosh_table import enter, person
    from engine.table import audience

    campaign = g.campaign_here()
    seats = [g.actor_name(uid) for uid, in g.db.execute(
        "SELECT user_id FROM campaign_cast WHERE campaign_id=? AND status='active' ORDER BY character_id",
        (campaign,))]
    if other is None:
        other = next((name for name in seats if name != who
                      and not audience.is_gm(g.db, campaign, g.uid(name))), "peer" if who != "peer" else "hero")
    if other not in seats:
        # A one-player table needs a second seat. Join through real commands after
        # publication so the extra sheet cannot change the original offer's targets.
        warden = g.warden(campaign)
        await enter(g, name="Juniper", who=other)
        n, = g.db.execute("SELECT character_id FROM characters WHERE name='Juniper' AND owner=?",
                          (str(g.uid(other)),)).fetchone()
        await g.cmd("warden invite", player=person(g, other), who=warden)
        await g.cmd("campaign join", sheet=str(n), who=other)
    uid = g.uid(other)
    assert audience.role(g.db, campaign, uid) and not audience.is_gm(g.db, campaign, uid), g.line
    assert g.db.execute("SELECT 1 FROM campaign_cast WHERE campaign_id=? AND user_id=? AND status='active'",
                        (campaign, str(uid))).fetchone(), g.line
    return other


def answered(g, *, stranger=False):
    messages = [m for m in g.line["messages"] if m["kind"] != "defer"]
    assert messages and "Something went wrong" not in str(messages), g.line
    if stranger:
        assert not g.line["dice"] and all(m.get("private") for m in messages), g.line


def events(g):
    return g.db.execute("SELECT count(*) FROM events").fetchone()[0]


def unchanged(g, count):
    assert not g.line["dice"] and events(g) == count, g.line


async def challenge(g, press, who, other=None, reveal=False, *, screen=False):
    player = await other_player(g, who, other)
    assert g.uid(player) != g.uid(who)
    before = g.reader.output.copy(), g.reader.computed.copy()
    await press(player)
    answered(g, stranger=not reveal)
    if reveal:
        # Any seated player can publish a sealed result. Solo saves stay private.
        assert other and g.campaign_here() and not g.line["dice"], g.line
        assert sum(k.startswith("reveal/") for k in g.reader.computed.keys() - before[1].keys()) == 1, g.line
    else:
        assert (g.reader.output, g.reader.computed) == before, g.line
        if not screen:
            assert not any(m.get("controls") for m in g.line["messages"]), g.line


async def used(g, press, who, other=None, reveal=False, *, screen=False):
    await challenge(g, press, who, other, reveal, screen=screen)
    await press(who)
    answered(g)
    saved = events(g)
    await press(who)
    answered(g)
    unchanged(g, saved)
    return saved


async def attempt(g, story, label, occurrence, who, values, feed, fresh, other, reveal, screen):
    page, key = await reach(g, story, label, occurrence, bool(values))
    options = {}
    if values:
        options["fields"] = {f"#{i}": value for i, value in enumerate(values)}
    else:
        button = page.get(key)
        if hasattr(button[2], "options"):
            options["value"] = button[2].options[0].value

    async def press(user):
        if values:
            await g.fill(page, *values, who=user, feed=feed)
        else:
            await g.click(button, key, user, feed=feed, **options)

    if not fresh:
        saved = await used(g, press, who, other, reveal, screen=screen)
    await g.restart(page, key, who=who, feed=feed, **options)
    answered(g)
    if not fresh:
        unchanged(g, saved)


def screens(add):
    def show(script, *labels, at=1, case_at=None, who="hero", values=(), feed=(), other=None, reveal=False, screen=False):
        # Keep the case name stable when a shorter setup moves the same screen earlier.
        story = script if isinstance(script, tuple) else (script,)
        for label in labels:
            name = label.replace("[+]", "plus").replace("[−]", "minus")
            slug = re.sub(r"[^\w]+", "_", name.lower()).strip("_") or "sheet"
            prefix = ".".join([story[0].__name__, *map(str, story[1:]), slug, str(case_at or at)])
            if values:
                prefix += ".form"
            for fresh in (False, True):
                add(prefix + (".fresh" if fresh else ".used"), attempt,
                    story, label, at, who, values, feed, fresh, other, reveal, screen)
    return show
