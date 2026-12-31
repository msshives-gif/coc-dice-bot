"""Public choices use the same locked changes and signed GM log as the Wounds section."""
from functools import partial
import logging

import discord
from discord import app_commands

from engine.discord import (
    announcer, confirm, contests, controls, delivery, interactions, post_views, replies, roll_posts, rolls,
    roll_redraw, sheet_receipts, sheets,
)
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.table import actions, audience, contracts, results
from engine.table.journal import version_of
from engine.table.records import Expect, Request, Viewer
from engine.text.i18n import render
from imbot import cast, combatants, corruption, corruption_changes, payments
from imbot.catalogue_corruption import CORRUPTION
from imbot.sheet import balance
from imbot.wound_text import sheet_name
from imbot.subjects import rules_in_force
from imbot.wound_changes import AMOUNT_LIMIT


Amount = app_commands.Range[int, -AMOUNT_LIMIT, AMOUNT_LIMIT]
description = CORRUPTION["corr_command"]
describe = dict(amount=CORRUPTION["corr_amount"], modifier=CORRUPTION["corr_modifier"],
                correction=CORRUPTION["corr_correction"])
row_help = {k: CORRUPTION["corr_"+k] for k in ("kind", "name", "summary", "row")}
row_help["remove"] = CORRUPTION["corr_remove_arg"]
log = logging.getLogger(__name__)


def _code(event, suffix):
    return f"corruption:{event}:{suffix}" if event else "corruption:" + suffix


def _retirement(tx, event):
    return tx.execute("SELECT reason FROM events WHERE event_id>? AND follows=? AND kind='corruption' "
                      "AND reason IN ('archived','deleted')", (event, event)).fetchone()


def closed(it):
    """An expired view and a live press can both identify the exact cancelled offer."""
    custom = controls.bare(it.data.get("custom_id", ""))
    event, sep, _ = custom.removeprefix("corruption:").partition(":")
    if sep and event.isdecimal() and int(event) < 2**63:
        with get_conn(it.client.db_path) as tx:
            row = _retirement(tx, int(event))
        if row:
            return confirm.settled("stale", row[0], "en")


async def refresh_retired(it, offer):
    with get_conn(it.client.db_path) as tx:
        copies = tx.execute("SELECT destination,message_id FROM posts WHERE about_kind='event' AND about_id=? "
                            "AND private=0 AND json_extract(context,'$') LIKE 'corruption:%'", (offer.event,)).fetchall()
        test = results.recorded_test(tx, offer.test) if offer.test else None
        message = results.post_id(tx, test.id, test.channel) if test else None
    for channel, post in copies:
        if not await post_views.edit_at(it, channel, post):
            log.warning("Could not retire Corruption offer on %s", post)
    if message:
        if not await roll_redraw.redraw_saved(it, rolls.press, test.channel, test.id, message, controls_only=True):
            log.warning("Could not retire Corruption test on %s", message)


def sheet_link(tx, viewer, view):
    if viewer.access != audience.EDIT or viewer.place != "private":
        return
    if not tx.execute("SELECT 1 FROM characters WHERE character_id=? AND variant='im'", (viewer.character,)).fetchone():
        return
    track = corruption.read(tx, viewer.character)
    if track.pending or track.due or track.test:
        view.add(render("corr_post"), partial(post, sheet=viewer.character, standalone=True))


class TestOptions(announcer.Modal):
    def __init__(self, sheet, revision, key, event):
        super().__init__(title=render("corr_dice"), timeout=900)
        self.custom_id = _code(event, self.custom_id)
        self.sheet, self.revision, self.key = sheet, revision, key
        self.fields = {k: self.add_text(render(label), required=False, max_length=4)
                       for k, label in (("buy", "corr_buy"), ("buy_extra", "corr_extra_buy"),
                                        ("choose", "corr_choose"), ("advantage", "opt_advantage"),
                                        ("disadvantage", "opt_disadvantage"))}

    async def on_submit(self, interaction):
        if reason := closed(interaction):
            return await replies.private(interaction, reason)
        values = {k: v.value.strip() for k, v in self.fields.items() if v.value.strip()}
        if any(not s.isdecimal() for s in values.values()):
            return await replies.private(interaction, render("roll_options"))
        return await start(interaction, self.sheet, self.revision, self.key, None,
                           {k: int(v) for k, v in values.items()})


async def start(it, sheet, revision, key, campaign, params):
    return await rolls.start(it, corruption_changes.subject_key(key), dict(params, corruption=key),
                             character=sheet, campaign=campaign, expect=Expect.sheet(sheet, revision))


