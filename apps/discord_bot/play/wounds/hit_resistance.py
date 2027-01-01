"""Insane talent consequences on the roll, and Insane constitution before taking a hit."""
from __future__ import annotations

import discord

from apps.discord_bot.play.wounds.adjust_post import post_result
from apps.discord_bot.posts.panels import ctx_for
from engine.discord import sheet_receipts, decision_posts, delivery, replies

from apps.discord_bot.posts.questions import QuestionView

from cocbot.rolls.outcome import outcome
from cocbot.characters.check_target import CheckTargetError
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.storage.requests import current
from engine.text.i18n import Msg, label, localize, render
from cocbot.pulp import insane_failures as F
from cocbot.pulp.roll_talent_service import RollTalentService
from cocbot.ui.talent_text import talent_display
from cocbot.ui.wound_text import wound_text
from cocbot.ui.roll_talent_text import roll_talent_lines
from engine.text.post_text import data_lang
from engine.table import audience
from engine.text import refusals


from cocbot.pulp.hit_choices import resistance
from cocbot.campaigns.hits import plan as hit_plan, SOURCES

from dataclasses import replace
from cocbot.pulp.table_effects import halved, bout_done
from cocbot.ui.quick_adjust_text import armour_note
from cocbot.campaigns.quick_adjust import player_adjust
from cocbot.pulp.service import PulpService
from cocbot.db import repo_investigators as repo


async def private_result(it, path, note, number):
    if await replies.private(it, note) is None:
        await replies.delivery_problem(it, number, partial=True, path=path, stage="private")


class HitChoice(QuestionView):
    """One claim shared by both buttons. The source writer rechecks its own target and
    calls reduce once for each hit after armour. Post only after the entire press commits."""

    def __init__(self, db_path, lang, inv, cid, offer_id, write, post, *, private=False, owner_only=False,
                 private_receipt=False):
        super().__init__(timeout=900)
        self.db_path, self.lang, self.cid = db_path, lang, cid
        self.iid, self.owner, self.name = inv.id, inv.owner_user_id, inv.name
        self.owner_only = owner_only
        self.private_receipt = private_receipt
        self.offer_id, self.write, self.post = str(offer_id), write, post
        self.private = private or cid is None
        self.private_prompt = None
        self.resist.label = label("fx17d2_con", lang, 80)
        self.take.label = label("fx18p_take", lang, 80)

    def prompt(self, damage):
        return render("fx18p_offer", self.lang, hero=self.name, damage=damage)

    @discord.ui.button(style=discord.ButtonStyle.primary)
    async def resist(self, interaction, button):
        await self.choose(interaction, True)

    @discord.ui.button(style=discord.ButtonStyle.secondary)
    async def take(self, interaction, button):
        await self.choose(interaction, False)

    async def choose(self, interaction, resist):
        if self.owner_only and getattr(self, "question_data", {}).get("offer"):
            from apps.discord_bot.play.rolls.push_delivery import settled_hit
            if await settled_hit(self.db_path, interaction, self.question_id):
                return
        try:
            with self.answering(interaction, "resist" if resist else "take") as tx:
                if self.owner_only and (why := audience.refusal(tx, audience.OWNER, audience.About(owner=self.owner),
                                                                interaction.user.id)):
                    raise InvalidState(refusals.message(why, audience.OWNER))
                inv, reduce = resistance(tx, interaction.user.id, self.owner, self.iid, self.cid,
                                         interaction.guild_id, interaction.channel_id, self.private,
                                         self.offer_id, interaction.id, resist, self.lang, result_line)
                notes = reduce.notes
                result = self.write(tx, inv, reduce)
        except CharacterError as e:
            await replies.reply_error(interaction, e, self.db_path)
            return
        except CheckTargetError as e:       # a target the rules could not read: not a refusal of the presser
            await replies.private(interaction, localize(e.args[0], self.lang))
            return
        self.stop()
        own = str(interaction.user.id) == str(self.owner)
        quiet = current.get() and current.get().quiet
        if self.private_receipt and own:
            # An owner-only receipt can include the calculation on the same private message.
            await self.post(interaction, result, "\n".join(notes + reduce.private), private_roll=reduce.private_roll)
        else:
            if quiet and own:
                notes.extend(reduce.private)
            await self.post(interaction, result, "\n".join(notes))
            if reduce.private and own and not quiet:
                await private_result(interaction, self.db_path, "\n".join(reduce.private), reduce.private_roll)
        message = getattr(interaction, "message", None)
        if replies.on_private_control(interaction):
            prompt = self.private_prompt
            message = prompt if prompt and prompt.id == getattr(message, "id", None) else None
            if caption := getattr(self, "answered_caption", None):
                post = decision_posts.public_original(interaction, self.db_path, self.question_id)
                if post:
                    try:
                        async with delivery.edit_lock(self.db_path, interaction.channel_id, post):
                            original = decision_posts.public_message(interaction, interaction.channel_id, post)
                            if not original:
                                raise sheet_receipts.DestinationChanged
                            with get_conn(self.db_path) as tx:
                                sheet_receipts.guard_link(tx, interaction.channel_id, campaign=self.cid, require_link=True)
                            await original.edit(content=caption, view=None)
                    except (discord.HTTPException, OSError):
                        await replies.delivery_problem(interaction, result.damage.roll_id, partial=True, path=self.db_path)
        if not self.owner_only and message:
            async with replies.host_lock(interaction):
                try:
                    caption = getattr(self, "answered_caption", None)
                    if caption:
                        with get_conn(self.db_path) as tx:
                            sheet_receipts.guard_link(tx, interaction.channel_id, campaign=self.cid, require_link=True)
                        await message.edit(content=caption, view=None)
                    else:
                        from apps.discord_bot.posts.waiting import finished_roll
                        await message.edit(view=None, **finished_roll(message, "wl_wound", "wl_typed_resist",
                                                                      "wl_damage_resist", "notice_injury"))
                except (discord.HTTPException, OSError, sheet_receipts.DestinationChanged):
                    if getattr(self, "answered_caption", None):
                        await replies.delivery_problem(interaction, result.damage.roll_id, partial=True, path=self.db_path)


