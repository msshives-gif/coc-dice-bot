"""Finish a saved Push. The receipt holds only presentation still owed, never a Discord token."""
from dataclasses import asdict
import logging
from types import SimpleNamespace

import discord

from engine.launch import between_items
from engine.table import shown_ids
from engine.discord import action_groups, sheet_receipts, delivery, replies, roll_address
from engine.discord.post_views import hold
from engine.storage.channel_links import in_channel, linked_channel
from engine.storage.connection import get_conn, using_connection
from engine.table import audience, receipts, results
from engine.text import limits
from engine.text.i18n import render

from cocbot.campaigns import standing
from cocbot.db import sheet_outbox
from cocbot.pulp import judged, psychic, states
from cocbot.rolls.service import RollService
from cocbot.ui.roll_text import actor_name
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.play.rolls.check_post import roll_embed
from apps.discord_bot.play.rolls.roll_actions import current_card, roll_number, sent_roll

log = logging.getLogger(__name__)


def save(tx, host, result, reduce):
    """Still inside the answer transaction. Capture the consequences that can change after commit."""
    from apps.discord_bot.play.rolls import psychic_costs as costs
    from apps.discord_bot.play.wounds.rest_recovery_views import recovery_change

    out, (undone, intelligence, recovery, payment, _) = result.detail
    child, p, it = out.roll, host.parent, host.origin
    request, = tx.execute("SELECT request FROM tests WHERE test_id=?", (child.id,)).fetchone()
    steps = {}
    source = host.source
    copy = getattr(getattr(source, "flags", None), "ephemeral", False)
    if copy or getattr(p, "private_origin", False):
        steps["copy"] = True
    who = actor_name(child, it.user.display_name)
    text = render("push_post", p.lang, who=who, id=out.first.shown) + " " + " ".join(host.line.split())
    for note in getattr(reduce, "notes", ()):
        text += "\n" + note
    steps["child"] = limits.fit(text, limits.MESSAGE)
    if not child.private:
        # The current interaction can be the later choice, not the original submission.
        with using_connection(host.path, tx):
            host.changes = sheet_receipts.Receipt()
            sheet_outbox.mark(host.path, host.changes.ids, "quiet")
        address = roll_address.public_address(child.channel_id, source) if not copy else None
        steps["original"] = address[1] if address else None
    if undone:
        steps["undo"] = asdict(undone)
    if recovery:
        steps["recovery"] = recovery_change(recovery, p.lang, True)
    if payment:
        with using_connection(host.path, tx):
            extra, hit = costs._wound(tx, payment, it.user.id, it.guild_id, it.channel_id, p.lang)
            text = costs.changed_cost_text(payment, child, p.lang, extra, costs._hp_max(host.path, payment.payment), True)
        value = dict(text=text)
        if hit:
            wound, changes, res = hit
            value.update(payment=asdict(payment.payment), outcome=wound.outcome,
                         changes=[asdict(c) for c in changes],
                         event=res.hp_event_id if res else None)
        steps["payment"] = value
    if intelligence:
        loss, reading = intelligence
        steps["int"] = dict(loss=loss, reading=asdict(reading))
    receipts.schedule(tx, request, dict(name=p.display_name, lang=p.lang, extra=list(p.extra_lines), steps=steps))


def notice(path, child, lang, key, data):
    if key == "undo":
        from apps.discord_bot.play.rolls.judged_undo import undone_text, undone_view
        u = judged.Undone(**data)
        return undone_text(u, lang), undone_view(path, u, lang)
    if key == "int":
        from apps.discord_bot.play.sanity.sanity_day_views import int_text, news_for
        from cocbot.campaigns.sanity_int import IntResult, Insanity
        news = news_for(path, child.user_id, child.campaign_id, child.investigator_id, data["loss"], lang)
        if news is None:
            raise LookupError("Missing loss for changed reading")
        reading = dict(data["reading"])
        if reading["insanity"]:
            reading["insanity"] = Insanity(**reading["insanity"])
        return int_text(path, news, IntResult(**reading), lang)
    if key == "payment":
        from apps.discord_bot.play.rolls.psychic_costs import wound_buttons
        view = None
        if "payment" in data:
            ctx = Ctx(path, int(child.user_id), int(child.guild_id) if child.guild_id else None, lang,
                      int(child.channel_id))
            event = (child.campaign_id, child.investigator_id, data["event"]) if data["event"] else None
            view = wound_buttons(ctx, f"b14l_ps:{child.id}", psychic.Payment(**data["payment"]), data["outcome"],
                                 [states.StateChange(**c) for c in data["changes"]], event)
        return data["text"], view
    if key == "recovery":
        return data, None
    raise ValueError("Unknown follow-up")


