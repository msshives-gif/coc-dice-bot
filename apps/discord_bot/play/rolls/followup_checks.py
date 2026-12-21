"""Run and post checks from buttons pressed by players or Keepers."""
from __future__ import annotations

from typing import Optional

import discord

from apps.discord_bot.posts import announcer
from apps.discord_bot.posts.once_views import _say, ctx_for
from apps.discord_bot.posts.panels import reply_error
from apps.discord_bot.posts.post_views import hold

from cocbot.characters.check_target import CheckTargetError
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, render
from cocbot.rolls.check_run import CheckArgs, RequestGone, run_check
from cocbot.rolls.outcome import outcome
from cocbot.ui.keeper_text import mention


async def post_check(interaction: discord.Interaction, db_path: str, subject: str, lang: str) -> bool:
    """An ordinary /check of ``subject`` for the presser, posted as /check posts it (with its usual buttons). False:
    refused, nothing rolled."""
    return await post_check_roll(interaction, db_path, subject, lang) is not None


async def post_check_roll(interaction: discord.Interaction, db_path: str, subject: str, lang: str,

                          dying_roll: bool = True, judge=None, bare_line: Optional[str] = None, question=None,
                          near_death=False):
    """post_check, returning the roll posted (None: refused, nothing rolled). CON rolls and Roll
    INT read its result. dying_roll False: the roll is never read as a dying hero's CON roll (a wound's Roll CON).
    judge, called with the roll before it is drawn, writes what the roll's result sets, so the roll's
    own text and buttons already show the judgement (it must not raise)."""
    try:
        from contextlib import nullcontext
        with (question.answering(interaction, "roll") if question else nullcontext()) as tx:
            _, out = run_check(db_path, interaction.user.id, interaction.guild_id, getattr(interaction, "channel_id", None),
                               CheckArgs(subject), lang, None, judge_dying=dying_roll,
                               question_subject=getattr(question, "roll_subject", None),
                               tx=tx, judge_hit=judge if subject == "CON" else None)
            if judge is not None and subject != "CON":
                judge(out.roll)
    except CheckTargetError as e:
        await _say(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return None
    except CharacterError as e:
        await reply_error(interaction, e, ctx_for(db_path, interaction, lang))
        return None
    roll = out.roll
    return await post_stored_check(interaction, db_path, roll, lang, bare_line, near_death=near_death)


async def post_stored_check(interaction, db_path, roll, lang, bare_line=None, *, near_death=False):
    """Draw the stored roll after its judgement commits."""
    from apps.discord_bot.play.rolls.check_post import roll_embed
    from apps.discord_bot.play.rolls.roll_views import roll_view
    if near_death and outcome(roll).passed:
        bare_line = render("tr2_near_pass", lang)
    if bare_line is not None:       # a roll posted without Luck or Push, the line saying why
        kwargs = {"embed": roll_embed(db_path, roll, interaction.user.display_name, lang, extra_lines=[bare_line],
                                      buttons=False)}
        if roll.private:
            kwargs["ephemeral"] = True
        await interaction.response.send_message(**kwargs)
        return roll
    kwargs = {"embed": roll_embed(db_path, roll, interaction.user.display_name, lang)}
    view = roll_view(db_path, roll, interaction.user.display_name, lang)
    if near_death and view and view.sanity_button:
        view.sanity_button.label = label("tr2_near_fail", lang, 80)
    if view is not None:
        kwargs["view"] = view
    if roll.private:
        kwargs["ephemeral"] = True
    hold(view, await interaction.response.send_message(**kwargs))
    return roll


# the Keeper-rolled line by the buttons its post carries: (Luck, Push) -> its code
_KEEPER_LINES = {
    "party": {(True, True): "b15j_keeper_rolled", (True, False): "b16p1_keeper_rolled_luck",
              (False, True): "b16p1_keeper_rolled_push", (False, False): "b16p1_keeper_rolled_none"},
    "con": {(True, True): "fx16c_keeper_con_both", (True, False): "b14l_keeper_rolled",
            (False, True): "fx16c_keeper_con_push", (False, False): "fx16c_keeper_con_none"},
    "b16s_keeper_rolled_int": {(True, True): "b16s_keeper_rolled_int", (True, False): "fx16c_keeper_int_luck",
                               (False, True): "fx16c_keeper_int_push", (False, False): "fx16c_keeper_int_none"},
}


async def keeper_con_roll(interaction: discord.Interaction, db_path: str, campaign_id: int, investigator_id: int,
                          lang: str, judge=None, dying_roll: bool = False, args=None, line_code: Optional[str] = None, question=None):
    """A Keeper or assistant presses a participant's CON button for them. It is the investigator's
    own CON check (its roller is the participant's player, Keeper Rulebook p. 99 "own rolls"; the bot's reading), rolled
    at the Keeper's press with the participant's values in the campaign, judged as the player's would be (judge, before
    it is drawn; dying_roll: read as the dying roll) and posted at once with the roll's own buttons, so the player may
    spend Luck on it afterwards (the Keeper never can: the Luck button answers its roller only). Returns the roll (None:
    refused, said). args, another check made the same way (a party prompt's roll for an absent player);
    a weapon-skill roll with no weapon picked raises PickNeeded, rolling nothing (weapon_pick_views.picking asks)."""
    from apps.discord_bot.play.rolls.check_post import roll_embed
    from apps.discord_bot.play.rolls.roll_views import roll_view
    with get_conn(db_path) as conn:
        r = conn.execute("SELECT user_id FROM campaign_investigators WHERE campaign_id=? AND investigator_id=?",
                         (int(campaign_id), int(investigator_id))).fetchone()
    if r is None:
        await _say(interaction, f"⚠️ {render('not_in_campaign', lang)}")
        return None
    try:
        from contextlib import nullcontext
        with (question.answering(interaction, "roll") if question else nullcontext()) as tx:
            _, out = run_check(db_path, r[0], interaction.guild_id, getattr(interaction, "channel_id", None),
                               args or CheckArgs("CON"), lang, None, pin=(int(campaign_id), int(investigator_id)),
                               question_subject=getattr(question, "roll_subject", None),
                               judge_dying=dying_roll, standard_actor=interaction.user.id if args and args.prompted else None,
                               tx=tx, judge_hit=judge if args is None else None)
            if judge is not None and args is not None:
                if args.prompted:
                    judge(out.roll, out.wound)
                else:
                    judge(out.roll)
    except RequestGone:                 # pressed outside the campaign's channels: the player's roll is made only there
        await _say(interaction, f"⚠️ {render('b14l_rec_channel', lang)}")
        return None
    except CheckTargetError as e:
        await _say(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return None
    except CharacterError as e:
        from apps.discord_bot.play.combat.ammo_views import empty_reply     # Reload for the Keeper too
        if not await empty_reply(db_path, interaction, e, lang, player=r[0], campaign_id=int(campaign_id)):
            await reply_error(interaction, e, ctx_for(db_path, interaction, lang))
        return None
    roll = out.roll
    view = roll_view(db_path, roll, interaction.user.display_name, lang)
    # every line names only the Luck and Push buttons this post carries (the party
    # prompt's, the CON buttons', and the line of the caller's own for the INT roll)
    kids = list(getattr(view, "children", None) or [])
    luck = getattr(view, "luck_button", None) in kids if kids else False
    push = getattr(view, "push_button", None) in kids if kids else False
    family = _KEEPER_LINES.get(line_code or ("party" if args is not None else "con"))
    code = family[(luck, push)] if family is not None else line_code
    line = render(code, lang, name=roll.investigator_name or "?", keeper=mention(interaction.user.id),
                  player=mention(r[0]))
    embed = roll_embed(db_path, roll, interaction.user.display_name, lang, extra_lines=[line])
    kwargs = {"embed": embed, "allowed_mentions": discord.AllowedMentions.none()}
    if view is not None:
        kwargs["view"] = view
    changes = announcer.Receipt()
    changes.attach(embed)
    hold(view, await interaction.response.send_message(**kwargs))
    changes.claim()
    if args is not None:            # a list weapon not on the player's sheet: asked of the Keeper
        from apps.discord_bot.play.combat.weapon_pick_views import offer_add_for
        await offer_add_for(db_path, interaction, roll, lang, player=r[0], campaign_id=int(campaign_id))
    return roll


async def con_roll_for(view, interaction: discord.Interaction, campaign_id: Optional[int],
                       investigator_id: Optional[int], judge=None, dying_roll: bool = False):
    """A state's CON button: the player's ordinary check (post_check_roll), or, pressed by a Keeper of the
    campaign, the same check rolled for them (keeper_con_roll; still the player's roll, Luck theirs)."""
    if campaign_id is not None and investigator_id is not None and view.by_keeper(interaction):
        return await keeper_con_roll(interaction, view.ctx.db_path, campaign_id, investigator_id, view.ctx.lang, judge,
                                     dying_roll=dying_roll, question=view)
    return await post_check_roll(interaction, view.ctx.db_path, "CON", view.ctx.lang, dying_roll=dying_roll,
                                 judge=judge, question=view)