async def personal_post(db_path, interaction, iid, name, result, lang, note="", source="wound"):
    from apps.discord_bot.play.luck.pulp_cog import send_result
    from apps.discord_bot.play.wounds.wound_followups import WoundNextView
    wound, hp = result
    view = None
    if wound.outcome == "con_roll" and hp != wound.hp_before:
        view = WoundNextView(ctx_for(db_path, interaction, lang), str(interaction.id), (iid, name))
    text = wound_text(name, wound, None, lang, applied=hp != wound.hp_before)
    if SOURCES[source].armour == "note":
        with get_conn(db_path) as conn:
            armour = armour_note(conn, iid, name, lang)
        if armour:
            text += "\n" + armour
    await send_result(interaction, "\n".join(filter(None, (note, text))), view=view, public=hp != wound.hp_before)


def write_wound(tx, hero, damage, guild, channel, *, reserve=None, off=0, reduce=None):
    cid = hero.ctx.campaign.id if hero.ctx else None
    source = "receipt" if reserve else "wound"
    inv = hero.inv
    expected = {"hp": inv.hp}
    r = hit_plan(tx, cid, inv, source, damage, tough=off, reduce=reduce)
    if cid is None:
        if reserve:
            reserve(tx, None)
        result = PulpService(tx).wound_personal(inv.owner_user_id, r.damage, guild, channel,
                                               planned=r, expected=expected, bound=inv.id)
        return result if r.damage else None
    res = player_adjust(tx, inv.owner_user_id, channel, {"hp": f"-{r.damage}"}, source=source,
                        planned=r, expected=expected)
    if res.campaign.id != cid or res.investigator.id != inv.id:
        raise InvalidState(Msg("pulp_changed"))
    if reserve:
        reserve(tx, res.hp_event_id)
    return res if r.damage else None


