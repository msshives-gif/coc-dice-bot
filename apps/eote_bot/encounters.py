"""Buttons on the encounter and the separate, short-lived recovery invitation."""
import asyncio
from functools import partial
import re
import sqlite3

import discord

from engine.discord import announcer, campaign_screen, confirm, controls, tasks, interactions, post_views, recovery, replies, rolls, sheets
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from engine.table import action_preview, audience
from engine.table.records import Action
from engine.text.i18n import render
from eotebot import campaigns, encounters as rules, sheet
from eotebot.content import content


class Card(announcer.View):
    def __init__(self, row, *, offer=False, empty=False):
        super().__init__(timeout=900)
        for kind in (("recover",) if offer else ("initiative", "move", "withdraw", "end")):
            key = f'ec:{row["encounter_id"]}:{kind}'
            button = discord.ui.Button(label=render("enc_" + kind), custom_id=key,
                                       disabled=not offer and (row["status"] != "open" or kind == "withdraw" and empty))
            button.callback = partial(press, number=row["encounter_id"], kind=kind)
            self.add_item(button)


def draw(tx, row):
    rows = rules.entries(tx, row["encounter_id"])
    title = render("enc_title" if row["status"] == "open" else "enc_ended")
    lines = [title, render("enc_slots")]
    for line in rules.slots(rows):
        if sum(map(len, lines)) + len(lines) + len(line) > 1850:
            lines.append(render("enc_long"))
            break
        lines.append(line)
    return dict(content="\n".join(lines), view=Card(row, empty=not rows), allowed_mentions=discord.AllowedMentions.none())


_edits = asyncio.Lock()


def stamp(row):
    return row and (row["encounter_id"], row["status"], row["message"])


async def retire(it, old, *, current=None):
    if not old or not old["message"]:
        return
    view = Card(old, offer=old["status"] == "recovery")
    for item in view.children:
        item.disabled = True
    note = render("enc_retired", link=rules.jump(current)) if current else render("enc_closed")
    if not await post_views.edit_at(it, old["channel"], old["message"], content=note, view=view):
        await replies.private(it, render("enc_edit_failed"))


def cleanup(tx, campaign, place=None):
    if row := rules.current(tx, campaign, place):
        return lambda it: tasks.schedule(retire(it, row))


async def publish(it, row, notify=(), *, previous=None):
    """Move the live address only after Discord returns the post that holds the buttons."""
    offer = row["status"] == "recovery"
    number, cid = row["encounter_id"], row["campaign_id"]
    with get_conn(it.client.db_path) as tx:
        data = dict(content=render("enc_offer"), view=Card(row, offer=True)) if offer else draw(tx, row)
    try:
        sent = await interactions.send_public(it, **data, notify=notify)
        message = getattr(sent, "message_id", None) or getattr(sent, "id", None)
        if not message:
            message = (await it.original_response()).id
        with get_conn(it.client.db_path) as db, one_tx(db) as tx:
            table = campaigns.check_table(tx, it.channel_id, it.user.id)
            valid = not rules.access(tx, cid, str(it.user.id), str(it.channel_id), "open")
            if valid and stamp(rules.current(tx, cid)) == stamp(row):
                tx.execute("UPDATE eote_encounters SET message=?,channel=?,guild=?,place=? WHERE encounter_id=?",
                           (str(message), str(it.channel_id), str(it.guild_id), str(table["linked"]), number))
                current = rules.get(tx, number)
            else:
                current = None
        if current:
            return await retire(it, previous, current=current)
        await retire(it, dict(row, channel=str(it.channel_id), message=str(message)))
    except (discord.HTTPException, OSError, sqlite3.Error):
        return await replies.private(it, render("enc_retry_offer" if offer else "enc_retry"))
    await replies.private(it, render("enc_changed"))


async def open_card(it):
    if not content().recovery:
        return await replies.private(it, render("recovery_missing"))
    with get_conn(it.client.db_path) as tx:
        table = campaigns.check_table(tx, it.channel_id, it.user.id)
        cid = table.get("cid")
        row = rules.current(tx, cid)
        why = rules.access(tx, cid, str(it.user.id), str(it.channel_id), "open") if cid else None
    if not cid or why:
        return await replies.private(it, str(why.why) if why else render("dest_link"))
    if not row:
        return await resume(it, cid, None)
    view = sheets.Controls(it)
    view.add(render("enc_restore"), partial(resume, cid=cid, expected=stamp(row), restore_here=True))
    if row["status"] == "recovery":
        view.add(render("enc_next"), partial(resume, cid=cid, expected=stamp(row)))
    key = "enc_duplicate" if row["status"] == "open" else "enc_current"
    await replies.private(it, render(key, link=rules.jump(row)) + "\n" + render("enc_replace"), view)


