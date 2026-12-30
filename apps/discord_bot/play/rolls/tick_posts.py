"""Reflect a manual improvement mark on the public messages that offered it."""
import logging

import discord

from engine.discord import controls, decision_posts, delivery, post_views, roll_address
from engine.errors import CharacterError
from engine.storage.channel_links import linked_channel
from engine.storage.connection import get_conn
from engine.table import results
from engine.text.i18n import localize, render
from cocbot import combat_luck
from cocbot.campaigns import standing
from cocbot.rolls import improvement
from cocbot.rolls.service import RollService
from apps.discord_bot.posts.questions import old_key

log = logging.getLogger(__name__)


def _address(tx, roll):
    if not roll or roll.private or roll.visibility != "public" or roll.replaced_by:
        return
    dest = roll.channel_id
    if campaign := standing.roll_campaign(roll):
        link = linked_channel(tx, dest, roll.thread_parent)
        if not link or link[0] != campaign or standing.refusal(tx, campaign, roll.investigator_id):
            return
    # The answer's post carries the comparison for both sides.
    mid = results.post_id(tx, roll.opposed_by or roll.id, dest)
    if not mid and (group := combat_luck.set_of(tx, roll.id)):
        from apps.discord_bot.play.combat.combat_views import damage_message_id
        mid = damage_message_id(tx, group[0].id, dest)
        if not mid:
            # A personal volley has no Apply question. Its Tick can still have a
            # message ID. Only a public channel fetch can confirm that address.
            row = tx.execute("SELECT message_id FROM questions WHERE kind='tick' AND roll_id=? "
                             "AND channel_id=? AND message_id IS NOT NULL ORDER BY question_id LIMIT 1",
                             (roll.id, dest)).fetchone()
            mid = row and row[0]
    if mid:
        return str(dest), str(mid)


def _changes(tx, roll, key, post):
    # Keep the original language, receipts, other side and any other skill intact.
    lines = {}
    for lang in ("en", "zh"):
        marked = localize(improvement.tick_message(tx, roll, key, "b3_ticked_line"), lang)
        for code in ("tick_earned_open", "tick_earned_late"):
            status = improvement.tick_message(tx, roll, key, code)
            lines[render("rolls_improvement", lang, status=status)] = marked

    def updated(text):
        return "\n".join(lines.get(line, line) for line in text.split("\n"))

    content = getattr(post, "content", None)
    if content and (now := updated(content)) != content:
        return dict(content=now)
    embeds = list(getattr(post, "embeds", ()))
    for i, embed in enumerate(embeds):
        if embed.description and (now := updated(embed.description)) != embed.description:
            embeds[i] = embed.copy()
            embeds[i].description = now
            return dict(embed=embeds[0]) if len(embeds) == 1 else dict(embeds=embeds)
    return {}


def _button(tx, view, roll):
    for item in getattr(view, "all_controls", view.children):
        code = controls.bare(getattr(item, "custom_id", None) or "")
        if code.startswith(f"jg:c:test:{roll.id}:") and ":tick:" in code:
            return item
        if (qid := old_key(code)) and tx.execute(
                "SELECT 1 FROM questions WHERE question_id=? AND kind='tick' AND roll_id=?",
                (qid, roll.id)).fetchone():
            return item


async def _edit(it, path, address, number, key):
    dest, mid = address
    async with delivery.edit_lock(path, dest, int(mid)):
        if str(it.channel_id) == dest:
            post = roll_address.public_message(it, dest, mid)
        else:
            post = it.client.get_partial_messageable(int(dest)).get_partial_message(int(mid))
        if hasattr(post, "fetch"):
            post = await post.fetch()
        if roll_address.public_address(dest, post) != address:
            return
        with get_conn(path) as tx:
            roll = RollService(tx).get(it.user.id, number, links=False)
            if (_address(tx, roll) != address or key not in improvement.current_keys(tx, roll)
                    or not improvement.is_ticked(tx, roll.investigator_id, key)):
                return
            changes = _changes(tx, roll, key, post)
            if not changes:
                return
            view = post_views.held(post.id)
            if not view or view.is_finished():
                view = decision_posts.serialized(post)
            button = _button(tx, view, roll) if view and not improvement.outstanding(tx, roll) else None
        changes["allowed_mentions"] = discord.AllowedMentions.none()
        if button and isinstance(view, post_views.JoinedView):
            with view.without(button):
                await post.edit(view=view if view.children else None, **changes)
        elif button:
            view.remove_item(button)
            try:
                await post.edit(view=view if view.children else None, **changes)
            except BaseException:
                view.add_item(button)
                raise
        else:
            await post.edit(**changes)


async def refresh_marked(it, path, inv, key):
    """After commit. A lost address or inaccessible post cannot undo the mark."""
    targets = {}
    try:
        with get_conn(path) as tx:
            for roll in improvement.skill_rolls(tx, inv, key):
                if not roll.private and key in improvement.current_keys(tx, roll):
                    if address := _address(tx, roll):
                        targets[address] = roll.id
    except Exception:
        # The mark is saved and its reply is out: a failed lookup must not add an error for the player.
        log.exception("Could not look up posts to refresh for investigator %s", getattr(inv, "id", inv))
        return
    for address, number in targets.items():
        try:
            await _edit(it, path, address, number, key)
        except (discord.HTTPException, OSError, LookupError, CharacterError):
            continue
        except Exception:
            log.exception("Could not refresh the improvement mark on roll %s", number)
