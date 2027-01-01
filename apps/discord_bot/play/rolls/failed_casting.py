"""Let the Keeper roll on the failed casting table from the original check."""
from __future__ import annotations

import discord

from engine.discord import announcer, decisions, decision_types, sheet_receipts, replies
from apps.discord_bot.posts.questions import Decision
from apps.discord_bot.play.sanity.table_targets import Target
from apps.discord_bot.play.sanity.table_views import post_draw, table_view

from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from cocbot.campaigns import questions
from engine.text.i18n import Msg, label, render
from cocbot.pulp import rules as R
from cocbot.pulp import table_effects as TE
from cocbot.rolls.service import RollService
from cocbot.ui.table_text import table_text
from cocbot.ui.roll_text import casting_failure


def restore_casting(conn, path, question, lang):
    """A Keeper's own /rolls copy, never a new draw or a new delivery address."""
    roll = RollService(conn)._get(question["roll_id"])
    here = CampaignService(conn).campaign_for_channel(question["channel_id"])
    if not roll or not here or here.id != question["campaign_id"] or roll.campaign_id != here.id:
        return None
    view = announcer.View(timeout=900)
    view.add_item(casting_button(path, roll, lang, prior=question))
    return view


def saved_draw(conn, path, key, it, lang):
    q = questions.get(conn, key)
    if not q or q["status"] != "answered":
        return None
    if not questions.allowed(conn, q, it.user.id, it.channel_id):
        raise InvalidState(Msg("nt_keeper_only"))
    here = CampaignService(conn).campaign_for_channel(it.channel_id)
    if not here or here.id != q["campaign_id"] or str(it.channel_id) != q["channel_id"]:
        raise InvalidState(Msg("phase_changed"))
    rows = conn.execute("SELECT question_id FROM questions WHERE kind IN ('table','table.mark') AND roll_id=? "
                        "AND campaign_id=? AND investigator_id=? AND channel_id=? AND status='open'",
                        (q["roll_id"], here.id, q["investigator_id"], q["channel_id"]))
    asks = [decision_types.read_in(conn, row[0]) for row in rows]
    view = decisions.View(path, asks, lang, grouped=True) if asks else None
    return render("pp_replayed", lang) + "\n" + q["answer"], view


def casting_button(db_path, roll, lang, *, prior=None):
    """An optional Keeper table roll. Applying an effect stays a separate, targeted action."""
    button = discord.ui.Button(label=label("fx18z_cast_btn", lang, 80))
    # A redraw of the roll must not create another draw, even on another post.
    decision = Decision(button)
    if prior:
        decision.ask(db_path, "roll.casting", "keeper", existing=prior)
    else:
        with get_conn(db_path) as db, one_tx(db) as tx:
            row = tx.execute("SELECT question_id FROM questions WHERE kind='roll.casting' AND roll_id=?",
                             (roll.id,)).fetchone()
            prior = questions.get(tx, row[0]) if row else None
            decision.ask(db_path, "roll.casting", "keeper", tx=tx, existing=prior,
                         roll=roll.id, campaign=roll.campaign_id, investigator=roll.investigator_id)

    async def press(interaction):
        from apps.discord_bot.play.luck.pulp_views import rng
        try:
            with get_conn(db_path) as db:
                saved = saved_draw(db, db_path, decision.question_id, interaction, lang)
            if saved:
                return await replies.private(interaction, *saved, allowed_mentions=discord.AllowedMentions.none())
            with decision.answering(interaction, "draw") as conn:
                sheet_receipts.guard_link(conn, interaction.channel_id)
                svc = CampaignService(conn)
                now = RollService(conn)._get(roll.id)
                here = svc.campaign_for_channel(interaction.channel_id)
                if (not now or not casting_failure(now) or now.replaced_by or not here
                        or here.id != roll.campaign_id or svc.channel_rules(here.id)[1].ruleset != "pulp"
                        or now.investigator_id != roll.investigator_id or now.campaign_id != here.id):
                    raise InvalidState(Msg("fx17c_talent_rules"))
                target = Target(svc.entry(interaction.user.id, here.id, now.investigator_id).investigator, here.id)
                result = R.roll_table("failed_casting", rng())
                extras = TE.roll_extras(result, rng())
                text = table_text(result, lang, campaign=True, rolled=extras, about=target.name)
                conn.receipt = text
                view = table_view(db_path, lang, target, result.entry, extras, casting_roll=now.id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, db_path)
            return
        await post_draw(interaction, db_path, lang, target, text, view)

    button.callback = press
    return button