async def complete(path, number, *, it=None, live=None, bot=None, channel=None, original=False):
    from apps.discord_bot.play.rolls.roll_views import roll_view
    with get_conn(path) as tx:
        child = RollService(tx)._get(number)
        request, = tx.execute("SELECT request FROM tests WHERE test_id=?", (number,)).fetchone()
    first, dest = child.parent_roll_id, child.channel_id
    if it and (str(it.channel_id) != dest or str(it.user.id) != child.user_id):
        return
    if not it and child.private:
        return
    location = it or SimpleNamespace(channel=channel, channel_id=dest, client=bot)
    source = live.source if live else getattr(it, "message", None)

    def guard():
        """Synchronous check after every wait, just before publication or edit."""
        if child.private:
            return
        target = getattr(location, "channel", None)
        if str(getattr(target, "id", dest)) != dest or (not it and target is None):
            raise action_groups.Withheld
        with get_conn(path) as tx:
            current = RollService(tx)._get(number)
            link = linked_channel(tx, dest)
            if (not current or current.visibility != "public" or current.user_id != child.user_id
                    or current.channel_id != dest or current.investigator_id != child.investigator_id
                    or current.campaign_id != child.campaign_id or (link[0] if link else None) != child.campaign_id):
                raise action_groups.Withheld
            if live and standing.roll_campaign(child) is None:
                return  # ordinary immediate personal roll
            if (not audience.role(tx, child.campaign_id, child.user_id)
                    or standing.refusal(tx, child.campaign_id, child.investigator_id)
                    or not audience.sheet_access(tx, child.user_id, child.investigator_id)):
                raise action_groups.Withheld

    async def send(*args, **kwargs):
        kwargs.setdefault("allowed_mentions", discord.AllowedMentions.none())
        if not it:
            return await channel.send(*args, **kwargs)
        if child.private:
            kwargs["ephemeral"] = True
        sender = it.followup.send if it.response.is_done() else it.response.send_message
        return await sender(*args, **kwargs)

    async def post(key, data, saved):
        if key == "saved":
            if not it:
                return False
            rec = delivery.watch(it)
            before = rec.sent
            await replies.delivery_problem(it, number, path=path, stage="send")
            return rec.sent > before
        if child.private and "original" in saved["steps"]:
            raise action_groups.Withheld  # the original is no longer public
        if key != "copy":
            guard()
        name, lang, extra = saved["name"], saved["lang"], saved["extra"]
        part = 0

        async def publish(*args, **kwargs):
            nonlocal part
            if child.private:
                return await send(*args, **kwargs)
            text = args[0] if args else kwargs["content"]
            sent = await action_groups.publish(path, request, key, part, text,
                                                lambda **opts: send(*args, **kwargs, **opts),
                                                guard=guard, delayed=live is None, it=it, channel=channel, bot=bot)
            part += 1
            return sent

        if key == "copy":
            if not it:
                return False
            # A later choice has its own three-second window. The submission
            # that opened it can no longer edit its private copy after expiry.
            origin = live.origin if live else None
            if origin is not None and origin is not it and not it.response.is_done():
                await it.response.defer()
            expired = origin is not None and origin is not it and getattr(origin, "is_expired", lambda: False)()
            if (live and not getattr(live.parent, "private_origin", False) and source is not None
                    and getattr(origin, "message", None) is source
                    and (not expired or replies.on_private_screen(it))):
                target = it if expired else origin
                async with delivery.card_edit(target, path, dest) as edit:
                    embed, view = current_card(path, first, name, lang, extra)
                    await edit(content=None, embed=embed, view=view)
                    hold(view, target.message)
            else:
                # An expired token cannot edit an ephemeral message through the channel endpoint.
                embed, view = current_card(path, first, name, lang, extra)
                if await replies.private(it, "", view, embed=embed, track=True) is None:
                    raise OSError("Private copy unavailable")
            return
        if key == "original":
            if it and not it.response.is_done():
                await it.response.defer()
            with get_conn(path) as tx:
                stored = results.post_id(tx, first, dest)
                address = roll_address.public_address(dest, source)
                retry = False
                if original and address and not stored and not data:
                    retry = roll_number(source) == shown_ids.shown(tx, first)
                if retry or (live and source is not None and not getattr(getattr(source, "flags", None), "ephemeral", False)
                             and (address and (not stored or address[1] == stored)
                                  or not stored and not getattr(source, "id", None))):
                    target = source
                else:
                    target = roll_address.original(location, tx, first)
            if target is None and data and getattr(location, "channel", None):
                target = location.channel.get_partial_message(int(data))
            if target is None:
                raise LookupError("Original roll address unavailable")
            async with delivery.edit_lock(path, dest, getattr(target, "id", None)):
                guard()
                embed, view = current_card(path, first, name, lang, extra, original=True)
                await target.edit(content=None, embed=embed, view=view)
                if it:
                    delivery.shown(it)
                hold(view, target)
            return
        if key == "child":
            with get_conn(path) as tx:
                if results.post_id(tx, number, dest):
                    return
            embed = roll_embed(path, child, name, lang, extra)
            view = roll_view(path, child, name, lang)
            changes = getattr(live, "changes", None)
            if changes:
                reserved = changes.ids
                changes.attach(embed)
                if reserved and not changes.ids:
                    sheet_outbox.mark(path, reserved, "pending", reserved=True)
            fields = dict(content=data, embed=embed, **({"view": view} if view else {}))
            if live and not child.private:
                sent = await replies.addressed(it, publish, (), dict(fields, gm_subject=child), (), guard)
            else:
                sent = await publish(**fields)
            if it:
                await sent_roll(it, path, child, view, sent)
            else:
                hold(view, sent)
                roll_address.remember(path, dest, number, sent, context=dict(name=name))
            if changes:
                sheet_outbox.mark(path, changes.ids, "claimed", attack=f"roll:{number}", reserved=True)
            return
        text, view = notice(path, child, lang, key, data)
        if await replies.send_parts(publish, publish, text, view,
                                    ping_it=it if live and not child.private else None) is None:
            raise OSError("Missing follow-up")

    await action_groups.finish(path, request, number, post, it=it)