def wound_choice(db_path, lang, hero, damage, interaction, *, reserve=None, lead=None, off=0, payment=None, absorbed=0):
    cid = hero.ctx.campaign.id if hero.ctx else None

    def write(tx, inv, reduce):
        return write_wound(tx, replace(hero, inv=inv), damage, guild, channel, reserve=reserve, off=off, reduce=reduce)

    async def post(it, result, note):
        note = "\n".join(filter(None, (lead, note)))
        if result is None:
            await it.response.send_message(note + "\n" + render("fx18p_zero", lang), ephemeral=cid is None)
        elif cid is None:
            await personal_post(db_path, it, hero.inv.id, hero.inv.name, result, lang, note,
                                "receipt" if reserve else "wound")
        else:
            await post_result(db_path, it, result, lang, said=note or None, first_hit=reserve is None)

    guild, channel = interaction.guild_id, interaction.channel_id
    view = HitChoice(db_path, lang, hero.inv, cid, interaction.id, write, post)
    return view.ask(db_path, "wound", "either", user=hero.inv.owner_user_id, campaign=cid,
                    investigator=hero.inv.id, channel=channel, amounts={"hp": hero.inv.hp},
                    data=dict(guild=guild, request=interaction.id, damage=damage, off=off, lead=lead,
                              receipt=reserve is not None, payment=payment, absorbed=absorbed), prompt=view.prompt(damage - off))


def result_line(conn, roll, lang):
    from apps.discord_bot.play.combat.damage_text import hit_text
    lang = data_lang(lang)
    f = F.current(conn, roll)
    if not f:
        incoming = F.resisted_hit(conn, roll)
        if incoming:
            text = render("fx17d2_half", lang, damage=incoming, half=halved(incoming))
            return text + (" " + render("fx17d2_done", lang) if F.applied(conn, roll) else "")
        return None
    if f.key not in F.INJURY and f.key not in F.DURATION:
        return None
    if f.key in F.INJURY:
        effect = render("fx17d2_injury", lang, hit=hit_text(f.result, lang))
        if f.result["db_unknown"]:
            effect += " " + render("fx17d2_unknown", lang)
    else:
        effect = render("fx17d2_" + f.key, lang, n=f.result["total"])
        if f.incoming:
            effect += " " + render("fx17d2_full", lang, damage=f.incoming)
    if f.applied:
        effect += " " + render("fx17d2_done", lang)
    return render("fx17d2_result", lang, talent=talent_display(f.key), effect=effect)
def opposed_cost(conn, roll, lang):
    display = RollTalentService(conn).display(roll)
    if not any(t.how == "declared" and (roll.subject_kind == "characteristic" or t.talent_key == "insane_appearance")
               for t in display.rows):
        return []
    lines = roll_talent_lines(display, roll, lang, bout_done=bout_done(conn, roll.id),
                              consequence_line=result_line(conn, roll, lang))
    if roll.campaign_id and not outcome(roll).passed and not F.applied(conn, roll):
        if F.damage_due(conn, roll) or any(t.part and t.part.fail_bout for t in display.rows):
            lines.append(render("fx18p_opposed_cost", lang, id=roll.shown))
    return [f"#{roll.shown} · {roll.investigator_name} · {line}" for line in lines]


def injury_choice(parent, live, actor, request, damage, inv, tx, message):
    from apps.discord_bot.play.rolls.roll_actions import redraw_roll
    cid = live.campaign_id
    def write(db, target, reduce):
        return F.apply(db, live.id, actor, request, expected=damage, reduce=reduce)

    async def post(it, result, note):
        if result is None:
            await it.response.send_message(note + "\n" + render("fx18p_zero", parent.lang))
        else:
            await post_result(parent.db_path, it, result, parent.lang, said=note, first_hit=True)
        await redraw_roll(parent, message, it)

    choice = HitChoice(parent.db_path, parent.lang, inv, cid, request, write, post)
    choice.ask(parent.db_path, "injury", "either", user=inv.owner_user_id, campaign=cid,
               investigator=inv.id, roll=live.id, amounts={"hp": inv.hp}, tx=tx,
               data=dict(request=request, damage=damage, actor=actor))
    return choice


