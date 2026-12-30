"""Public task updates, with the original test posts redrawn at settlement."""
from dataclasses import replace
from functools import partial
import time

import discord
from discord import app_commands
from discord.ext.commands import GroupCog

from engine.table import shown_ids
from engine.discord import (
    announcer, sheet_receipts, confirm, delivery, interactions, replies, roll_posts, roll_address, rolls,
)
from engine.discord import campaign_commands, campaign_confirmations, decisions, post_views
from engine.discord.channels import at_channel
from engine.discord.roll_redraw import redraw_original
from engine.storage.connection import get_conn
from engine.storage.channel_links import linked_channel
from engine.table import action_preview, audience, contracts
from engine.table.records import Viewer
from engine.table.roster import primary_role
from engine.text import limits
from engine.text.i18n import render
from engine.text.post_text import escape_markdown
from imbot import cast, extended
from imbot.content import content
from imbot.rolls import MODIFIER_LIMIT
from imbot.subjects import finished_sheets, matching


Number = app_commands.Range[int, 1]
Goal = app_commands.Range[int, 1, 999999999]


def turn(it, number):
    with get_conn(it.client.db_path) as tx:
        task = extended.read(tx, number)
        return [number, task.attempts if task else None]


@at_channel(0)
async def tasks(it, current: str):
    with get_conn(it.client.db_path) as tx:
        rows = extended.opened(tx, str(it.user.id), it.channel_id, former=it.command.name == "edit")
        return [app_commands.Choice(name=f"#{t.id} · {t.name} · {t.subject}"[:100], value=t.id)
                for t in rows if current.casefold() in f"{t.id} {t.name} {t.subject}".casefold()][:25]


@at_channel(0)
async def sheets(it, current: str):
    actor = str(it.user.id)
    with get_conn(it.client.db_path) as tx:
        cid = extended.here(tx, it.channel_id)
        rows = cast.sheets(tx, cid) if cid else finished_sheets(tx, actor)
        if cid and not audience.is_gm(tx, cid, actor) and not any(owner == actor == player
                                                               for _, _, owner, player, *_ in rows):
            return []
        names = {n: name for n, name, *_ in rows if extended.eligible(tx, n, actor, cid)}
        if cid and it.command.name == "list" and audience.is_gm(tx, cid, actor):
            for task in extended.opened(tx, actor, it.channel_id, former=True):
                names.setdefault(task.character, task.name)
        return [app_commands.Choice(name=f"#{n} · {name}"[:100], value=n) for n, name in names.items()
                if current.casefold() in f"{n} {name}".casefold()][:25]


@at_channel(0)
async def subjects(it, current: str):
    sheet, actor = it.namespace.sheet, str(it.user.id)
    with get_conn(it.client.db_path) as tx:
        cid = extended.here(tx, it.channel_id)
        if (not sheet or cid and not audience.is_gm(tx, cid, actor)
                or not extended.eligible(tx, sheet, actor, cid)):
            return []
        return [app_commands.Choice(name=s.label[:100], value=s.key)
                for s in matching(tx, current.casefold(), Viewer(actor, sheet), "private", sheet, "check")]


async def refresh(it, result, *, opening):
    await redraw(it, result.events[0], opening=opening)


def _check_archived(tx, channel):
    if extended.here(tx, channel) is not None:
        raise LookupError("Channel relinked")