async def resume(it, cid, expected, restore_here=False):
    async with _edits:
        with get_conn(it.client.db_path) as tx:
            why = rules.access(tx, cid, str(it.user.id), str(it.channel_id), "open")
            row = rules.current(tx, cid)
        if why or stamp(row) != expected:
            return await replies.private(it, str(why.why) if why else render("enc_changed"))
        previous = row
        if not restore_here:
            result = rules.submit(it.client.db_path, it.id, it.user.id, it.channel_id, it.guild_id, cid, "open",
                                  row["encounter_id"] if row else None, post=row["message"] if row else None)
            if result.status != "done":
                return await replies.private(it, str(result.why or render("enc_changed")))
            with get_conn(it.client.db_path) as tx:
                row = rules.get(tx, result.detail)
        await replies.committed(it, publish(it, row, previous=previous))


async def redraw(it, number):
    async with _edits:
        await edit_order(it, number)


async def edit_order(it, number, old_post=None):
    with get_conn(it.client.db_path) as tx:
        row = rules.get(tx, number)
        if not old_post and row["status"] != "open":
            return
        data = draw(tx, row)
    address = old_post or row["message"]
    if not address or not old_post and row["channel"] != str(it.channel_id):
        return await replies.private(it, render("enc_refresh"))
    if not await post_views.edit_at(it, it.channel_id, address, content=data["content"], view=data["view"]):
        await replies.private(it, render("enc_refresh"))


async def refresh(it, outcome):
    if not outcome.tests:
        return
    with get_conn(it.client.db_path) as tx:
        row = tx.execute("SELECT encounter_id FROM eote_initiative WHERE test_id=?", (outcome.tests[0],)).fetchone()
    if row:
        await redraw(it, row[0])


def restore(bot, it):
    code = controls.bare(it.data.get("custom_id", ""))
    if code.startswith("sp:"):
        from apps.eote_bot import spending
        return spending.restore(it, code)
    match = re.fullmatch(r"ec:([1-9][0-9]{0,18}):(initiative|move|withdraw|end|recover)", code)
    if match and int(match[1]) < 2**63:
        return recovery.recover(it, press, int(match[1]), match[2])
    if re.match(r"rv\d+:", code):
        return recovery.recover(it, replies.private, render("old_screen") + "\n" + render("care_reopen"))
    return campaign_screen.reopen_request(bot, it)


async def press(it, number, kind, choice=None, offset=0, post=None, revision=None):
    original = post is None
    post = post or str(it.message.id)
    with get_conn(it.client.db_path) as tx:
        row = rules.get(tx, number)
        cid = row["campaign_id"] if row else None
        why = rules.access(tx, cid, it.user.id, it.channel_id, kind, number, post) if row else None
        current = rules.current(tx, cid) if row else None
        if row and not why:
            items = rules.choices(tx, cid, it.user.id, kind, number)
            if kind == "move" and not choice:
                revisions = {n: sheet.sheet(tx, n)["revision"] for n, _ in items[offset:offset+25]}
            else:
                revisions = {}
            table = campaigns.check_table(tx, it.channel_id, it.user.id)
    if not row:
        return await replies.private(it, render("enc_closed"))
    if why:
        await replies.private(it, str(why.why))
        if original and (not current or current["message"] != post or current["encounter_id"] != number
                         or current["status"] != ("recovery" if kind == "recover" else "open")):
            old = dict(row, message=post, channel=str(it.channel_id), status="recovery" if kind == "recover" else "open")
            await retire(it, old, current=current)
        return
    if kind == "end":
        return await end(it, cid, number, post)
    if not items or choice and choice not in dict(items):
        key = {"recover": "enc_lapsed", "withdraw": "enc_gone"}.get(kind, "enc_choose")
        return await replies.private(it, render(key))
    if not choice and (len(items) > 1 or kind == "withdraw" or table.get("role") in audience.gm_roles()):
        view = sheets.Controls(it)
        async def pick(interaction, value):
            return await press(interaction, number, kind, int(value), post=post, revision=revisions.get(int(value)))
        view.choose_keys([(str(n), name[:100], "") for n, name in items[offset:offset+25]], "",
                         render("enc_" + kind), pick)
        if offset + 25 < len(items):
            view.add(render("sheets_next"), partial(press, number=number, kind=kind, offset=offset+25, post=post))
        return await replies.private(it, render("enc_pick"), view)
    n = choice or items[0][0]
    if kind == "move" or kind == "withdraw":
        return await commit(it, cid, number, kind, post, n, revisions.get(n, revision))
    await it.response.send_modal(Check(it, table, n, number, kind, post))


