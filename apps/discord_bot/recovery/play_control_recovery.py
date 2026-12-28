"""Recover shot-set Luck and Sanity controls."""
from __future__ import annotations

from apps.discord_bot.play.sanity.sanity_reduce_views import ReduceView, loss_message_id
from engine.table import shown_ids
from engine.discord import replies
from apps.discord_bot.recovery.talent_recovery import legacy_add, spent_controls
from cocbot.campaigns import sanity_loss as SL
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import localize, render
from cocbot.rulesets import PULP


async def recover_table_control(db, interaction, parts, lang, *, free_add=False):
    user, channel, msg = interaction.user.id, interaction.channel_id, interaction.message
    view = line = None
    with get_conn(db) as conn:
        if free_add:
            try:
                view, line = legacy_add(conn, db, interaction, lang)
            except CharacterError as exc:
                line = localize(exc.args[0], lang)
        elif parts[0] == "set.luck" and len(parts) == 2 and parts[1].isdecimal() and len(parts[1]) <= 18:
            from apps.discord_bot.play.combat.combat_luck_views import recover_set_luck
            view = recover_set_luck(conn, db, user, channel, lang, int(parts[1]), msg)
            if not view:
                line = render("shot_luck_closed", lang)
        elif (parts[0] == "san.resilient" and len(parts) == 4
              and all(p.isdecimal() and len(p) <= 18 for p in parts[1:3])):
            number, event = map(int, parts[1:3])
            view, line = recover_reduction(conn, db, user, channel, lang, number, event)
            if view:
                line = render("b16b_dead_form", lang) + "\n" + render("sanity_resilient_reopen", lang, id=shown_ids.shown(conn, number))
        else:
            return False
    if not view and not line:
        return False
    if (view and hasattr(view, "sanity_post_id") and msg
            and not getattr(getattr(msg, "flags", None), "ephemeral", False)):
        view.sanity_post = msg
    await replies.private(interaction, line or render("con1c_recovered", lang), view)
    return True


def recover_reduction(conn, db_path, user, channel, lang, roll_id, event=None):
    """The loss on the roll is the offer. Only confirming a price needs a question of its own."""
    rec = SL.stored(conn, roll_id)
    if not rec or rec.player_id != str(user) or (event is not None and event != rec.event_id):
        return None, None
    roll = SL._roll(conn, roll_id)
    if (not SL.is_sanity_roll(roll) or str(roll.channel_id) != str(channel)
            or concealed_campaign(conn, roll_id) is not None
            or CampaignService(conn).channel_rules(rec.campaign_id)[1].ruleset != PULP
            or not SL.offers_reduce(conn, rec)):
        return None, None
    try:
        SL.check_reduce(conn, user, roll_id)
    except CharacterError as exc:
        return None, localize(exc.args[0], lang) if event is not None else None
    if SL.reduction(conn, roll_id):
        return None, render("rs3_reduce_done_already", lang) if event is not None else None
    view = ReduceView(db_path, rec, lang)
    view.sanity_post_id = loss_message_id(conn, rec, channel)
    view.spent_controls = spent_controls
    return view, None
