"""Owner inputs for priced changes. Selected rows return to their original section."""
from functools import partial

from engine.discord import announcer, confirm, replies, sheets
from engine.storage.connection import get_conn
from engine.table import audience, contracts
from engine.table.records import Outcome
from engine.text.i18n import render
from eotebot import advancement, sheet
from eotebot.content import content


async def submit(it, kind, character, place, revision, **data):
    change = contracts.Change(kind, character, (), "", dict(section=place.section, **data))
    return await sheets.change(it, change, revision=revision, screen=place)


async def choose(it, kind, *, character, place, revision, row):
    if not content().advancement:
        return await replies.private(it, render("advance_missing"))
    if kind != "raise_stat":
        return await it.response.send_modal(Purchase(it, kind, character, place, revision))
    view = sheets.Controls(it)

    async def selected(interaction, key):
        await submit(interaction, kind, character, place, revision, code=key)

    options = [(k, label, "") for k, label in content().characteristics.items()]
    view.choose_keys(options, "", render("advance_raise"), selected)
    await replies.private(it, render("advance_score"), view)


class Purchase(announcer.Modal):
    LABELS = True

    def __init__(self, it, kind, character, place, revision):
        super().__init__(title=render("advance_" + kind), timeout=900)
        self.about = audience.About(channel=it.channel_id, actor=it.user.id, private=True)
        self.kind, self.character, self.place, self.revision = kind, character, place, revision
        self.fields = {"name": self.add_text(render("advance_name_label"), required=True, max_length=55)}
        if kind == "talent":
            self.fields["tree"] = self.add_text(render("advance_tree"), required=True, max_length=100)
            self.fields["tier"] = self.add_text(render("advance_tier"), required=True, max_length=1)
        else:
            self.fields["career"] = self.add_text(render("advance_career"), required=True, max_length=1)

    async def on_submit(self, it):
        if not await replies.admit(it, audience.ACTOR, self.about, channel=True):
            return
        data = {k: item.value.strip() for k, item in self.fields.items()}
        if self.kind == "talent":
            with get_conn(it.client.db_path) as tx:
                if str(it.user.id) not in dict(tx.execute(
                        "SELECT owner,revision FROM live_characters WHERE character_id=? AND revision=?",
                        (self.character, self.revision))):
                    terms = None
                else:
                    row = sheet.sheet(tx, self.character)
                    terms = advancement.talent_terms(tx, row, data)
            if not terms:
                return await replies.private(it, render("advance_stale"))
            if isinstance(terms, Outcome):
                return await replies.private(it, str(terms.why))
            price, label, free = terms
            if free:
                return await self.alternatives(it, row, data, label, price)
        await submit(it, self.kind, self.character, self.place, self.revision, **data)

    async def alternatives(self, it, row, data, label, price):
        view = sheets.Controls(it)
        paid, cancel = confirm.buttons(render("advance_paid"), render("action_cancel"))
        free, _ = confirm.buttons(render("advance_free"), render("action_cancel"))
        closed = False

        async def decide(interaction, choice):
            nonlocal closed
            if closed:
                return await replies.private(interaction, render("advance_stale"))
            closed = True
            if choice is None:
                return await replies.edit_private(interaction, render("action_cancelled"), None)
            await submit(interaction, self.kind, self.character, self.place, self.revision, **data,
                         free=choice, book=book, revision_stamp=self.revision)

        book = content().advancement["digest"]
        for button, choice in ((paid, False), (free, True), (cancel, None)):
            button.callback = partial(decide, choice=choice)
            view.add_item(button)
        text = advancement.quote(row, label, price)
        if row["experience"] < price:
            paid.disabled = True
            text = label + "\n" + render("advance_short", need=price, have=row["experience"])
        await replies.private(it, "\n".join((text, render("advance_links"),
                                             render("advance_again", left=row["experience"]))), view)


async def raise_stat(it, **kwargs):
    await choose(it, "raise_stat", **kwargs)


async def specialise(it, **kwargs):
    await choose(it, "specialise", **kwargs)


async def talent(it, **kwargs):
    await choose(it, "talent", **kwargs)