def injury_button(parent, roll, damage):
    personal = roll.campaign_id is None
    key = "fx18p_apply" if personal or outcome(roll).passed else "fx17d2_apply"
    button = discord.ui.Button(style=discord.ButtonStyle.danger,
                               label=label(key, parent.lang, 80, damage=damage, hero=roll.investigator_name))

    from apps.discord_bot.posts.questions import Decision
    with get_conn(parent.db_path) as conn:
        inv = repo.get(conn, roll.investigator_id)
    question = Decision(button).ask(parent.db_path, "apply.injury", "either" if roll.subject_key == "CON" else "keeper",
                                    roll=roll.id, user=roll.user_id, campaign=roll.campaign_id,
                                    investigator=roll.investigator_id, amounts={"hp": inv.hp} if inv else None,
                                    data=dict(damage=damage))

    async def press(interaction):
        from apps.discord_bot.play.rolls.roll_actions import redraw_roll
        actor = interaction.user.id
        choice = None
        try:
            with question.answering(interaction, "apply") as tx:
                if roll.subject_key != "CON":
                    from cocbot.campaigns.service import CampaignService
                    from cocbot.rolls.service import RollService
                    live = RollService(tx)._get(parent.roll_id)
                    if F.damage_due(tx, live) != damage:
                        raise InvalidState(Msg("fx17d2_gone"))
                    cid = live.campaign_id
                    inv = CampaignService(tx).entry(actor, cid, live.investigator_id).investigator
                    if hit_plan(tx, cid, inv, "injury", damage).question == "resist":
                        choice = injury_choice(parent, live, actor, interaction.id, damage, inv, tx,
                                               getattr(interaction, "message", None))
                if choice is None:
                    res = F.apply(tx, parent.roll_id, actor, interaction.id, expected=damage,
                                  guild=interaction.guild_id, channel=interaction.channel_id)
        except CharacterError as e:
            await replies.reply_error(interaction, e, parent.db_path)
            return
        if choice:
            await choice.present(interaction, choice.prompt(damage))
            return
        if personal:
            await personal_post(parent.db_path, interaction, roll.investigator_id, roll.investigator_name,
                                res, parent.lang)
        else:
            await post_result(parent.db_path, interaction, res, parent.lang, first_hit=True)
        await redraw_roll(parent, interaction.message, interaction)
    button.callback = press
    return button


def con_view(db_path, hero, damage, lang, preview_id, *, guild=None, channel=None):
    """The private wound preview is for one hero and one amount. The check has ordinary Luck and Push."""
    if not damage or F.CON not in hero.inv.talents:
        return None
    cid = hero.ctx.campaign.id if hero.ctx else None
    iid = hero.inv.id
    view = QuestionView(timeout=900)
    button = discord.ui.Button(label=label("fx17d2_con", lang, 80), style=discord.ButtonStyle.primary)

    async def press(interaction):
        from apps.discord_bot.play.rolls.check_post import roll_embed
        from apps.discord_bot.play.rolls.roll_views import roll_view
        user, guild, channel = interaction.user.id, interaction.guild_id, interaction.channel_id
        try:
            with view.answering(interaction, "roll") as tx:
                owner = hero.inv.owner_user_id
                plan = F.hit_plan(tx, user, owner, iid, cid, guild, channel)
                out = RollTalentService(tx).check(plan, owner, guild_id=guild, channel_id=channel, declare=F.CON,
                                                  request_id=f"insane_con:{preview_id}")
                if out.replayed:
                    raise InvalidState(Msg("nb_used"))
                roll = out.roll
                F.remember_hit(tx, roll, damage)
        except CharacterError as e:
            await replies.reply_error(interaction, e, db_path)
            return
        except CheckTargetError as e:       # a target the rules could not read: not a refusal of the presser
            await replies.private(interaction, localize(e.args[0], lang))
            return
        view.stop()
        async def publish():
            name = roll.investigator_name
            after = roll_view(db_path, roll, name, lang)
            kwargs = {"view": after} if after else {}
            from apps.discord_bot.play.rolls.roll_actions import sent_roll
            sent = await replies.addressed(interaction, interaction.response.send_message, (),
                                           dict(embed=roll_embed(db_path, roll, name, lang), gm_subject=roll,
                                                ephemeral=cid is None, **kwargs), ())
            await sent_roll(interaction, db_path, roll, after, sent)
        await replies.committed(interaction, publish(), number=roll.id, path=db_path)
    button.callback = press
    view.add_item(button)
    return view.ask(db_path, "preview", "either", user=hero.inv.owner_user_id, campaign=cid, investigator=iid,
                    channel=channel, amounts={"hp": hero.inv.hp},
                    data=dict(damage=damage, request=preview_id, guild=guild))
