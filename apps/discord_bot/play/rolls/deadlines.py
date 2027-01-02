"""Resume absolute deadlines of public posts after a restart."""
import asyncio
import logging
import time

from engine.discord import announcer, controls, delivery, post_views
from engine.storage.connection import get_conn
from engine.table import results
from engine.text.i18n import label, render, utc_epoch
from cocbot.campaigns import questions, sanity_loss
from cocbot.rolls import improvement
from cocbot.rolls.history import loss_line
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
from cocbot.rolls.service import RollService
from cocbot.ui.roll_text import tick_status
from apps.discord_bot.play.rolls.keeper_pick_views import end_request

log = logging.getLogger(__name__)


def _recent(path):
    cutoff = time.time() - 24 * 3600
    with get_conn(path) as tx:
        # Keep all three clocks on the original instant, including fractional seconds.
        requests = tx.execute(
            "SELECT question_id, asked_at FROM questions WHERE kind='talent' AND status='open' "
            "AND utc_epoch(asked_at)>=?", (cutoff,)).fetchall()
        rolls = tx.execute(
            "SELECT r.roll_id, r.created_at FROM rolls r LEFT JOIN campaigns c ON c.campaign_id=r.campaign_id "
            "WHERE (c.status='active' OR r.campaign_id IS NULL) AND r.visibility='public' "
            "AND utc_epoch(r.created_at)>=? AND (r.opposed_of=r.roll_id OR "
            "(r.opposed_of IS NULL AND (r.subject_key='SAN' OR r.subject_kind='skill' "
            "OR EXISTS (SELECT 1 FROM roll_combined b WHERE b.roll_id IN (r.roll_id,r.parent_roll_id)))))",
            (cutoff,)).fetchall()
    for kind, rows in (("talent", requests), ("roll", rolls)):
        for key, stamp in rows:
            yield utc_epoch(stamp) + LUCK_WINDOW_SECONDS + 0.05, kind, key


def _lines(tx, roll, lang):
    if roll.opposed_of:
        return [] if roll.opposed_by else [render("opposed_window_closed", lang)]
    if closed := loss_line(tx, roll, lang):
        return [closed]
    return [tick_status(tx, roll, key, lang) for key in improvement.lapsed(tx, roll)]


def _retired(item, roll, lang):
    key = controls.bare(getattr(item, "custom_id", None) or "")
    if roll.opposed_of:
        return key.startswith(f"against:{roll.id}:")
    if sanity_loss.is_sanity_roll(roll):
        return getattr(item, "label", None) in {label(k, lang, 80) for k in
                                                ("rs3_btn_loss", "tr2_near_fail", "tr2_loss_receipt", "san_loss_check",
                                                 "san_loss_enter")}
    return key.startswith(f"jg:c:test:{roll.id}:") and ":tick:" in key


def remember(path, number, address):
    """Only a successful edit of this exact public post retires its deadline."""
    with get_conn(path) as tx:
        roll = RollService(tx)._get(number, links=False)
        if not roll or results.post_id(tx, number, roll.channel_id) != str(address):
            return
        context = results.post_context(tx, number, roll.channel_id)
    results.note_post(path, roll.opposed_of, number, roll.channel_id, str(address),
                      context=dict(context, expired_roll=number))


async def _roll(bot, number):
    path = bot.db_path
    with get_conn(path) as tx:
        roll = RollService(tx)._get(number)
        if not roll or roll.replaced_by or not _lines(tx, roll, "en"):
            return
        dest = roll.channel_id
        if results.post_context(tx, number, dest).get("expired_roll") == number:
            return
        address = results.post_id(tx, number, dest)
    if not address or post_views.held(int(address)):
        return
    channel = bot.get_channel(int(dest)) or await bot.fetch_channel(int(dest))
    async with delivery.edit_lock(path, dest, int(address)):
        with get_conn(path) as tx:
            if results.post_context(tx, number, dest).get("expired_roll") == number:
                return
        post = await channel.fetch_message(int(address))
        if not post.embeds or post_views.held(post.id):
            return
        embed = post.embeds[0].copy()
        footer = embed.footer.text or ""
        lang = next((lang for lang in ("both", "en", "zh")
                     if footer.endswith(render("b16p1_w_roll_no", lang).format(id=roll.shown))), None)
        if not lang:
            log.warning("Unrecognized roll footer on post %s", address)
            return
        with get_conn(path) as tx:
            roll = RollService(tx)._get(number)
            if (not roll or roll.replaced_by or results.post_id(tx, number, dest) != address
                    or not (lines := _lines(tx, roll, lang))):
                return
            earlier = [tick_status(tx, roll, k, lang, offered=True) for k in improvement.lapsed(tx, roll)]
        # Preserve the delivered receipt, names and unrelated decisions exactly.
        text = embed.description or ""
        for line in earlier:
            text = text.replace(line, "").strip()
        if roll.opposed_of:
            for key in ("po_started", "tr3_opp_luck", "tr1_luck_damage"):
                text = text.replace(render(key, lang), "").rstrip()
        for line in lines:
            if line not in text:
                text += "\n" + line
        view = announcer.View.from_message(post)
        removed = [item for item in view.children if _retired(item, roll, lang)]
        if not removed and text == embed.description:
            remember(path, number, address)
            return
        for item in removed:
            view.remove_item(item)
        view.stop()  # Keep old IDs on the normal restart router, without dummy callbacks.
        embed.description = text
        await post.edit(embed=embed, view=view if view.children else None)
        remember(path, number, address)


async def _talent(bot, key):
    with get_conn(bot.db_path) as tx:
        q = questions.get(tx, key)
    if not q or q["status"] != "open":
        return
    message = None
    if q["message_id"] and q["channel_id"]:
        channel = bot.get_partial_messageable(int(q["channel_id"]))
        message = channel.get_partial_message(int(q["message_id"]))
    await end_request(bot.db_path, key, message, q["snapshot"]["data"]["lang"])


async def _retire(bot, kind, key):
    try:
        await (_talent if kind == "talent" else _roll)(bot, key)
    except Exception:
        log.exception("Could not retire %s %s", kind, key)


async def sweep(bot):
    loop = asyncio.get_running_loop()
    for deadline, kind, key in sorted(_recent(bot.db_path), reverse=True):
        delay = deadline - time.time()
        if delay > 0:
            loop.call_later(delay, lambda k=kind, n=key: asyncio.create_task(_retire(bot, k, n)))
        else:
            await _retire(bot, kind, key)
            await asyncio.sleep(0)
