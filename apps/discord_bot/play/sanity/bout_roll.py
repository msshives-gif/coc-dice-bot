"""Offer the Keeper a bout roll after a failed insane talent and post its consequences."""
from __future__ import annotations

import discord

from engine.discord.post_views import join_views
from engine.rolling import dice as _dice
from apps.discord_bot.play.sanity.table_targets import Target, channel_linked, no_pulp_talents
from apps.discord_bot.play.sanity.table_views import post_draw, table_view
from engine.discord import sheet_receipts, replies

from cocbot import event_kinds as ek
from cocbot.campaigns import sanity_day as SD
from cocbot.campaigns.quick_adjust import quick_adjust
from cocbot.campaigns.sanity_day import assess
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns.standing import pulp_changed, require_pulp, require_roll
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, render
from cocbot.pulp import data
from cocbot.pulp import rules as R
from cocbot.pulp import table_effects as TE
from cocbot.pulp.condition_text import condition_name
from cocbot.rolls.service import RollService
from cocbot.ui.table_text import table_text
from cocbot.ui.quick_adjust_text import result_text
from engine.table import audience

# --- Roll the bout ------------------------------------------------------------------------------------------------

BOUT_TABLES = ("bout_real_time", "bout_summary")


def offer_bout(conn, roll) -> bool:
    return TE.bout_due(conn, roll) is not None and not TE.bout_done(conn, roll.id)


async def press_bout(parent, interaction: discord.Interaction, lang: str, table_key: str) -> None:
    """A Keeper of the roll's campaign rolls the bout on `table_key` about the roll's investigator and applies the
    talent's fixed Sanity loss through the campaign's writer, with a history line keyed to the roll; once per roll."""
    from apps.discord_bot.play.rolls.roll_actions import redraw_roll
    from apps.discord_bot.play.luck.pulp_views import rng
    with get_conn(parent.db_path) as conn:
        roll = RollService(conn)._get(parent.roll_id)
        due = TE.bout_due(conn, roll) if roll is not None else None
        changed = roll and pulp_changed(conn, roll.campaign_id)
        keeper = roll is not None and audience.is_gm(conn, roll.campaign_id, interaction.user.id)
        done = roll is not None and TE.bout_done(conn, roll.id)
    if not keeper:
        await replies.refuse(interaction, "gm_only", parent.db_path)
        return
    if not channel_linked(parent.db_path, roll.campaign_id, roll.channel_id):
        await replies.private(interaction, f"⚠️ {render('rs3_unlinked', lang)}")
        return
    if changed:
        await replies.private(interaction, render("fx17c_bout_rules", lang))
        return
    if due is None or done:
        await replies.refuse(interaction, "used", parent.db_path)
        return
    talent_key, part = due
    tr = R.roll_table(table_key, rng())
    rolled = TE.roll_extras(tr, rng())
    cid, iid = roll.campaign_id, roll.investigator_id
    table_name = data.tables()[table_key].name

    def resolve(svc: CampaignService):
        require_pulp(svc.conn, cid, "fx17c_bout_rules")
        current = RollService(svc.conn)._get(roll.id)
        require_roll(svc.conn, current)
        if current is None or not offer_bout(svc.conn, current):
            raise InvalidState(Msg("nt_bout_done"))
        return svc.require_keeper(interaction.user.id, cid), svc.entry(interaction.user.id, cid, iid).investigator

    temporary: list = []
    recall_hours = _dice.roll_dice(1, 10)[0]       # rolled now, used only for a hero not insane

    def after(svc: CampaignService, camp, inv, changes) -> None:
        # a hero who was not insane becomes temporarily insane (Pulp Cthulhu p. 77), set here once
        insane = svc.conn.execute("SELECT 1 FROM campaign_conditions WHERE campaign_id=? AND investigator_id=? AND "
                                  "bot_key IN ('indefinite', 'temporary', 'permanent') AND removed_at IS NULL",
                                  (cid, iid)).fetchone() is not None
        bout_event = svc.log_event(cid, interaction.user.id, ek.PULP_BOUT, iid, "bout", None, f"{table_name}: {tr.entry.name}",
                              ref_id=TE.bout_key(svc.conn, roll.id))
        if not insane:
            loss_event = SD.latest_san_event(svc.conn, cid, iid) if changes else None
            hours = recall_hours
            lang_l = "zh" if lang == "zh" else "en"
            ins = SD._set(svc, interaction.user.id, cid, iid, SD.TEMPORARY, render("s2_cond_temporary", lang_l, hours=hours),
                          int(loss_event) if loss_event else int(bout_event), False)
            temporary.append((hours, ins))

    name = R.insane_talents()[talent_key].name if talent_key in R.insane_talents() else talent_key
    raw = {"san": f"-{int(part.fail_san)}"} if part.fail_san else {}
    from apps.discord_bot.play.sanity.pulp_amnesia import post as amnesia_post
    try:
        with parent.bout_decision.answering(interaction, table_key) as conn:
            sheet_receipts.guard_link(conn, interaction.channel_id)
            res = quick_adjust(conn, interaction.user.id, resolve, raw, name, after=after,
                               rolled=True)        # the talent's own loss: Mythos Hardened halves it
            # Recall's own point can also cross the daily threshold. That later mark did not cause this bout.
            target = Target(res.investigator, cid, temporary[0][1].event_id if temporary else None,
                            repeat_loss=None if temporary else res.san_event)
            assessed = assess(conn, interaction.user.id, cid, iid, res.san_event, lang, part_of_bout=True)
            am_lines, am_view = amnesia_post(parent.db_path, interaction.user.id, target, table_key, tr.entry,
                                             rolled, lang, tx=conn)
    except CharacterError as e:
        await replies.reply_error(interaction, e, parent.db_path)
        return
    lines = [table_text(tr, lang, campaign=True, rolled=rolled, about=target.name,
                        standard=no_pulp_talents(parent.db_path, target))]
    if temporary:
        hours, ins = temporary[0]
        lines.append(render("sw_s_recall_temporary", lang, name=target.name, hours=hours,
                            label=condition_name(None, ins.key, ins.label, lang)))
    view = table_view(parent.db_path, lang, target, tr.entry, rolled)
    if res.changes:       # the fixed loss's day total, insanity and Roll INT (sanity_day_views)
        from apps.discord_bot.play.sanity.sanity_day_views import follow, with_lines
        # Insane recall's point is part of the bout just rolled (Pulp Cthulhu p. 77): no second bout
        extra, view, news = follow(parent.db_path, interaction.user.id, cid, iid, res.san_event, lang, host=view,
                                   part_of_bout=True, assessed=assessed)
        lines.append(with_lines(result_text(res, lang, insanity_line=news is None), extra, res.reason))
    elif res.halved:      # Mythos Hardened halved the point to nothing: said
        lines.append(result_text(res, lang))
    original = "\n".join(lines)
    lines[1:1] = am_lines
    if am_view is not None:
        view = join_views(view, am_view)
    check = await post_draw(interaction, parent.db_path, lang, target, "\n".join(lines), view, original=original)
    await redraw_roll(parent, getattr(interaction, "message", None), interaction, check=check)