async def end(it, cid, number, post, *, confirm_button=None):
    action = Action("encounter", None, data=dict(kind="end", encounter=number, choice=None, post=post))
    ask = confirm.Ask("encounter", dict(campaign=cid, encounter=number, post=post))

    async def recovery_offer(interaction, outcome):
        with get_conn(interaction.client.db_path) as tx:
            row = rules.get(tx, number)
        await replies.committed(interaction, publish(interaction, row, outcome.notify))
        await edit_order(interaction, number, post)

    async with _edits:
        await interactions.perform(it, action, rules.write, campaign=cid, ask=ask, confirm=confirm_button,
                                   preview=lambda ctx: action_preview.preview_input(ctx, rules.write, ctx.request.expect),
                                   after=recovery_offer, continuation=partial(again, asked=ask))


async def again(it, confirm, asked):
    data = asked.terms
    await end(it, data["campaign"], data["encounter"], data["post"], confirm_button=confirm)


confirm.asks("encounter", "confirm", again)


async def commit(it, cid, number, kind, post, choice=None, revision=None):
    async with _edits:
        result = rules.submit(it.client.db_path, it.id, it.user.id, it.channel_id, it.guild_id, cid, kind,
                              number, choice, post=post, revision=revision)
        if result.status != "done":
            note = "enc_repeat" if result.status == "replayed" else "enc_gone"
            return await replies.private(it, str(result.why or render(note)))
    await replies.committed(it, announce(it, result, number, kind))


async def announce(it, result, number, kind):
    if kind == "move":
        body, warning, card = result.detail
        if warning and not card:
            body += "\n" + warning
        await interactions.send_public(it, body)
        if warning and card:
            await replies.private(it, warning)
        return
    await interactions.send_public(it, result.detail, notify=result.notify)
    await redraw(it, number)


class Check(announcer.Modal):
    LABELS = True

    def __init__(self, it, table, character, encounter, kind, post):
        super().__init__(title=render("enc_" + kind), timeout=900)
        self.post = post
        self.user, self.channel = it.user.id, it.channel_id
        self.table, self.character, self.encounter, self.kind = table, character, encounter, kind
        data = content()
        self.digest = data.recovery["digest"]
        fields = ("ready", "unsure") if kind == "initiative" else ("compose", "focus")
        options = []
        for field in fields:
            key = data.recovery[field]
            label = data.skills[key]["label"][:75]
            if field == "unsure":
                label += render("enc_default")
            options.append(discord.SelectOption(label=label, value=key, default=field == "unsure"))
        self.skill = discord.ui.Select(options=options, required=True)
        self.add_item(discord.ui.Label(text=render("enc_skill"), component=self.skill))
        self.adjustments = self.add_text(render("enc_adjust"), max_length=300)
        self.destiny = discord.ui.Select(options=[discord.SelectOption(label=render("enc_keep"), default=True),
                                                 discord.SelectOption(label=render("enc_spend"))])
        self.add_item(discord.ui.Label(text=render("dest_title"), component=self.destiny))

        self.inputs = (self.skill, self.adjustments, self.destiny)

    async def on_submit(self, it):
        if not await replies.admit(it, audience.ACTOR, audience.About(channel=self.channel, actor=self.user,
                                                                     private=True), channel=True):
            return
        if not content().recovery or self.digest != content().recovery["digest"]:
            return await replies.private(it, render("recovery_missing"))
        options = dict(self.table, encounter=self.encounter, encounter_post=self.post, purpose=self.kind,
                       adjustments=self.adjustments.value, destiny=self.destiny.values == [render("enc_spend")])
        await rolls.start(it, self.skill.values[0], options, character=self.character)