async def redraw(it, event, *, opening=False, archived=False, retired=None):
    path = it.client.db_path
    with get_conn(path) as tx:
        task, numbers = retired or extended.update(tx, event)
        private = extended.private_counts(tx, event) if (
            not retired and task and task.campaign and audience.is_gm(tx, task.campaign, str(it.user.id))) else ()
        private = extended.references(tx, private)
    if not task:
        return
    if private:
        await replies.private(it, render("ext_private", rolls=private))
    try:
        if opening:
            address = roll_address.public_address(it.channel_id, await it.original_response())
            if address:
                with get_conn(path) as tx:
                    extended.remember(tx, task.id, address[1])
        elif task.post:
            async with delivery.edit_lock(path, task.channel, task.post):
                with get_conn(path) as tx:
                    if retired:
                        if extended.here(tx, task.channel) != task.campaign:
                            raise LookupError("Channel relinked")
                    elif archived:
                        _check_archived(tx, task.channel)
                    else:
                        sheet_receipts.guard_link(tx, it.channel_id)
                    text = extended.latest(tx, task)
                if (archived or retired) and task.channel != str(it.channel_id):
                    message = it.client.get_partial_messageable(int(task.channel)).get_partial_message(int(task.post))
                else:
                    message = roll_address.public_message(it, task.channel, task.post)
                await message.edit(content=limits.fit(text, limits.MESSAGE), allowed_mentions=discord.AllowedMentions.none())
    except (discord.HTTPException, LookupError, OSError):
        await replies.private(it, render("ext_stale"))
    for number in numbers:
        if archived:
            await redraw_original(it, rolls.press, number, check=_check_archived)
        else:
            await roll_posts.Posts(it, rolls.press).redraw(number, saved=True)


async def manage(it, op, *, sheet=None, code=None, **data):
    actor = str(it.user.id)
    with get_conn(it.client.db_path) as tx:
        campaign = extended.here(tx, it.channel_id)
        if campaign and not audience.is_gm(tx, campaign, actor):
            why = "ext_denied"
        elif sheet is not None:
            why = None if extended.eligible(tx, sheet, actor, campaign) else "ext_sheet"
        else:
            task = extended.read(tx, data["task"])
            allowed = extended.available(tx, task, actor, it.channel_id, manage=True, former=op in ("close", "cancel"))
            why = None if allowed else "ext_missing"
            sheet = task.character if not why else None
            if allowed and (data.get("number") is not None or code is not None):
                # An unread cursor can keep a read lock across the confirmation write.
                pending = [key for key, _ in extended.pending_rolls(tx, task)]
                data["number"], why = shown_ids.lookup(tx, data.get("number"), code, eligible=pending)
                if why == "jr_missing":
                    why = "ext_wrong_roll"
    if why:
        return await replies.private(it, render(why))
    await submit(it, campaign=campaign, character=sheet, data=dict(data, op=op, operation="extended", linked=bool(campaign)))


async def submit(it, *, campaign, character, data, button=None):
    change = contracts.Change("gm" if campaign else "extended", character, (), "", data)
    write = partial(contracts.make_change, change=change)
    ask = confirm.Ask("extended", dict(campaign=campaign, character=character, data=data),
                      danger=True, attach_overflow=True)
    await interactions.perform(it, change.action(), write, campaign=campaign, public=True, confirm=button, ask=ask,
                               preview=lambda ctx: action_preview.preview_input(ctx, write, ctx.request.expect),
                               after=partial(refresh, opening=data["op"] == "open"))


async def again(it, button, asked):
    await submit(it, button=button, **asked.terms)


confirm.asks("extended", "sheet_view", again)


def names(tasks):
    return ", ".join(f"#{t.id} · {escape_markdown(t.name)}" for t in tasks)


def end_terms(tx, campaign):
    tasks = extended.active(tx, campaign)
    if not tasks:
        return {}
    return dict(tasks=names(tasks), waiting=extended.references(tx, extended.campaign_waiting(tx, campaign)))


async def channel(cog, it, link, campaign, target):
    place = target.id if target else it.channel_id
    with get_conn(cog.db_path) as tx:
        prior = None if link else linked_channel(tx, place)
    await campaign_commands.channel(cog, it, link, campaign, target)
    if prior and prior[1] == str(place):
        with get_conn(cog.db_path) as tx:
            if (linked_channel(tx, place) == prior
                    or audience.role(tx, prior[0], str(it.user.id)) != primary_role()):
                return
            tasks = extended.active(tx, prior[0])
        if tasks:
            await replies.private(it, render("ext_unlink", tasks=names(tasks)))


def campaign_decisions():
    for kind in campaign_confirmations.decision_kinds():
        if kind.name == "campaign.end":
            yield replace(kind, answer=partial(archive, answer=kind.answer), complete=publish_archive)
        else:
            yield replace(kind, answer=partial(departure, answer=kind.answer))