def _button(label, event, *, disabled=False):
    item = discord.ui.Button(label=label[:80], disabled=disabled)
    item.custom_id = _code(event, item.custom_id)
    return item


def roll_controls(tx, test, buttons):
    if not test.character or not tx.execute("SELECT 1 FROM im_corruption WHERE character_id=? AND test_id=?",
                                            (test.character, test.id)).fetchone():
        return
    revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (test.character,)).fetchone()
    track = corruption.read(tx, test.character)
    event = corruption_changes.offer_event(tx, test.character, track)
    for key, label in corruption_changes.options(track):
        button = _button(label, event)
        button.callback = partial(settle, sheet=test.character, choice=key, revision=revision,
                                  test=test.id, version=test.version, channel=test.channel)
        buttons.append(button)


async def settle(it, *, sheet, choice, revision, test, version, channel):
    if reason := closed(it):
        return await replies.private(it, reason)
    actor = str(it.user.id)
    with get_conn(it.client.db_path) as tx:
        link = linked_channel(tx, it.channel_id)
        owner = audience.sheet_access(tx, actor, sheet)
        cid = link[0] if link else None
        gm = cid and audience.is_gm(tx, cid, actor) and cast.eligible(tx, cid, sheet)
    if not (owner or gm):
        return await replies.private(it, render("corr_denied"))
    if str(it.channel_id) != channel:
        return await replies.private(it, render("corr_late"))
    return await post(it, sheet, campaign=None if owner else cid, choice=choice, revision=revision,
                      test=test, version=version, standalone=True)


class Choices(announcer.View):
    def __init__(self, tx, sheet, track, campaign, channel, link, private, *, path, detail=False):
        super().__init__(timeout=900)
        self.sheet, self.campaign, self.channel, self.link = sheet, campaign, channel, link
        self.private, self.pending, self.detail = private, track.pending, detail
        self.test = track.test
        self.path, self.event = path, corruption_changes.offer_event(tx, sheet, track)
        self.closed_during_send = False
        self.version = version_of(tx, track.test) if track.test else None
        self.revision, = tx.execute("SELECT revision FROM characters WHERE character_id=?", (sheet,)).fetchone()
        for key, label in corruption_changes.options(track):
            disabled = False
            if key == "pair" and not (private or detail):
                continue
            if private and key in corruption_changes.TEST_KEYS:
                continue
            if key == "burn":
                if private or not detail:
                    continue
                try:
                    payments.plan(balance(tx, sheet), ("burn",), rules_in_force(tx, campaign, sheet).values)
                except ValueError:
                    disabled = True
            self.button(key, label, disabled)
            if detail and key in corruption_changes.TEST_KEYS:
                self.button("pre"+key, render("corr_pre")+" · "+label)
        if not detail and not private:
            self.button("view", render("corr_view"))

    def on_held(self):
        if not self.event or self.private or self.detail:
            return
        saved = post_views.remember_event(self, self.path, self.event, "corruption",
                                          multiple=True, closed=_retirement)
        self.closed_during_send = saved is False

    def button(self, key, label, disabled=False):
        button = _button(label, self.event, disabled=disabled)
        button.callback = partial(self.choose, key=key)
        self.add_item(button)

    async def choose(self, it, *, key):
        if reason := closed(it):
            return await replies.private(it, reason)
        actor = str(it.user.id)
        with get_conn(it.client.db_path) as tx:
            same = str(it.channel_id) == self.channel and tuple(linked_channel(tx, it.channel_id) or ()) == self.link
            owner = audience.sheet_access(tx, actor, self.sheet)
            cid = self.campaign
            gm = cid and audience.is_gm(tx, cid, actor) and cast.eligible(tx, cid, self.sheet)
            current = tx.execute("SELECT revision FROM characters WHERE character_id=?", (self.sheet,)).fetchone()
        if not (owner and not self.private or gm and key != "burn"):
            return await replies.private(it, render("corr_owner_burn" if key == "burn" else "corr_denied"))
        if not same or not current or current[0] != self.revision:
            if same and current and key in ("accept", "apply"):
                with get_conn(it.client.db_path) as tx:
                    why = corruption_changes.settled(tx, self.sheet, key, self.test)
                if why:
                    return await replies.private(it, render(why))
            return await replies.private(it, render("corr_late"))
        if key == "burn":
            change = contracts.Change("corr_burn", self.sheet, (), "", dict(pending=self.pending))
            return await sheets.change(it, change, revision=self.revision, command=True)
        campaign = cid if not owner or self.private else None
        if key.startswith("pre"):
            if not owner:
                return await replies.private(it, render("corr_owner_options"))
            return await it.response.send_modal(TestOptions(self.sheet, self.revision, key[3:], self.event))
        if key in corruption_changes.TEST_KEYS:
            return await start(it, self.sheet, self.revision, key, campaign, {})
        return await post(it, self.sheet, campaign=campaign, choice=None if key == "view" else key,
                          revision=self.revision, test=self.test, version=self.version,
                          details=key == "view", standalone=self.detail,
                          source=self if not self.private and not self.detail else None)


