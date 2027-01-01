"""Run and post checks from buttons pressed by players or Keepers."""
from __future__ import annotations

from typing import Optional

import discord

from engine.discord import sheet_receipts, replies
from apps.discord_bot.play.rolls.roll_actions import sent_roll

from cocbot.characters.check_target import CheckTargetError
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import label, localize, render
from cocbot.rolls.check_run import CheckArgs, PickWithdrawn, RequestGone, run_check
from cocbot.rolls.outcome import outcome
from engine.table.console_text import mention
from engine.table import pings
from cocbot.campaigns import sanity_loss


async def post_check_roll(interaction: discord.Interaction, db_path: str, subject: str, lang: str,

                          dying_roll: bool = True, judge=None, bare_line: Optional[str] = None, question=None,
                          near_death=False):
    """Post a check and return its roll, or None on refusal. CON rolls and Roll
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
            # Pulp p. 66. A successful rescue check has a fixed loss. Record
            # the zero in this question's transaction, just like a preset.
            if near_death and sanity_loss.is_sanity_roll(out.roll) and outcome(out.roll).passed:
                keeper = pings.primary_gm(tx, out.roll.campaign_id)
                sanity_loss.apply_loss(tx, keeper, out.roll.id, "0/1")
            if judge is not None and subject != "CON":
                judge(out.roll)
    except CheckTargetError as e:
        await replies.private(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return None
    except CharacterError as e:
        await replies.reply_error(interaction, e, db_path)
        return None
    roll = out.roll
    return await post_stored_check(interaction, db_path, roll, lang, bare_line, near_death=near_death)


async def post_stored_check(interaction, db_path, roll, lang, bare_line=None, *, near_death=False):
    """Draw the stored roll after its judgement commits."""
    await replies.committed(interaction, _stored(interaction, db_path, roll, lang, bare_line, near_death),
                            number=roll.id, path=db_path)
    return roll


async def _stored(interaction, db_path, roll, lang, bare_line, near_death):
    from apps.discord_bot.play.rolls.check_post import roll_embed
    from apps.discord_bot.play.rolls.roll_views import roll_view
    if near_death and outcome(roll).passed:
        bare_line = render("tr2_near_pass", lang)
    if bare_line is not None:       # a roll posted without Luck or Push, the line saying why
        kwargs = {"embed": roll_embed(db_path, roll, interaction.user.display_name, lang, extra_lines=[bare_line],
                                      buttons=False)}
        if roll.private:
            kwargs["ephemeral"] = True
        sent = await replies.addressed(interaction, interaction.response.send_message, (), dict(kwargs, gm_subject=roll), ())
        await sent_roll(interaction, db_path, roll, None, sent)
        return roll
    kwargs = {"embed": roll_embed(db_path, roll, interaction.user.display_name, lang)}
    view = roll_view(db_path, roll, interaction.user.display_name, lang)
    if near_death and view and view.sanity_button:
        view.sanity_button.label = label("tr2_near_fail", lang, 80)
    if view is not None:
        kwargs["view"] = view
    if roll.private:
        kwargs["ephemeral"] = True
    sent = await replies.addressed(interaction, interaction.response.send_message, (), dict(kwargs, gm_subject=roll), ())
    await sent_roll(interaction, db_path, roll, view, sent)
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


async def keeper_roll_for_player(interaction: discord.Interaction, db_path: str, campaign_id: int,
                                 investigator_id: int, lang: str, judge=None, dying_roll: bool = False,
                                 args=None, line_code: Optional[str] = None, question=None):
    """Roll for a participant at a Keeper's or assistant's request. The player owns the roll and any Luck spend
    (Keeper Rulebook p. 99, our reading). The default check is CON. INT and party prompts supply their own args.
    Post the result with its buttons and return the roll, or explain a refusal and return None.
    A weapon skill without a selected weapon raises PickNeeded before rolling.
    """
    from apps.discord_bot.play.rolls.check_post import roll_embed
    from apps.discord_bot.play.rolls.roll_views import roll_view
    with get_conn(db_path) as conn:
        r = conn.execute("SELECT user_id FROM campaign_investigators WHERE campaign_id=? AND investigator_id=?",
                         (int(campaign_id), int(investigator_id))).fetchone()
    if r is None:
        await replies.private(interaction, f"⚠️ {render('not_in_campaign', lang)}")
        return None
    try:
        from contextlib import nullcontext
        with (question.answering(interaction, "roll") if question else nullcontext()) as tx:
            _, out = run_check(db_path, r[0], interaction.guild_id, getattr(interaction, "channel_id", None),
                               args or CheckArgs("CON"), lang, None, pin=(int(campaign_id), int(investigator_id)),
                               picker=interaction.user.id if args and args.prompted and args.pick else None,
                               question_subject=getattr(question, "roll_subject", None),
                               judge_dying=dying_roll, standard_actor=interaction.user.id if args and args.prompted else None,
                               tx=tx, judge_hit=judge if args is None else None)
            if judge is not None and args is not None:
                if args.prompted:
                    judge(out.roll, out.wound)
                else:
                    judge(out.roll)
    except PickWithdrawn:
        await replies.refuse(interaction, "gm_only", db_path)
        return None
    except RequestGone:                 # pressed outside the campaign's channels: the player's roll is made only there
        await replies.private(interaction, f"⚠️ {render('b14l_rec_channel', lang)}")
        return None
    except CheckTargetError as e:
        await replies.private(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
        return None
    except CharacterError as e:
        from apps.discord_bot.play.combat.ammo_views import empty_reply
        # Offer Reload to the Keeper too.
        if not await empty_reply(db_path, interaction, e, lang, player=r[0], campaign_id=int(campaign_id)):
            await replies.reply_error(interaction, e, db_path)
        return None
    roll = out.roll
    async def show():
        view = roll_view(db_path, roll, interaction.user.display_name, lang)
        context = dict(name=interaction.user.display_name, keeper=str(interaction.user.id),
                       family=line_code or ("party" if args is not None else "con"))
        line = delegation(roll, view, lang, context)
        embed = roll_embed(db_path, roll, interaction.user.display_name, lang, extra_lines=[line])
        from apps.discord_bot.posts.questions import fresh_recipients
        changes = sheet_receipts.Receipt()
        changes.attach(embed)
        sent = await replies.send_parts(None, None, None, view, embed=embed, track=False, ping_it=interaction,
                                        gm_subject=roll,
                                        notify=pings.recipients(interaction.user.id, waiting=(
                                            roll.user_id, *changes.notify, *fresh_recipients(view))),
                                        allowed_mentions=discord.AllowedMentions.none())
        await sent_roll(interaction, db_path, roll, view, sent, context=context)
        changes.claim()
        if args is not None:            # a list weapon not on the player's sheet: asked of the Keeper
            from apps.discord_bot.play.combat.weapon_pick_views import offer_add_for
            await offer_add_for(db_path, interaction, roll, lang, player=roll.user_id, campaign_id=int(campaign_id))
    await replies.committed(interaction, show(), number=roll.id, path=db_path, stage="player")
    return roll


async def roll_for(it, args, *, path, campaign, character, lang, question=None, stored=None):
    """The same delegated roll before and after a weapon question outlives its party post."""
    from apps.discord_bot.play.wounds.wound_views import after_check
    from apps.discord_bot.play.rolls.after_roll import after_read
    wound = None

    def judged(roll, result):
        nonlocal wound
        wound = result
        if stored:
            stored(roll)

    roll = await keeper_roll_for_player(it, path, int(campaign), int(character), lang, judge=judged,
                                        dying_roll=True, args=args, question=question)
    if roll is not None:
        await after_check(path, it, roll, lang, wound)
        await after_read(path, it, roll, lang)
    return roll


def delegation(roll, view, lang, context):
    # every line names only the Luck and Push buttons this post carries (the party
    # prompt's, the CON buttons', and the line of the caller's own for the INT roll)
    kids = list(getattr(view, "children", None) or [])
    luck = getattr(view, "luck_button", None) in kids if kids else False
    push = getattr(view, "push_button", None) in kids if kids else False
    line_code = context["family"]
    family = _KEEPER_LINES.get(line_code)
    code = family[(luck, push)] if family is not None else line_code
    return render(code, lang, name=roll.investigator_name or "?", keeper=mention(context["keeper"]),
                  player=mention(roll.user_id))


async def con_roll_for(view, interaction: discord.Interaction, campaign_id: Optional[int],
                       investigator_id: Optional[int], judge=None, dying_roll: bool = False):
    """A state's CON button: the player's ordinary check (post_check_roll), or, pressed by a Keeper of the
    campaign, the same check rolled for them (keeper_roll_for_player; still the player's roll, Luck theirs)."""
    if campaign_id is not None and investigator_id is not None and view.by_keeper(interaction):
        return await keeper_roll_for_player(interaction, view.ctx.db_path, campaign_id, investigator_id,
                                            view.ctx.lang, judge, dying_roll=dying_roll, question=view)
    return await post_check_roll(interaction, view.ctx.db_path, "CON", view.ctx.lang, dying_roll=dying_roll,
                                 judge=judge, question=view)