def pending(path, it=None, number=None):
    query = """SELECT t.test_id,t.channel FROM tests t JOIN receipts r USING(request)
               WHERE t.parent_test_id IS NOT NULL AND json_type(r.outcome,'$.delivery') IS NOT NULL"""
    args = []
    if it:
        query += " AND t.roller=? AND t.channel=?"
        args.extend((str(it.user.id), str(it.channel_id)))
    else:
        query += " AND t.visibility='public' AND json_type(r.outcome,'$.delivery.steps.saved') IS NULL"
    if number is not None:
        query += " AND ? IN (t.test_id,t.parent_test_id)"
        args.append(number)
    with get_conn(path) as tx:
        return tx.execute(query, args).fetchall()


async def resume(path, it, number, *, original=False):
    for child, _ in pending(path, it, number):
        await complete(path, child, it=it, original=original)


async def settled_hit(path, it, key):
    """Both live and retired damage buttons can finish an already paid Push."""
    from cocbot.campaigns import questions
    from engine.errors import InvalidState
    from engine.text.i18n import Msg
    with get_conn(path) as tx:
        q = questions.get(tx, key)
        if (not q or q["kind"] != "psychic.hit" or q["status"] != "answered"
                or not q["snapshot"]["data"].get("offer")
                or not questions.allowed(tx, q, it.user.id, it.channel_id)):
            return False
        roll = RollService(tx)._get(q["roll_id"])
        if not roll or not roll.pushed_by or roll.user_id != str(it.user.id):
            return False
    await resume(path, it, roll.id)
    await replies.reply_error(it, InvalidState(Msg("push_already", id=roll.related[roll.pushed_by])), path)
    return True


async def sweep(bot):
    for child, dest in pending(bot.db_path):
        await between_items()
        try:
            try:
                channel = bot.get_channel(int(dest)) or await bot.fetch_channel(int(dest))
            except (discord.HTTPException, OSError):
                channel = None  # close undeliverable public work under its receipt lock
            with in_channel(dest, getattr(channel, "parent_id", None)):
                await complete(bot.db_path, child, bot=bot, channel=channel)
        except Exception:
            log.exception("Delayed presentation of roll %s failed", child)
