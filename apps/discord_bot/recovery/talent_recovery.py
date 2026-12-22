"""Reopen insane talent decisions from their original posts."""
from __future__ import annotations

import discord

from engine.discord import controls

from apps.discord_bot.play.sanity.insane_talent_draw import insane_talent_view, legacy_award, onset_roll, talent_receipt
from apps.discord_bot.play.sanity.sanity_day_views import SanityButtons, SanityView
from apps.discord_bot.play.sanity.table_targets import Target, require_insane_offer
from cocbot.campaigns import questions, sanity_int
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError
from engine.text.i18n import localize, render
from cocbot.pulp import data
from engine.storage.one_tx import one_tx
from cocbot.rolls.service import RollService


def legacy_add(conn, db_path, interaction, lang):
    """Import a result only from its own Add post and only for its named participant."""
    from apps.discord_bot.recovery.question_recovery import recover
    msg, channel, user = interaction.message, interaction.channel_id, interaction.user.id
    table = data.tables()["insane_talents"]
    head = (msg.content or "").partition("\n")[0]
    result = next(((entry, n) for entry in table.entries for n in range(entry.low, entry.high + 1)
                   if any(head == render("pp_table_head", loc, table=table.name, die=table.die, roll=n,
                                         entry=entry.name) for loc in ("en", "zh"))), None)
    if not result:
        return None, None
    entry, n = result
    with one_tx(conn) as tx:
        svc = CampaignService(tx)
        camp = svc.campaign_for_channel(channel)
        if not camp:
            return None, None
        row = tx.execute("SELECT investigator_id FROM campaign_investigators WHERE campaign_id=? AND user_id=? "
                         "AND status='active'", (camp.id, str(user))).fetchone()
        if not row:
            return None, None
        inv = svc._view(svc._participant(camp.id, row[0]))
        if not any(render("nt_about", loc, name=inv.name) in msg.content.splitlines() for loc in ("en", "zh")):
            return None, None
        prior = tx.execute("SELECT event_id FROM questions WHERE kind='mythos' AND channel_id=? "
                           "AND investigator_id=? AND campaign_id=? AND CAST(message_id AS INTEGER)<? "
                           "ORDER BY event_id DESC LIMIT 1", (str(channel), inv.id, camp.id, int(msg.id))).fetchone()
        if not prior:
            return None, None
        event = prior[0]
        require_insane_offer(tx, camp.id, inv.id, channel, event)
        receipt = talent_receipt(tx, event)
        if not receipt:
            if held := legacy_award(tx, event):
                return None, render("talent_already_held", lang, key=held)
            view = insane_talent_view(tx, db_path, lang, Target(inv, camp.id, event), entry, n,
                                      onset_roll(tx, event), channel, user, message=msg.id)
            if not view:
                return None, render("talent_already_held", lang, key=entry.name)
            view.sanity_post_id = msg.id
            return view, None
    if str(msg.id) != receipt["message_id"] or receipt["status"] != "open":
        return None, render("nb_used", lang)
    return recover(db_path, user, channel, lang, custom=f"question:{receipt['question_id']}:add")


async def spent_controls(message, button):
    """Disable just this button. The other original IDs still go through normal restart recovery."""
    if isinstance(message, discord.PartialMessage) and not hasattr(message, "components"):
        message = await message.fetch()
    if not getattr(message, "components", None):
        return {}
    view = discord.ui.View.from_message(message)
    # from_message produces a plain discord.py view. Only ever copy current wire IDs.
    if any(not item.custom_id.startswith(controls.active.stamp) for item in view.children if item.custom_id):
        return {}

    async def recover(it):
        from apps.discord_bot.recovery.dead_buttons import reply
        await reply(it.client, it)

    for item in view.children:
        if controls.bare(item.custom_id or "") == controls.bare(getattr(button, "original_custom_id", button.custom_id)):
            item.disabled = True
        else:
            item.callback = recover
    return dict(view=view)


def legacy_talent(conn, db_path, interaction, lang):
    message, channel = interaction.message, interaction.channel_id
    row = conn.execute("SELECT event_id FROM questions WHERE kind='mythos' AND channel_id=? AND message_id=?",
                       (str(channel), message.id)).fetchone()
    if not row:
        return None, None
    event = row[0]
    view, line = recover_talent(conn, db_path, interaction.user.id, channel, lang, event, onset_roll(conn, event))
    if view:
        if held := legacy_award(conn, event):
            return None, render("talent_already_held", lang, key=held)
        view.buttons.talent_button.original_custom_id = interaction.data["custom_id"]
    return view, line


def recover_talent(conn, db_path, user, channel, lang, event, roll):
    """The optional roll shares the insanity's audience and channel, independently of the Mythos answer."""
    row = conn.execute("SELECT question_id FROM questions WHERE kind IN ('mythos','san.talent') "
                       "AND event_id=? AND channel_id=?",
                       (event, str(channel))).fetchone()
    if not row:
        return None, None
    q = questions.get(conn, row[0])
    if not questions.allowed(conn, q, user, channel):
        return None, None
    if roll:
        source = RollService(conn)._get(roll)
        reading = sanity_int.int_reading(conn, source)
        if (not reading or not reading[1].insanity or reading[1].insanity.event_id != event
                or str(source.channel_id) != str(channel)):
            return None, None
    if talent_receipt(conn, event):
        return None, render("nb_used", lang)
    # A post made before draws were stored: the talent may already have been rolled and added.
    if held := legacy_award(conn, event):
        return None, render("talent_already_held", lang, key=held)
    cid, iid = q["campaign_id"], q["investigator_id"]
    try:
        require_insane_offer(conn, cid, iid, channel, event)
    except CharacterError as exc:
        return None, localize(exc.args[0], lang)
    view = SanityView(SanityButtons(db_path, lang, cid, iid, q["snapshot"]["data"]["name"],
                                    talent_event=event, talent_roll=roll))
    view.sanity_post_id = q["message_id"]
    view.spent_controls = spent_controls
    return view, None
