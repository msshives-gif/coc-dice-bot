"""`/keeper sheet` and `/keeper check`.

The sheet is the participant's whole sheet as their own sheet view draws it (the campaign's values), shown only to the
Keeper. The concealed check is cocbot.campaigns.concealed: its result is shown only to the Keeper, with no Luck, Push
or talent buttons, and a "Post it" button that posts it once in the campaign's channel.
"""
from __future__ import annotations

import asyncio
import logging
from weakref import WeakValueDictionary
from typing import Optional
from types import SimpleNamespace

from cocbot.mechanics.check_dice import MAX_BONUS_PENALTY_DICE
from engine.discord.channels import THREADS, resolve_destination
from engine.discord.post_views import hold
from engine.discord import announcer, delivery, notifications, replies, sheet_open
import discord

from apps.discord_bot.posts.panels import PANEL_TIMEOUT
from cocbot.rolls.outcome import outcome
from cocbot.campaigns.concealed import concealed_check, post_concealed, concealed_campaign
from cocbot.campaigns.membership import roll_access
from cocbot.campaigns.service import CampaignService
from cocbot.characters.check_target import CheckTargetError
from engine.errors import CharacterError
from engine.storage.channel_links import thread_parent
from engine.storage.connection import busy, get_conn
from engine.text.i18n import label, localize, render
from engine.table.console_text import mention
from engine.storage.requests import destinations
from engine.storage.one_tx import one_tx
from engine.table import audience, pings, results
from apps.discord_bot.campaigns.campaign_context import campaign_command_context, resolve_keeper_target
from cocbot.pulp.states import DYING, STABILISED, held
from cocbot.ui.roll_text import improvement_line
from cocbot.skill_names import specialization_title
from cocbot.rolls.service import RollService
from cocbot.rolls.luck_pow import available
from cocbot.rolls.rules import LUCK_WINDOW_SECONDS

log = logging.getLogger(__name__)


async def sheet_command(db_path: str, interaction: discord.Interaction, investigator: str,
                        campaign: Optional[str]) -> None:
    ctx = campaign_command_context(db_path, interaction)
    try:
        with get_conn(db_path) as conn:
            camp, iid = resolve_keeper_target(conn, interaction, investigator, campaign)
            CampaignService(conn).entry(interaction.user.id, camp.id, iid)   # a Keeper's; an active participant
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await sheet_open.open_page(interaction, iid, campaign=camp.id)     # read-only, for the campaign checked


def concealed_notes(db_path: str, roll, lang: str) -> list:
    """What a concealed check is not. A CON check for a participant marked Dying (or Stabilised, 7e) is
    not their dying (or hourly) roll: the open roll is, made with that state's button by the player or a Keeper for
    them. A success earns no improvement tick here: none is offered on a roll the player did not make."""
    out = []
    name = roll.investigator_name or "?"
    if (roll.subject_kind == "characteristic" and str(roll.subject_key or "").upper() == "CON"
            and roll.campaign_id is not None and roll.investigator_id is not None):
        with get_conn(db_path) as conn:
            h = held(conn, roll.campaign_id, roll.investigator_id)
        if DYING in h:
            out.append(render("sw_w_concealed_not_dying", lang, name=name))
        elif STABILISED in h:
            out.append(render("sw_w_concealed_not_hourly", lang, name=name))
    if roll.subject_kind == "skill" and outcome(roll).passed:
        if roll.bonus_penalty > 0 or roll.luck_spent:
            out.append(improvement_line(roll, lang))
        else:
            out.append(render("sw_w_concealed_no_tick", lang, name=name, what=roll.subject_label))
    return out


def _embed(db_path: str, roll, keeper_name: str, lang: str, code: str, keeper: object,
           asked: str = "regular") -> discord.Embed:
    from apps.discord_bot.play.rolls.check_post import difficulty_dropped_line, roll_embed
    line = render(code, lang, name=roll.investigator_name or "?", keeper=mention(keeper))
    dropped = difficulty_dropped_line(SimpleNamespace(difficulty=asked or "regular"), roll, lang)
    return roll_embed(db_path, roll, keeper_name, lang,
                      extra_lines=[line] + dropped + concealed_notes(db_path, roll, lang), buttons=False,
                      show_conditions=code in ("ks_concealed_line", "ks_concealed_shared"))


def _posted_card(message, roll, lang: str) -> dict:
    """The Keeper's private card once its result is public: as it stands, without the line saying only they see it.
    Empty when the message has no such line (a button recovered after a restart or from /rolls)."""
    for code in ("ks_concealed_line", "ks_concealed_shared"):
        line = "\n" + render(code, lang, name=roll.investigator_name or "?")
        for embed in getattr(message, "embeds", None) or ():
            if line in (embed.description or ""):
                card = embed.copy()
                card.description = embed.description.replace(line, "", 1)
                return {"embed": card}
    return {}


