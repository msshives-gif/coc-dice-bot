"""Old contest controls and private menus. An unbound menu never authorizes a choice."""
import re

import discord

from apps.discord_bot.play.rolls.contest import Response, recover_control
from engine.table import shown_ids
from engine.discord import announcer, controls, roll_address
from apps.discord_bot.posts.questions import Receipt
from cocbot.campaigns.standing import may_roll_damage, opposed_number
from cocbot.rolls.opposed import can_answer, invitation_refusal, open_numbers
from cocbot.rolls.service import RollService
from engine.storage.connection import get_conn
from engine.text.i18n import label, localize, render
from engine.table import audience
from engine.text import limits, refusals

FAMILY = ("against", "opposed_luck", "opposed_damage", "fight_back")


def unbound_menu(pressed):
    return any(getattr(pressed, "placeholder", None) == label(code, loc, limits.PLACEHOLDER)
               for loc in ("en", "zh", "both") for code in ("b15w_pick_ph", "b15w_list_ph"))


def search_retry(prefix):
    return prefix in ("weapon_search", "fight_back")


def open_contests(conn, channel, user, lang):
    """A private weapon menu without a contest number can only suggest rolls to reopen."""
    numbers = list(open_numbers(conn, channel, user))
    shown = shown_ids.shown_many(conn, numbers)
    choices = [render("wl_roll", lang, n=shown[n]) for n in numbers]
    if choices:
        return Receipt(render("opposed_old_weapon", lang, rolls=", ".join(choices)))


def restore(db_path, interaction, custom, lang):
    closed = render("opposed_closed", lang)
    if len(custom) != 3 or not custom[1].isdecimal() or len(custom[1]) > 18:
        return None, closed
    action, number, _ = custom
    user, channel = interaction.user.id, interaction.channel_id
    with get_conn(db_path) as conn:
        svc = RollService(conn)
        roll = svc._get(int(number))
        if not roll or not roll.opposed_of or roll.visibility != "public" or roll.channel_id != str(channel):
            return None, closed
        if action in ("against", "fight_back") and (why := invitation_refusal(conn, roll, user)):
            return None, localize(why, lang)
        if action in ("against", "fight_back") and roll.opposed_by:
            other = svc._get(roll.opposed_by)
            if other and other.visibility == "public" and other.channel_id == roll.channel_id:
                return None, Receipt(render("jr_lookup_failed", lang, option="roll", id=other.shown))
            return None, closed
        if action in ("against", "fight_back") and roll.user_id == str(user) and not roll.opposed_by:
            return None, refusals.text(audience.STARTER, lang, audience.OTHERS)
        if action == "opposed_luck" and roll.user_id != str(user):
            return None, refusals.text(audience.NOT_YOURS, lang, audience.ACTOR, name=roll.investigator_name,
                                       private=getattr(getattr(interaction.message, "flags", None), "ephemeral", False))
        if action == "opposed_damage":
            if not may_roll_damage(conn, roll, user):
                if opposed_number(roll) and roll.campaign_id is not None:
                    return None, render("fx18x_npc_keeper", lang)
                return None, render("cb_not_roller", lang)
            from apps.discord_bot.play.combat.damage_views import damage_receipt
            if receipt := damage_receipt(conn, db_path, roll, lang):
                return None, Receipt(receipt)
        if action == "fight_back":
            return None, Receipt(render("opposed_weapon_resume", lang, id=roll.shown)) if can_answer(svc, roll, user) else closed
        view = recover_control(conn, db_path, roll, user, channel, lang,
                               action=action, message=interaction.message, bot=getattr(interaction, "client", None))
        if not view and action == "opposed_luck" and svc.luck_status(user, roll.id).reason == "luck_not_latest":
            return None, render("luck_not_latest", lang)
        if view and action == "opposed_damage":
            from apps.discord_bot.recovery.roll_controls import continuation
            return view, continuation(interaction, roll, lang)
        # A replacement may have gone out before anyone pressed the stale invitation.
        if (roll.luck_spent and not roll.opposed_by and roll.opposed_of == roll.id
                and (view or action == "opposed_luck" and roll.user_id == str(user))):
            return view, Receipt(render("opposed_current_roll", lang, id=roll.shown, natural=f"{roll.natural:02d}",
                                        effective=f"{roll.effective:02d}"))
        return view, None if view else closed


async def resume(it, raw, view, lang):
    """Current addresses can continue immediately. A random suffix only reopens the choice."""
    if it.type is discord.InteractionType.modal_submit:
        match = re.fullmatch(r"against:[0-9]+:([0-9]{1,20})\.[a-f0-9]{32}", raw)
        if not match or not it.data.get("components"):
            return False
        source = getattr(it, "message", None)
        with get_conn(view.db_path) as tx:
            if not getattr(getattr(source, "flags", None), "ephemeral", False):
                source = roll_address.original(it, tx, view.roll_id)
            else:
                source = None
        form = Response(view, lang, source).form(int(match[1]))
        await announcer.run(it, form.resume, it, control=True)
        return True
    if it.data.get("component_type") != 2 or not controls.on_message(it, raw):
        return False
    for item in view.children:
        if controls.bare(item.custom_id) == raw:
            await item.callback(it)
            return True
    return False
