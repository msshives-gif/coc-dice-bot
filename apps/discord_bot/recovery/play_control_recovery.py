"""Recover shot-set Luck and Sanity controls, including posts with random IDs."""
from __future__ import annotations

import re

import discord

from engine.discord.controls import bare

from apps.discord_bot.play.sanity.sanity_reduce_views import ReduceView, loss_message_id
from engine.discord import replies
from apps.discord_bot.recovery.talent_recovery import legacy_add, legacy_talent, spent_controls
from cocbot.campaigns import sanity_loss as SL
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.campaigns.service import CampaignService
from cocbot.campaigns.sanity_loss import stored
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import label, localize, render
from cocbot.rulesets import PULP
from cocbot.ui.sanity_loss_text import loss_text


def _old_control(interaction, custom):
    """Only the component with this random id on the original post can identify a pre-upgrade control."""
    message = interaction.message
    if not message or getattr(getattr(message, "flags", None), "ephemeral", False):
        return None
    form = interaction.type is discord.InteractionType.modal_submit
    for row in getattr(message, "components", ()):
        for item in getattr(row, "children", ()):
            if not form and bare(getattr(item, "custom_id", None) or "") != custom:
                continue
            text = getattr(item, "label", None)
            for key, action in (("rs3_btn_reduce", "san.resilient" if form else "san.reduce"),
                                ("b15l_btn_set_luck", "set.luck"), ("b16s_btn_talent", "san.talent")):
                if form and action != "san.resilient":
                    continue
                if text and any(text == label(key, loc, 80) for loc in ("en", "zh", "both")):
                    return action
            if not form and text and str(getattr(item, "emoji", "")) == "✨":
                return "san.add"
    return None


async def recover_table_control(db, interaction, parts, lang):
    """Recognise set Luck and Resilient, including their old random ids and companion Sanity decisions."""
    old = len(parts) == 1
    action = _old_control(interaction, parts[0]) if old else parts[0]
    if not action:
        return False
    user, channel, msg = interaction.user.id, interaction.channel_id, interaction.message
    view = line = None
    with get_conn(db) as conn:
        if action == "san.add":
            try:
                view, line = legacy_add(conn, db, interaction, lang)
            except CharacterError as exc:
                line = localize(exc.args[0], lang)
        elif action == "san.talent":
            view, line = legacy_talent(conn, db, interaction, lang)
        elif action == "set.luck":
            from apps.discord_bot.play.combat.combat_luck_views import recover_set_luck
            if old:
                row = conn.execute("SELECT roll_id FROM questions WHERE message_id=? AND channel_id=? "
                                   "AND kind IN ('damage.post','tick') LIMIT 1", (msg.id, str(channel))).fetchone()
                if row:
                    number = row[0]
                else:
                    # A set of misses may have neither Apply nor a Tick. The shot lines still name the rolls.
                    match = re.search(r"(?m)^• [^\n#]*#([0-9]{1,18})\b", msg.content or "")
                    if not match:
                        return False
                    number = int(match[1])
            elif len(parts) == 2 and parts[1].isdecimal() and len(parts[1]) <= 18:
                number = int(parts[1])
            else:
                return False
            view = recover_set_luck(conn, db, user, channel, lang, number, msg)
            if not view:
                line = render("shot_luck_closed", lang)
        else:
            if old:
                # Match the translated roll marker, not another number in the hero or campaign name.
                markers = [render("rs3_head", loc, name="", campaign="", roll="{}", result="").split("· ")[-1]
                           .partition("{}")[0] for loc in ("en", "zh")]
                match = re.search("(?:" + "|".join(map(re.escape, markers)) + r")([0-9]{1,18})\b", msg.content or "")
                if not match:
                    return False
                number = int(match[1])
                row = conn.execute("SELECT event_id FROM questions WHERE message_id=? AND channel_id=? "
                                   "AND kind IN ('int','san.bout','belief.first')", (msg.id, str(channel))).fetchone()
                if row:
                    event = row[0]
                else:
                    loss = stored(conn, number)
                    if not loss or not any(loss_text(loss, loc).splitlines()[0] in msg.content
                                           for loc in ("en", "zh")):
                        return False
                    event = loss.event_id
            elif len(parts) == 4 and all(p.isdecimal() and len(p) <= 18 for p in parts[1:3]):
                number, event = map(int, parts[1:3])
            else:
                return False
            view, line = recover_reduction(conn, db, user, channel, lang, number, event)
            if view and action == "san.resilient":
                line = render("b16b_dead_form", lang) + "\n" + render("sanity_resilient_reopen", lang, id=number)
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