async def check_command(db_path: str, interaction: discord.Interaction, investigator: str, subject: str,
                        difficulty: str, bonus: int, penalty: int, campaign: Optional[str], *, party_prompt=None,
                        party_player=None) -> None:
    ctx = campaign_command_context(db_path, interaction)
    if max(abs(bonus or 0), abs(penalty or 0)) > MAX_BONUS_PENALTY_DICE:
        await replies.private(interaction, render("fx18w_dice", ctx.lang))
        return
    try:
        with get_conn(db_path) as conn:
            camp, iid = resolve_keeper_target(conn, interaction, investigator, campaign)
            from apps.discord_bot.play.rolls.check_subjects import subject_value
            inv = CampaignService(conn).entry(interaction.user.id, camp.id, iid).investigator
            subject = subject_value(conn, ctx.lang, subject, inv, inv.ruleset, numeric=True)
            roll = concealed_check(conn, interaction.user.id, camp.id, iid, subject,
                                   dice_requested=bool(bonus or penalty),
                                   bonus_penalty=int(bonus or 0) - int(penalty or 0), difficulty=difficulty,
                                   guild_id=interaction.guild_id, channel_id=getattr(interaction, "channel_id", None),
                                   title=lambda plan: specialization_title(conn, plan, ctx.lang),
                                   party_prompt=party_prompt, party_player=party_player)
    except CheckTargetError as e:
        await replies.private(interaction, f"❌ {localize(e.args[0] if e.args else e, ctx.lang)}")
        return
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return

    async def publish():
        name = interaction.user.display_name
        code = "ks_concealed_line" if camp.created_by == str(interaction.user.id) else "ks_concealed_shared"
        embed = _embed(db_path, roll, name, ctx.lang, code, interaction.user.id, difficulty)
        view = PostConcealedView(db_path, roll.id, camp.id, name, ctx.lang)
        await interaction.response.send_message(embed=embed, view=view, ephemeral=True)

    await replies.committed(interaction, publish(), number=roll.id, path=db_path, stage="private")


def recover_post(conn, db_path, user, channel, roll_id, name, lang):
    """Only the roller can recover their private post, in the channel that received it."""
    cid = concealed_campaign(conn, roll_id)
    if cid is None:
        return None
    roll = RollService(conn)._get(roll_id)
    if (not roll or str(roll.user_id) != str(user) or str(roll.channel_id) != str(channel)
            or roll_access(conn, cid, roll_id, roll.user_id, user) != "private"):
        return None
    try:
        CampaignService(conn).require_keeper(user, cid)
    except CharacterError:
        return None
    return PostConcealedView(db_path, roll_id, cid, name, lang, publication_only=True)


# The bot runs in one process. Serialize copies across the Discord send and its receipt.
_posting = WeakValueDictionary()


