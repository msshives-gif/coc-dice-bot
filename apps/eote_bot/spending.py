"""Private combat menus on public readings and on their history copies."""
from functools import partial
import re
import time

import discord
from engine.discord import announcer, confirm, interactions, recovery, replies, roll_posts, rolls, sheets
from engine.storage.connection import get_conn
from engine.table import action_preview, audience, authority, results
from engine.table.records import Action
from engine.text.i18n import render
from eotebot import cards, sheet, spending as rules
from eotebot.content import content


def restore(it, code):
    match = re.fullmatch(r"sp:([1-9][0-9]{0,18}):(good|bad)", code)
    if match and int(match[1]) < 2**63:
        return recovery.recover(it, menu, int(match[1]), match[2])
    return recovery.recover(it, replies.private, render("control_newer"))


def controls(tx, state, viewer, place, buttons):
    if not content().spending:
        return
    for test in state.histories:
        if (state.post and state.post != test.id) or not rules.eligible(test):
            continue
        rows = rules.ledger(tx, test)
        if not rules.show_spending(test, rows):
            continue
        expired = rules.closed(tx, test, state.now)
        for side in ("good", "bad"):
            if side == "bad" and not test.campaign:
                continue
            if not any(rules.balance(test.history[0].record["net"], [], side)):
                continue
            if place == "private":
                gm = side == "bad" or cards.campaign(tx, test.character)
                if not (audience.is_gm(tx, test.campaign, viewer.user) if gm else test.roller == viewer.user):
                    continue
            grey = expired or not any(rules.remaining(test, rows, side))
            label = render("spend_button_" + side)
            if len(state.histories) > 1:
                label += f" #{test.shown}"
            item = discord.ui.Button(label=label, custom_id=f"sp:{test.id}:{side}", disabled=bool(grey))
            item.callback = partial(menu, number=test.id, side=side)
            buttons.append(item)


async def menu(it, number, side, offset=0):
    with get_conn(it.client.db_path) as tx:
        why = "spend_closed"
        if results.readable(tx, number, str(it.user.id), "private"):
            test = results.recorded_test(tx, number)
            why = rules.access(tx, test, side, str(it.user.id), it.channel_id, int(time.time()))
            if not why:
                row = sheet.sheet(tx, test.character)
                rows = rules.ledger(tx, test)
                remaining = rules.remaining(test, rows, side)
                notes = []
                choices = list(rules.options(test, side, rows, row, notes))
                if not any(remaining):
                    why = "spend_again"
    if why:
        await replies.private(it, render(why))
        if why in ("spend_late", "spend_again", "spend_legacy"):
            await roll_posts.Posts(it, rolls.press).redraw(number)
        return
    view = sheets.Controls(it)
    args = dict(test_id=number, side=side)
    lines = [render("spend_left", budget=rules.budget(side, remaining)), render("spend_manual")]
    if notes:
        lines.extend((render("spend_agree"), *notes))
    if side == "good":
        if bought := rules.purchase(test):
            lines.append(render("spend_bought", paid=rules.budget(side, (bought["ordinary"], bought["special"]))))
        if rules.shot(test):
            lines.append(render("spend_critical"))
        if any(o["role"] == "recover_strain" for o in content().spending.values()):
            no_track = row["variant"] in ("rival", "minion")
            if no_track or not row["strain"]:
                lines.append(render("spend_no_track" if no_track else "spend_zero"))
                view.add(render("spend_recover"), None, disabled=True)
            else:
                lines.append(render("spend_max", limit=row["strain"]))
    if offset >= len(choices):
        offset = 0

    async def choose(interaction, key):
        choice = next(o for o in choices if o.key == key)
        if choice.repeat:
            limit = row["strain"] if choice.role == "recover_strain" else None
            form = Payment(interaction, choice.label, dict(args, key=key), limit)
            return await interaction.response.send_modal(form)
        await submit(interaction, dict(args, key=key, count=1))

    page = choices[offset:offset+25]
    if page:
        view.choose_keys([(o.key, o.label, rules.budget(side, (o.ordinary, o.special))) for o in page],
                         "", render("spend_select"), choose)
    if offset:
        view.add(render("sheets_previous"), partial(menu, number=number, side=side, offset=offset-25))
    if len(choices) > offset + 25:
        view.add(render("sheets_next"), partial(menu, number=number, side=side, offset=offset+25))

    async def other(interaction):
        await interaction.response.send_modal(Payment(interaction, render("spend_other"), dict(args, key="other")))

    view.add(render("spend_other"), other)
    await replies.private(it, "\n".join(lines), view)


class Payment(announcer.Modal):
    LABELS = True

    def __init__(self, it, title, data, maximum=None):
        super().__init__(title=title[:45], timeout=900)
        self.about = audience.About(channel=it.channel_id, actor=it.user.id, private=True)
        self.terms = data
        if data["key"] == "other":
            self.label = self.add_text(render("spend_label"), required=True, max_length=60)
            names = ("advantage", "triumph") if data["side"] == "good" else ("threat", "despair")
            self.cost = [self.add_text(render("symbol_" + k), required=True, max_length=2) for k in names]
        else:
            label = render("spend_up_to", limit=maximum) if maximum else render("spend_count")
            self.cost = [self.add_text(label, required=True, max_length=2)]

    async def on_submit(self, it):
        if not await replies.admit(it, audience.ACTOR, self.about, channel=True):
            return
        if not all(item.value.isascii() and item.value.isdecimal() for item in self.cost):
            return await replies.private(it, render("spend_cost"))
        values = [int(item.value) for item in self.cost]
        data = dict(self.terms, count=1)
        if len(values) == 2:
            data.update(label=self.label.value, ordinary=values[0], special=values[1])
        else:
            data["count"] = values[0]
        await submit(it, data)


async def submit(it, data, button=None):
    number = data["test_id"]
    with get_conn(it.client.db_path) as tx:
        test = results.recorded_test(tx, number)
    action = Action("spend", test.character, data=data)

    def quote(call):
        result = rules.write(call)
        if result.status == "refused":
            raise authority.Cancel(result)
        return result

    async def refresh(interaction, outcome):
        await roll_posts.Posts(interaction, rolls.press).redraw(number, saved=True)

    await interactions.perform(it, action, rules.write, campaign=test.campaign, confirm=button, after=refresh,
                               ask=confirm.Ask("symbols", data),
                               preview=lambda ctx: action_preview.preview_input(ctx, quote, ctx.request.expect))


async def again(it, button, asked):
    await submit(it, asked.terms, button)


confirm.asks("symbols", "sheet_view", again)
