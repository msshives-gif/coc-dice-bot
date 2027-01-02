"""Owner inputs for priced changes. Selected rows return to their original section."""
from functools import partial

import discord

from engine.discord import delivery, sheet_fields
from engine.discord import announcer, confirm, pick_controls, replies, sections, sheet_navigation, sheets
from engine.storage import builds
from engine.storage.connection import get_conn
from engine.table import audience, contracts
from engine.table.records import Outcome
from engine.text.i18n import render
from engine.text.post_text import escape_lines
from eotebot import advancement, foundation, sheet, trees
from eotebot.content import content


async def submit(it, kind, character, place, revision, **data):
    section = place.section
    if "tree_row" in data:
        # Cancel can return to the quoted position. A successful write resolves its own destination.
        place = place._replace(section="trees", row=data.pop("tree_row"))
    change = contracts.Change(kind, character, (), "", dict(section=section, **data))
    return await sheets.change(it, change, revision=revision, screen=place)


async def owned(it, *, character, place, revision, row):
    await sheets.show(it, character, key="rows", place=place._replace(section="talents", row=0, window=0))


async def choose(it, kind, *, character, place, revision, row):
    if not content().advancement:
        return await replies.private(it, render("advance_missing"))
    if content().trees and kind != "raise_stat":
        with get_conn(it.client.db_path) as tx:
            state = current(tx, it, character, revision)
            guided = (foundation.draft(tx, character) or {}).get("applied")
        if not state:
            return await replies.private(it, render("advance_stale"))
        if guided:
            place = place._replace(compact=True)
        elif kind == "talent":
            place = place._replace(compact=sheet_navigation.compact_layout(it, "trees"))
        menu = Selection(state, character, place, revision, row)
        if kind == "specialise":
            return await menu.specialisations(it)
        if kind == "place":
            return await menu.placement(it)
        if kind == "tree_buy":
            return await menu.boxes(it, state.listed[row.id-1][1])
        if state.drawings:
            return await menu.held(it)
    if kind in ("place", "tree_buy"):
        return await replies.private(it, render("tree_changed"))
    if kind != "raise_stat":
        return await it.response.send_modal(Purchase(it, kind, character, place, revision))
    view = sheets.Controls(it)

    async def selected(interaction, key):
        await submit(interaction, kind, character, place, revision, code=key)

    with get_conn(it.client.db_path) as tx:
        if not owns_revision(tx, it, character, revision):
            return await replies.private(it, render("advance_stale"))
        scores = sheet.scores(tx, character)
    options = []
    for k, label in content().characteristics.items():
        score = scores.get(k)
        detail = ""
        if score:
            book = content().advancement
            if score >= book["characteristic_cap"]:
                detail = render("advance_at_cap", score=score)
            else:
                detail = render("advance_raise_price", score=score, next=score+1,
                                price=advancement.raise_price(book, score))
        options.append((k, label, detail))
    view.choose_keys(options, "", render("advance_raise"), selected)
    await offer(it, render("advance_score"), view, character, revision)


async def offer(it, text, view, character, revision):
    with get_conn(it.client.db_path) as tx:
        guided = sections.attach_return(tx, it, view, character, revision, "xp_step", render("build_back"))
    if guided:
        return await replies.screen(it, text, view)
    await replies.private(it, text, view)


def owns_revision(tx, it, character, revision):
    return tx.execute("SELECT 1 FROM live_characters WHERE character_id=? AND owner=? AND revision=?",
                      (character, str(builds.owner(it.user.id, character)), revision)).fetchone() is not None


def current(tx, it, character, revision):
    if content().trees and owns_revision(tx, it, character, revision):
        return advancement.model(tx, sheet.sheet(tx, character))