async def post(it, sheet, amount=None, modifier=0, *, campaign=None, choice=None, revision=None, explicit=False,
               correction=False, kind=None, name=None, summary=None, row=None, remove=False,
               test=None, version=None, details=False, standalone=False, source=None):
    path, channel, actor = it.client.db_path, str(it.channel_id), str(it.user.id)
    fields = any(v is not None for v in (kind, name, summary))
    manual = fields or row is not None or remove
    if (modifier and (not amount or amount < 0 or correction) or correction and not amount
            or manual and (not campaign or amount is not None or remove == fields or remove and not row)):
        return await replies.private(it, render("corr_args"))
    with get_conn(path) as tx:
        sheet_receipts.guard_link(tx, channel)
        link = tuple(linked_channel(tx, channel) or ())
        allowed = (not combatants.card(tx, sheet) and audience.sheet_access(tx, actor, sheet, campaign)
                   and (not campaign or cast.eligible(tx, campaign, sheet) and audience.is_gm(tx, campaign, actor)))
    if not allowed:
        return await replies.private(it, render("corr_denied"))
    private = bool(campaign and (not link or link[0] != campaign))
    result = None
    if choice or amount is not None or manual:
        data = dict(amount=amount, modifier=modifier, choice=choice, correction=correction, test=test, version=version)
        if manual:
            data.update(manual=True, kind=kind, name=name, summary=summary, row=row)
        if campaign:
            data.update(operation="corruption", linked=not private, explicit=explicit or private)
        change = contracts.Change("gm" if campaign else "corruption", sheet, (), "", data)
        if campaign and correction:
            return await sheets.change(it, change, command=True, campaign=campaign)
        expect = Expect() if revision is None else Expect.sheet(sheet, revision)
        request = Request(str(it.id), actor, channel, change.action(), expect,
                          campaign=campaign, in_place=campaign is None)
        result = actions.run(path, request, partial(contracts.make_change, change=change))
        if result.status == "replayed":
            return await replies.private(it, render("action_saved"))
        if result.status != "done":
            if choice == "apply" and result.why == "out_of_date":
                with get_conn(path) as tx:
                    why = corruption_changes.settled(tx, sheet, choice, test)
                if why:
                    return await replies.private(it, render(why))
            return await interactions.present(it, result, sheet)

    async def deliver(it):
        with get_conn(path) as tx:
            sheet_receipts.guard_link(tx, channel)
            viewer = Viewer(actor, None if campaign else sheet)
            track = corruption.read(tx, sheet)
            cid = campaign or (link[0] if link and cast.eligible(tx, link[0], sheet) else None)
            view = Choices(tx, sheet, track, cid, channel, link, private, path=path, detail=details)
            # A review without an amount writes no event: point to GM changes only once the owner's sheet has them.
            unlinked = [render("corr_unlinked")] if private and cast.logged(tx, sheet) else []
            if result:
                personal = "\n".join(contracts.tell(tx, result, viewer, "private"))
                public = "\n".join(contracts.tell(tx, result, viewer, "channel"))
            else:
                personal = "\n".join([render("corr_resume"), *corruption_changes.details(track), *track.counts()])
                public = render("corr_owner", name=sheet_name(tx, sheet), change=render("corr_open"))
        if private:
            personal += "\n"+" ".join([*unlinked, render("corr_link")])
        if private or details or not result and not (track.pending or track.due or track.test):
            return await replies.private(it, personal, view if view.children and (private or details) else None,
                                         allowed_mentions=discord.AllowedMentions.none())
        if result and personal != public:
            await replies.private(it, personal, allowed_mentions=discord.AllowedMentions.none())

        def check():
            with get_conn(path) as tx:
                sheet_receipts.guard_link(tx, channel)
        sent = await announcer.post(it, public, view, check=check, standalone=standalone or bool(result),
                                    notify=result.notify if result else ())
        if view.closed_during_send:
            await post_views.edit_at(it, view.post_channel_id, view.message.id)
        if sent is delivery.Status.DELIVERED and source and choice in ("take", "apply"):
            await contests.retire(it, path, it.message, view=source)
        if test and choice in ("apply", "discard"):
            await roll_posts.Posts(it, rolls.press).redraw(test, saved=True)
        return sent

    if result:
        return await replies.committed(it, deliver(it))
    return await deliver(it)