class PostConcealedView(announcer.View):
    """The Keeper's private result: "Post it" posts it in the campaign's channel, once (post_concealed decides)."""

    def __init__(self, db_path: str, roll_id: int, campaign_id: int, keeper_name: str, lang: str,
                 *, publication_only=False):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.roll_id, self.campaign_id = db_path, roll_id, campaign_id
        self.publication_only = publication_only
        self.keeper_name, self.lang = keeper_name, lang
        self.post_button = discord.ui.Button(label=label("ks_btn_post", lang, 80), style=discord.ButtonStyle.primary,
                                             emoji="📢", custom_id=f"concealed:{roll_id}")
        self.post_button.callback = self._post  # type: ignore[assignment]
        self.add_item(self.post_button)
        if publication_only:
            return  # /rolls recovers the stored decisions separately.
        from apps.discord_bot.play.combat.talent_run_controls import controls
        from apps.discord_bot.play.rolls.improvement_views import pow_button
        with get_conn(db_path) as conn:
            roll = RollService(conn)._get(roll_id)
            if available(conn, roll):
                self.add_item(pow_button(db_path, roll_id, lang, True))
            draw = controls(conn, roll, db_path, lang)
            if draw:
                draw(self)

    async def _post(self, interaction: discord.Interaction) -> None:
        lock = _posting.setdefault((self.db_path, self.roll_id), asyncio.Lock())
        if lock.locked() and not interaction.response.is_done():
            await interaction.response.defer()
        async with lock:
            await self._publish(interaction)

    async def _publish(self, interaction: discord.Interaction) -> None:
        """Keep a private attempt across an ambiguous send. Only confirmed publication grants access."""
        from engine.discord.roll_address import public_address
        ctx = campaign_command_context(self.db_path, interaction)
        here = getattr(interaction, "channel_id", None)
        try:
            with get_conn(self.db_path) as conn:
                roll = post_concealed(conn, interaction.user.id, self.roll_id, record=False)
                targets = dict(destinations(conn, self.campaign_id, here))
                row = conn.execute("SELECT owner_user_id FROM investigators WHERE investigator_id=? "
                                   "AND status<>'archived'", (roll.investigator_id,)).fetchone()
                notify = pings.recipients(interaction.user.id, waiting=row or (),
                                          visible=not results.publication_pending(conn, roll.id))
            # Someone else's concealed roll reads as not found (it may not be seen).
            if self.publication_only and not audience.may(
                    self.db_path, audience.ACTOR, audience.About(channel=roll.channel_id, actor=roll.user_id),
                    interaction.user.id, channel=getattr(interaction, "channel_id", None)):
                await replies.private(interaction, render("roll_not_found", ctx.lang))
                return
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        if not interaction.response.is_done():
            await interaction.response.defer()
        embed = _embed(self.db_path, roll, self.keeper_name, self.lang, "ks_posted_line", interaction.user.id)
        notifications.pending(interaction, notify)
        try:
            dest, channel = await resolve_destination(interaction, targets)
        except Exception as exc:
            if busy(exc):
                raise
            log.info("campaign %s: no destination for concealed check", self.campaign_id, exc_info=True)
            await replies.private(interaction, notifications.failure(interaction, ctx.lang, render("ks_not_posted", ctx.lang)))
            return
        from apps.discord_bot.play.combat.talent_run_controls import controls
        with get_conn(self.db_path) as conn:
            draw = controls(conn, roll, self.db_path, ctx.lang)
            pow_check = available(conn, roll)
        buttons = {}
        if draw or pow_check:
            buttons["view"] = announcer.View(timeout=LUCK_WINDOW_SECONDS)
            buttons["view"].display_name = self.keeper_name
        if draw:
            draw(buttons["view"])
        if pow_check:
            from apps.discord_bot.play.rolls.improvement_views import pow_button
            buttons["view"].add_item(pow_button(self.db_path, roll.id, ctx.lang, False))
        guard = notifications.link_guard(interaction, channel, path=self.db_path,
                                         target=dest, expected=targets[str(dest)])

        def check():
            with get_conn(self.db_path) as conn:
                post_concealed(conn, interaction.user.id, self.roll_id, record=False)
            guard()

        async def send(text, **kwargs):
            if text:
                kwargs["content"] = text
            if notifications.addressed(kwargs):
                with get_conn(self.db_path) as db, one_tx(db) as tx:
                    results.begin_publication(tx, roll.id, dest)
            try:
                if channel is None:
                    sent = await interaction.followup.send(wait=True, **kwargs)
                    if getattr(getattr(sent, "flags", None), "ephemeral", None) is not False:
                        raise RuntimeError("Unconfirmed public followup")
                else:
                    sent = await channel.send(**kwargs)
                    if getattr(getattr(sent, "flags", None), "ephemeral", None) is True:
                        raise RuntimeError("Private result from a channel send")
                    delivery.shown(interaction)
                return sent
            except discord.HTTPException as error:
                if error.status in (403, 404) and notifications.addressed(kwargs):
                    with get_conn(self.db_path) as db, one_tx(db) as tx:
                        results.end_publication(tx, roll.id)
                raise

        try:
            sent = await replies.send_parts(send, send, None, buttons.get("view"), embed=embed, track=False,
                                            check=check, notify=notify, ping_it=interaction, ping_channel=channel)
        except Exception:                               # noqa: BLE001 - logged; the Keeper is told, and can retry
            log.info("campaign %s: concealed check not posted", self.campaign_id, exc_info=True)
            try:
                await replies.private(interaction, notifications.failure(interaction, ctx.lang, render("ks_not_posted", ctx.lang)))
            except Exception:                           # noqa: BLE001
                log.warning("campaign %s: could not tell the Keeper either", self.campaign_id)
            return
        address = public_address(dest, sent)
        parent = thread_parent(dest)
        target = channel if channel is not None else getattr(interaction, "channel", None)
        if getattr(target, "type", None) in THREADS:
            parent = getattr(target, "parent_id", None) or parent
        try:
            with get_conn(self.db_path) as conn:
                post_concealed(conn, interaction.user.id, self.roll_id, address=address, parent=parent)
        except CharacterError:                          # a press racing this one recorded it first
            log.info("campaign %s: concealed check %s already recorded as posted", self.campaign_id, self.roll_id)
        hold(buttons.get("view"), sent)
        self.stop()
        try:
            async with replies.host_lock(interaction):
                message = getattr(interaction, "message", None)
                if self.publication_only and getattr(message, "embeds", None):
                    from cocbot.rolls import history
                    from engine.discord.rolls import history_embed
                    page = history.detail(self.db_path, interaction.user.id, roll.id, self.lang)
                    card = {"embed": history_embed(page, self.lang)}
                else:
                    card = _posted_card(message, roll, self.lang)
                await interaction.edit_original_response(content=render("ks_posted_done", ctx.lang), view=None, **card)
                hold(None, message)
        except (discord.HTTPException, OSError):                   # posted: say that, not a failure; the card stays as it was
            log.warning("campaign %s: could not update the Keeper's concealed check", self.campaign_id)
            await replies.private(interaction, render("ks_posted_done", ctx.lang))

__all__ = ["PostConcealedView", "check_command", "sheet_command", "recover_post"]