class Selection:
    """Private menus carry the displayed prices and drawing through to the sheet writer."""
    def __init__(self, state, character, place, revision, row):
        self.state, self.character, self.place, self.revision = state, character, place, revision
        self.row = row
        self.shown = advancement.stamps(content())

    async def menu(self, it, options, title, selected, text="", page=0):
        shown, page, count = pick_controls.window(options, page)
        view = sheets.Controls(it)

        async def pick(interaction, key):
            if self.shown != advancement.stamps(content()):
                return await replies.private(interaction, render("tree_changed"))
            with get_conn(interaction.client.db_path) as tx:
                state = current(tx, interaction, self.character, self.revision)
            if not state:
                return await replies.private(interaction, render("advance_stale"))
            if key not in {choice[0] for choice in shown}:
                return await replies.private(interaction, render("advance_box"))
            await selected(interaction, key)

        view.choose_keys(shown, "", title, pick)
        for target, caption in ((page-1, "sheets_previous"), (page+1, "sheets_next")):
            if 0 <= target < count:
                view.add(render(caption), partial(self.menu, options=options, title=title, selected=selected,
                                                  text=text, page=target))
        await offer(it, text or title, view, self.character, self.revision)

    async def submit(self, it, kind, **data):
        await submit(it, kind, self.character, self.place, self.revision, **self.shown, **data)

    async def typed(self, it, kind):
        await it.response.send_modal(Purchase(it, kind, self.character, self.place, self.revision))

    async def specialisations(self, it):
        if not self.state.listed:
            return await replies.private(it, render("advance_first"))
        options = []
        for key, item in self.state.specs.items():
            if key not in self.state.drawings:
                career = self.state.careers[item["career"]]["label"]
                price, note = self.state.specialisation(key)
                options.append((key, f'{item["label"]} · {career}', render("tree_rate", note=render(note), price=price)))
        options.append(("-", render("tree_other"), render("tree_typed")))

        async def selected(interaction, key):
            if key == "-":
                return await self.typed(interaction, "specialise")
            await self.submit(interaction, "specialise", spec=key)

        await self.menu(it, options, render("advance_specialise"), selected)

    async def held(self, it):
        if len(self.state.listed) == 1:
            return await self.boxes(it, self.state.listed[0][1])
        options = [(str(i), name, "" if key else render("tree_typed"))
                   for i, (name, key) in enumerate(self.state.listed)]
        options.sort(key=lambda opt: bool(opt[2]))

        async def selected(interaction, key):
            await self.boxes(interaction, self.state.listed[int(key)][1])

        await self.menu(it, options, render("tree_choose"), selected)

    async def boxes(self, it, key):
        if not key:
            return await self.typed(it, "talent")
        if self.place.compact:
            text = "\n".join((sheet.sheet_title(self.state.row), *self.state.narrow(key)))
        else:
            text = "\n".join((escape_lines(self.state.specs[key]["label"]), *self.state.grid(key)))
        options = list(self.state.options(key))
        if not options:
            return await offer(it, text + "\n" + render("tree_done"), sheets.Controls(it),
                               self.character, self.revision)

        async def selected(interaction, box):
            row = next(i for i, (_, spec) in enumerate(self.state.listed, 1) if spec == key)
            await self.submit(interaction, "box", spec=key, box=int(box), tree_row=row)

        await self.menu(it, options, render("tree_select"), selected, text)

    async def placement(self, it):
        n = self.row.id
        key = self.state.sources.get(n)
        options = [(str(b), self.state.box_label(key, b),
                    render("tree_compare", paid=self.state.entries[n]["paid"],
                           price=self.state.prices["talents"][str(trees.tier(b))]))
                   for b in self.state.choices(n)]
        if not options:
            return await replies.private(it, render("tree_no_place"))

        async def selected(interaction, box):
            await self.submit(interaction, "place", spec=key, box=int(box), row=n)

        await self.menu(it, options, render("tree_place"), selected)