def departure(call, *, answer):
    done = answer(call)
    member = call.ask.snapshot["terms"]["members"][0]
    if member["state"] != "member" or not member["character"]:
        return done
    tasks = extended.active(call.tx, call.ask.campaign, member["character"])
    if not tasks:
        return done
    note = render("ext_left", tasks=names(tasks))
    return replace(done, lines=limits.fit(done.lines + "\n" + note, limits.MESSAGE),
                   follow_ups=tuple(replace(p, text=p.text + "\n" + note) for p in done.follow_ups))


def archive(call, *, answer):
    # The standard decision checks authority and terms. Both writes share its transaction.
    tasks = extended.active(call.tx, call.ask.campaign)
    events = extended.archive(call.action_call, tasks)
    done = answer(call)
    if not events:
        return done
    key = "ext_archived_rolls" if call.ask.snapshot["terms"]["waiting"] else "ext_archived"
    note = render(key, tasks=names(tasks), by=cast.stamp(call.presser, call.action_call.now))
    return replace(done, result=events, lines=limits.fit(done.lines + "\n" + note, limits.MESSAGE),
                   follow_ups=tuple(replace(p, text=p.text + "\n" + note) for p in done.follow_ups))


async def publish_archive(it, path, ask, lang, done, view):
    await confirm.deliver(it, done.lines if done else render("action_cancelled", lang),
                          mine=lambda code: code.startswith(f"{decisions.PREFIX}{ask.key}:"),
                          host=view, cancelled=None if done else lang, embed=None)
    if done:
        for post in done.follow_ups:
            await post_views.publish(it, path, post.campaign, post.targets, post.text, lang, post.prior_links)
        for event in done.result or ():
            await redraw(it, event, archived=True)


def commands(bot, db_path):
    class Extended(GroupCog, group_name="extended", group_description=render("ext_group")):
        @announcer.command(name="open", description=render("ext_open"))
        @app_commands.describe(needed=render("ext_needed"), maximum=render("ext_maximum"), pace=render("ext_pace"),
                               modifier=render("ext_modifier"))
        @app_commands.choices(difficulty=[app_commands.Choice(name=d, value=d) for d in content().difficulties])
        @app_commands.autocomplete(sheet=sheets, subject=subjects)
        async def open_task(self, interaction, sheet: Number, name: app_commands.Range[str, 1, 60], subject: str,
                            needed: Goal, difficulty: str = content().default,
                            modifier: app_commands.Range[int, -MODIFIER_LIMIT, MODIFIER_LIMIT] = 0,
                            maximum: Goal = None, pace: app_commands.Range[str, 1, 80] = ""):
            await manage(interaction, "open", sheet=sheet, name=name, subject=subject, needed=needed,
                         difficulty=difficulty, modifier=modifier, maximum=maximum, pace=pace)

        @announcer.command(name="list", description=render("ext_list"))
        @app_commands.autocomplete(sheet=sheets)
        async def show(self, interaction, sheet: Number):
            actor, channel = str(interaction.user.id), interaction.channel_id
            with get_conn(db_path) as tx:
                rows = extended.opened(tx, actor, channel, sheet, former=True)
                text = extended.listing(tx, rows, int(time.time()))
            await replies.private(interaction, text or render("ext_empty"))

        @announcer.command(name="count", description=render("ext_count"))
        @app_commands.autocomplete(task=tasks)
        async def count(self, interaction, task: Number):
            await manage(interaction, "count", task=task)

        @announcer.command(name="edit", description=render("ext_edit"))
        @app_commands.describe(amount=render("ext_adjust"), number=render("ext_number"), code=render("roll_code"))
        @app_commands.autocomplete(task=tasks)
        @app_commands.choices(action=[app_commands.Choice(name=render("ext_" + k), value=k)
                                      for k in ("correct", "goal", "limit", "exclude", "close", "cancel")])
        async def edit(self, interaction, task: Number, action: str,
                       amount: app_commands.Range[int, -999999999, 999999999] = None, number: Number = None,
                       code: str = None):
            await manage(interaction, action, task=task, amount=amount, number=number, code=code)

    return Extended()