class Purchase(announcer.Modal):
    keep_draft = True
    capture_submission = sheet_fields.capture
    retry_view = sheets.Controls
    LABELS = True

    def __init__(self, it, kind, character, place, revision):
        super().__init__(title=render("advance_" + kind), timeout=900)
        self.about = audience.About(channel=it.channel_id, actor=it.user.id, private=True)
        self.kind, self.character, self.place, self.revision = kind, character, place, revision
        self.shown = advancement.stamps(content())
        self.fields = {"name": self.add_text(render("advance_name_label"), required=True, max_length=55)}
        if kind == "talent":
            self.fields["tree"] = self.add_text(render("advance_tree"), required=True, max_length=100)
            self.fields["tier"] = self.add_text(render("advance_tier"), required=True, max_length=1)
        else:
            self.fields["career"] = self.add_text(render("advance_career"), required=True, max_length=1)

        self.tag_retry(it, self)

    def tag_retry(self, it, view):
        sheets.tag(view, it, "rows", self.character, 0, self.place, marker=sheet_fields.box_marker(self.kind))

    def current(self, it, previous):
        return sheets.draw(it, self.character, "rows", place=self.place, opened=self.revision)

    async def retry(self, it, draft):
        with get_conn(it.client.db_path) as tx:
            if not owns_revision(tx, it, self.character, self.revision) or self.shown != advancement.stamps(content()):
                return await draft.current(it, render("advance_stale"))
        form = Purchase(it, self.kind, self.character, self.place, self.revision)
        for field, text in zip(form.fields.values(), draft.values, strict=True):
            field.default = text
        await it.response.send_modal(form)

    async def on_submit(self, it):
        if not await replies.admit(it, audience.ACTOR, self.about, channel=True):
            return
        draft = delivery.record(it).draft
        if self.shown != advancement.stamps(content()):
            return await draft.current(it, render("tree_changed"))
        data = {k: sheet_fields.submitted(it, item).strip() for k, item in self.fields.items()}
        data.update(self.shown)
        if self.kind == "talent":
            with get_conn(it.client.db_path) as tx:
                if not owns_revision(tx, it, self.character, self.revision):
                    terms = None
                else:
                    row = sheet.sheet(tx, self.character)
                    terms = advancement.talent_terms(tx, row, data)
            if not terms:
                return await draft.current(it, render("advance_stale"))
            if isinstance(terms, Outcome):
                return await draft.blocked(it, header=str(terms.why))
            if content().trees:
                data["tree_row"] = next(i for i, name in enumerate(trees.names(row), 1)
                                        if name.casefold() == data["tree"].casefold())
            price, label, free = terms
            if free:
                return await self.alternatives(it, row, data, label, price)
        await submit(it, self.kind, self.character, self.place, self.revision, **data)

    async def alternatives(self, it, row, data, label, price):
        view = sheets.Controls(it)
        paid, cancel = confirm.buttons(render("advance_paid"), render("action_cancel"))
        free, _ = confirm.buttons(render("advance_free"), render("action_cancel"))
        paid.style = free.style = discord.ButtonStyle.success
        closed = False

        async def decide(interaction, choice):
            nonlocal closed
            if closed:
                return await replies.private(interaction, render("advance_stale"))
            closed = True
            if choice is None:
                if builds.current.get() or self.place.compact:
                    return await sheets.show(interaction, self.character, key="rows", place=self.place)
                return await replies.edit_private(interaction, render("action_cancelled"), None)
            await submit(interaction, self.kind, self.character, self.place, self.revision, **data,
                         free=choice, revision_stamp=self.revision)

        data["book"] = content().advancement["digest"]
        for button, choice in ((paid, False), (free, True), (cancel, None)):
            button.callback = partial(decide, choice=choice)
            view.add_item(button)
        text = advancement.quote(row, label, price)
        if row["experience"] < price:
            paid.disabled = True
            text = label + "\n" + render("advance_short", need=price, have=row["experience"])
        await offer(it, "\n".join((text, render("advance_links"), render("advance_again", left=row["experience"]))),
                    view, self.character, self.revision)


async def raise_stat(it, **kwargs):
    await choose(it, "raise_stat", **kwargs)


async def specialise(it, **kwargs):
    await choose(it, "specialise", **kwargs)


async def talent(it, **kwargs):
    await choose(it, "talent", **kwargs)


async def tree_buy(it, **kwargs):
    await choose(it, "tree_buy", **kwargs)


async def placement(it, **kwargs):
    await choose(it, "place", **kwargs)


def tips():
    return dict(trees=render("tree_tips" if content().trees else "tree_old_tips"))
