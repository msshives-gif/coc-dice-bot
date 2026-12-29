"""Register /check, run checks and suggest options as the player types."""
from __future__ import annotations

import dataclasses
import logging
from functools import partial
from typing import List, Optional

import discord
from discord import app_commands

from engine.discord import sheet_receipts, contests, replies
from engine.discord.channels import at_channel
from apps.discord_bot.play.rolls.after_roll import (after_read,
                                                    after_augment)
from apps.discord_bot.play.rolls.check_subjects import subject_choices, subject_value
from apps.discord_bot.posts.option_labels import value_for
from apps.discord_bot.posts.questions import fresh_recipients
from apps.discord_bot.play.rolls.keeper_pick_views import keeper_request
from apps.discord_bot.play.rolls.check_post import roll_embed, difficulty_dropped_line
from apps.discord_bot.play.rolls.roll_views import roll_view
from apps.discord_bot.play.combat.weapon_pick_views import picking
from apps.discord_bot.play.combat.shot_sets import several_shots, auto_fire
from apps.discord_bot.play.rolls.contest import start_opposed
from apps.discord_bot.play.wounds.wound_views import after_check
from cocbot import combat_pick as P, weapon_list as WL
from cocbot.campaigns.checks import plan_check, check_ruleset
from cocbot.campaigns.rules import standalone_profile
from cocbot.campaigns.service import CampaignService
from cocbot.characters.check_target import (
    NUMERIC_MAX,
    NUMERIC_MIN,
    CheckTargetError,
)
from cocbot.characters.service import InvestigatorService
from cocbot.characters.collection import playing_campaign
from apps.discord_bot.play.rolls.roll_actions import sent_roll
from engine.errors import CharacterError
from cocbot.characters.sheet_values import load_weapons
from cocbot.combat_dual import with_args
from engine.storage.connection import get_conn
from engine.text.i18n import render
from cocbot.mechanics.check_dice import MAX_BONUS_PENALTY_DICE
from cocbot.pulp.roll_talent_service import RollStored
from cocbot.pulp.roll_talents import declare_choices, settle_choices, combined_choices
from cocbot.rolls.check_run import CheckArgs, run_check
from cocbot.rolls.combined import not_with
from cocbot.rolls.service import luck_scope
from cocbot.rulesets import PULP
from cocbot.ui.roll_talent_text import declare_choice_label

log = logging.getLogger("cocbot")

DIFFICULTY_CHOICES = [app_commands.Choice(name="Regular", value="regular"),
                      app_commands.Choice(name="Hard", value="hard"),
                      app_commands.Choice(name="Extreme", value="extreme")]
# a ranged check's band (cocbot.combat.BANDS; Keeper Rulebook p. 112)
NEED_CHOICES = [app_commands.Choice(name="Both must succeed", value="both"),     # a combined roll
                app_commands.Choice(name="Either is enough", value="either")]
RANGE_CHOICES = [app_commands.Choice(name="Normal (base range)", value="normal"),
                 app_commands.Choice(name="Long (up to twice: Hard; a Throw with no weapon: extended, a penalty die)", value="long"),
                 app_commands.Choice(name="Very long (up to four times: Extreme)", value="very_long"),
                 app_commands.Choice(name=render("fx18k_point_choice", "en"), value="point_blank")]


def _asked(ns) -> tuple:
    """(net dice, difficulty) a /check's autocomplete reads from the options already filled in (unset: 0,
    "regular"). hidden no longer changes who settles a part, so it is not read."""
    try:
        net = int(getattr(ns, "bonus_penalty", 0) or 0)
    except (TypeError, ValueError):
        net = 0
    difficulty = getattr(ns, "difficulty", None)
    difficulty = str(getattr(difficulty, "value", difficulty) or "regular").lower()
    if difficulty not in ("regular", "hard", "extreme"):
        difficulty = "regular"
    return net, difficulty


async def proceed(db_path, plain_check, interaction, args, *, opposed=False):
    lang = replies.language(db_path, interaction)
    if args.weapon or args.pick or args.shots > 1 or args.bullets:
        with get_conn(db_path) as tx:
            sheet_receipts.guard_link(tx, interaction.channel_id)
    if args.shots > 1:
        return await several_shots(db_path, interaction, args, lang)
    if args.bullets:
        return await auto_fire(db_path, interaction, args, lang)
    if opposed:
        return await start_opposed(db_path, interaction, args)
    await plain_check(interaction, args)


def register_check(bot) -> app_commands.Command:
    tree = bot.tree

    @tree.command(
        name="check",
        description="CoC 7e check: a target number, a skill or a characteristic, using your investigator.",
    )
    @app_commands.describe(
        target_or_skill=render("fx18s_check_subject", "en", lo=NUMERIC_MIN, hi=NUMERIC_MAX),
        bonus_penalty="Bonus (+) or penalty (-) dice",
        difficulty="Required difficulty (default Regular)",
        talents="Pulp heroes: add talent bonus dice automatically (default on)",
        hidden="Only you see the result (a campaign's players cannot use it in the campaign's channels)",
        declare="Pulp heroes: a talent to use on this roll, said before it (pick from the list; Luck costs are paid)",
        opposed="Start an opposed roll: anyone else presses Roll against to roll the other side (no difficulty)",
        range="Firearms, bows, thrown weapons: the band; a Throw with no weapon: normal or long (a penalty die)",
        bullets=render("fx18a_bullets", "en"),
        targets=render("fx18a_targets", "en"),
        yards=render("fx18a_yards", "en"),
        volley=render("fx18a_volley", "en"),
        shots="Several shots in one round with one weapon (a handgun's 1 (3), a shotgun's 1 or 2): how many",
        weapon="The weapon (asked otherwise): one of your sheet's weapons, or one from the full list",
        also=render("check_second_skill", "en"),
        need="Combined roll: both must succeed (default), or either is enough",
        dual="Pulp: one hand's attack with a weapon in each hand (a penalty die, wider fumbles; p. 71)",
    )
    @app_commands.choices(difficulty=DIFFICULTY_CHOICES, range=RANGE_CHOICES, need=NEED_CHOICES)
    async def check(
        interaction: discord.Interaction,
        target_or_skill: str,
        bonus_penalty: int = 0,
        difficulty: Optional[app_commands.Choice[str]] = None,
        talents: bool = True,
        hidden: bool = False,
        declare: Optional[str] = None,
        opposed: bool = False,
        range: Optional[app_commands.Choice[str]] = None,
        bullets: Optional[app_commands.Range[int, 1, 100]] = None,
        shots: Optional[app_commands.Range[int, 1, 10]] = None,
        weapon: Optional[str] = None,
        also: Optional[str] = None,
        need: Optional[app_commands.Choice[str]] = None,
        dual: bool = False,
        targets: Optional[app_commands.Range[int, 1, 33]] = None,
        yards: Optional[app_commands.Range[int, 0]] = None,
        volley: Optional[app_commands.Range[int, 3, 100]] = None,
    ) -> None:
        read = check.extras["read_options"]
        try:
            target_or_skill, also, weapon, declare = read(interaction, target_or_skill, also, weapon, declare,
                                                          bonus_penalty, difficulty)
        except CharacterError as exc:
            return await replies.reply_error(interaction, exc, bot.db_path)
        args = CheckArgs(target_or_skill, bonus_penalty, difficulty.value if difficulty else "regular", talents, hidden,
                         declare, range.value if range else None, int(bullets or 0), int(shots or 0),
                         (weapon or "").strip() or None, also=(also or "").strip() or None,
                         need=need.value if need else "both", targets=targets if targets is not None else 1,
                         yards=yards or 0, volley=volley)
        lang = replies.language(bot.db_path, interaction)
        if (not bullets and any(x is not None for x in (targets, yards, volley))) or (yards and args.targets < 2):
            await replies.private(interaction, render("fx18a_options", lang))
            return
        if abs(bonus_penalty) > MAX_BONUS_PENALTY_DICE:
            await replies.private(interaction, render("fx18w_dice", lang))
            return
        if dual:                                # dual wielding (Pulp Cthulhu p. 71)
            refused = with_args(args, bullets=bool(bullets))
            if refused is not None:
                await replies.private(interaction, f"❌ {render(refused, lang)}")
                return
            args = dataclasses.replace(args, dual=True, bonus_penalty=args.bonus_penalty - 1)
        if args.also:                           # a combined roll is no attack or opposed roll
            with_ = not_with(opposed=opposed, bullets=bullets, shots=bool(shots and shots > 1), range=range,
                             weapon=args.weapon)
            if with_ is not None:
                await replies.private(interaction, f"❌ {render('b16r_not_with', lang, option=with_)}")
                return
        elif need is not None:                  # need: alone asks for nothing; said, not ignored
            await replies.private(interaction, f"❌ {render('b16r_need_alone', lang)}")
            return
        if shots and shots > 1 and (bullets or opposed):     # several shots are neither
            await replies.private(interaction, f"❌ {render('sw_d_shots_not_with', lang)}")
            return
        if (range or bullets) and opposed:      # a range or bullets go with an attack, not an opposed roll
            # a Throw's extended distance is one penalty die, typed by hand here (K p. 77)
            why = "fx16t_not_opposed_range" if range and range.value in ("long", "very_long") and not bullets \
                else "cb_not_opposed"
            await replies.private(interaction, f"❌ {render(why, lang)}")
            return
        # The same continuation is available to a pre-roll question after restart.
        await picking(bot.db_path, interaction, args, lang, partial(proceed, bot.db_path, plain_check),
                      opposed=opposed)

    async def plain_check(interaction, args, stored=None, question=None) -> None:
        """stored: called with the roll once it is written, before any Discord call (a party prompt counts
        it and enters its Sanity loss there)."""
        lang = "en"
        channel_id = getattr(interaction, "channel_id", None)
        try:
            lang = replies.language(bot.db_path, interaction)
            # Pulp talents: a declared part acts on the roll, then the automatic talent die (nothing
            # for standard 7e; talents:false turns it off), all recorded with the roll in its transaction. The
            # plan and the roll go through run_check, the path the Keeper's request rolls through too.
            from contextlib import nullcontext
            with (question.answering(interaction, "roll") if question else nullcontext()) as tx:
                plan, out = run_check(bot.db_path, interaction.user.id, interaction.guild_id, channel_id, args, lang,
                                      getattr(interaction, "id", None), standard_actor=interaction.user.id, tx=tx)
                if question and stored and out.roll:
                    stored(out.roll)
        except CheckTargetError as e:
            from engine.text.i18n import localize
            await replies.private(interaction, f"❌ {localize(e.args[0] if e.args else e, lang)}")
            return
        except CharacterError as e:
            from apps.discord_bot.play.combat.ammo_views import empty_reply
            # Offer Reload for an empty gun.
            if await empty_reply(bot.db_path, interaction, e, lang, hidden=args.hidden):
                return
            # every refusal of the declare option follows the viewer's language, as the apply refusals do
            await replies.reply_error(interaction, e, bot.db_path)
            return
        except RollStored:                      # the roll is stored; reading it back failed
            log.exception("/check: the roll is stored, but reading it back failed")
            from engine.storage.requests import current
            request = current.get()
            await replies.delivery_problem(interaction, request.roll_id if request else None, path=bot.db_path, stage="send")
            return
        if out.ask is not None:
            # a Keeper picks the declared part's effect first; the request is public, nothing is rolled
            text, request = keeper_request(bot.db_path, plan, out.ask, args, roller=interaction.user.id,
                                           display_name=interaction.user.display_name, lang=lang,
                                           guild_id=interaction.guild_id, channel_id=channel_id,
                                           request_id=getattr(interaction, "id", None))
            if args.weapon or args.pick:
                contests.check_destination(bot.db_path, channel_id)
            await request.post(interaction, text)
            return
        roll = out.roll
        if stored is not None and not question:
            stored(roll)

        async def show():
            judged_now = out.wound
            embed = roll_embed(bot.db_path, roll, interaction.user.display_name, lang,
                               extra_lines=difficulty_dropped_line(args, roll, lang))
            kwargs = {"embed": embed}
            view = roll_view(bot.db_path, roll, interaction.user.display_name, lang)
            if view is not None:
                view.extra_lines = tuple(difficulty_dropped_line(args, roll, lang))
                kwargs["view"] = view
            if roll.private:
                kwargs["ephemeral"] = True
            changes = sheet_receipts.Receipt()
            if not roll.private:
                changes.attach(embed)
                if args.weapon or args.pick:
                    contests.check_destination(bot.db_path, channel_id)
            notify = fresh_recipients(view, kind="run.verdict") if not roll.private else ()
            if notify:
                sent = await replies.addressed(interaction, replies.sender(interaction), (), kwargs, notify)
            else:
                sent = await replies.sender(interaction)(**kwargs)
            await sent_roll(interaction, bot.db_path, roll, view, sent)
            if not roll.private:
                changes.claim(attack=f"roll:{roll.id}")
            await after_check(bot.db_path, interaction, roll, lang, judged_now)
            # A check judged by the bot gets one follow-up.
            await after_read(bot.db_path, interaction, roll, lang)
            # Account for the Sanity cost of an augmented skill.
            await after_augment(bot.db_path, interaction, roll, lang)

        await replies.committed(interaction, show(), number=roll.id, path=bot.db_path)

    check.extras["plain_check"] = plain_check      # a party prompt's roll (party_prompts.PromptView)
    return check


def register_check_autocompletes(bot, check: app_commands.Command) -> None:
    @check.autocomplete("weapon")
    @at_channel(0)
    async def weapon_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
        """The roller's sheet weapons for the skill typed (all of them when it cannot be read), then
        the weapons list (a search of what is typed, else the weapons for the skill)."""
        try:                                    # an autocomplete that fails offers nothing, never raises
            raw = getattr(getattr(interaction, "namespace", None), "target_or_skill", None)
            subject, _ = read_subjects(interaction, raw, None)
            return _weapon_choices(interaction, current, subject=subject)
        except Exception:                       # noqa: BLE001 - the box shows no choices; typing the weapon still works
            log.warning("/check weapon autocomplete failed", exc_info=True)
            return []

    def _weapon_choices(interaction, current: str, *, subject=None, read=None):
        cur = (current or "").strip()
        from apps.discord_bot.posts.option_labels import labels
        rows, matches = [], set()
        with get_conn(bot.db_path) as conn:
            lang = replies.language(conn, interaction)
            skill, inv, ruleset = None, None, None
            modern = False
            raw = subject or str(getattr(getattr(interaction, "namespace", None), "target_or_skill", "") or "")
            try:
                plan = plan_check(conn, interaction.user.id, interaction.guild_id,
                                  getattr(interaction, "channel_id", None), raw, pending=[])
                modern = P.modern_game(plan)
                skill = plan.target.key if plan.target.kind == "skill" else None
                inv = plan.target.investigator
                ruleset = getattr(inv, "ruleset", None) if inv is not None else plan.rules.ruleset
            except Exception:                   # noqa: BLE001 - an unreadable skill: every sheet weapon, the whole list
                ctx = CampaignService(conn).context(interaction.user.id, getattr(interaction, "channel_id", None))
                inv = ctx.investigator if ctx is not None else \
                    InvestigatorService(conn).active(interaction.user.id, interaction.guild_id)
                modern = bool(ctx and ctx.rules.modern_game)
                ruleset = getattr(inv, "ruleset", None)
            low = cur.casefold()
            if inv is not None:
                for w in load_weapons(conn, inv.id):
                    if skill is None or w.skill_key == skill:
                        code = f"{P.SHEET_PREFIX}{w.id}"
                        rows.append((code, w.name, f"🎒 {w.name}"))
                        if not low or low in w.name.casefold():
                            matches.add(code)
                if skill == P.UNARMED_SKILL:
                    name = render("b15w_opt_unarmed", lang)
                    rows.append((P.UNARMED, None, name))
                    if not low or low in name.casefold():
                        matches.add(P.UNARMED)
            found = WL.search(cur) if cur else (P.list_for_skill(skill, ruleset) if skill else WL.weapons())
            matches.update(f"{P.LIST_PREFIX}{e['id']}" for e in found)
            for entry in WL.available(WL.weapons(), modern, ruleset):
                name = entry["zh"] if lang == "zh" else entry["en"]
                rows.append((f"{P.LIST_PREFIX}{entry['id']}", None, f"📜 {name}"))
        if read:
            return labels(rows, read=read, weapons=True)
        return [c for c in labels(rows, weapons=True) if c.value in matches or (low and low in c.name.casefold())][:25]

    @check.autocomplete("also")
    async def also_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
        """The same subjects as target_or_skill, without a plain number."""
        if current.strip().isdigit():
            return []
        return await check_autocomplete(interaction, current)

    @check.autocomplete("target_or_skill")
    @at_channel(0)
    async def check_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
        if current.strip().isdigit():
            return [app_commands.Choice(name=f"Target {current.strip()}"[:100], value=current.strip()[:100])]
        with get_conn(bot.db_path) as conn:
            lang = replies.language(conn, interaction)
            channel_id = getattr(interaction, "channel_id", None)
            ctx = CampaignService(conn).context(interaction.user.id, channel_id)
            inv = ctx.investigator if ctx is not None else \
                InvestigatorService(conn).active(interaction.user.id, interaction.guild_id)
            # the ruleset /check resolves names under here; Pulp-only skills only where Pulp is in force
            return subject_choices(conn, lang, current, inv,
                                   check_ruleset(conn, interaction.user.id, interaction.guild_id, channel_id),
                                   stat_names=inv is None)

    @check.autocomplete("declare")
    @at_channel(0)
    async def declare_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
        """The hero's held talent parts that can act on a roll, for the subject typed when it resolves
        (every such part when it does not); declare-only parts and free ones."""
        return _declarations(interaction, current, getattr(interaction, "namespace", None))

    def _declarations(interaction, current, ns, limit=25):
        typed = str(getattr(ns, "target_or_skill", None) or "").strip()
        typed, also = read_subjects(interaction, typed, getattr(ns, "also", None))
        channel_id = getattr(interaction, "channel_id", None)
        # the other options as filled in so far (who settles a two-effect part depends on them)
        net, asked_difficulty = _asked(ns)
        with get_conn(bot.db_path) as conn:
            lang = replies.language(conn, interaction)
            plan = None
            if typed:
                try:
                    plan = plan_check(conn, interaction.user.id, interaction.guild_id, channel_id, typed, pending=[])
                except (CheckTargetError, CharacterError):
                    plan = None
            if plan is not None:
                inv = plan.target.investigator
            else:
                # no subject yet: the rules and Luck scope of this channel (a numeric target names no skill)
                try:
                    plan = plan_check(conn, interaction.user.id, interaction.guild_id, channel_id, "1")
                except (CheckTargetError, CharacterError):
                    return []
                ctx = CampaignService(conn).context(interaction.user.id, channel_id)
                inv = ctx.investigator if ctx is not None else \
                    InvestigatorService(conn).active(interaction.user.id, interaction.guild_id)
            # nothing where the rules in force are not Pulp; no part that costs Luck without a Luck scope
            rules = plan.rules if plan.campaign is not None or inv is None else standalone_profile(inv.ruleset)
            found = []
            if inv is not None and rules.ruleset == PULP:
                # A participant can spend Luck only in their campaign.
                can_pay = luck_scope(plan, inv) != "none" and (plan.context is not None
                                                                or playing_campaign(conn, inv.id) is None)
                found = (declare_choices(inv.talents, plan.target.kind, plan.target.key, plan.target.alias,
                                         can_pay=can_pay) if plan.target.investigator is not None
                         else declare_choices(inv.talents, can_pay=can_pay))
                also = (also or "").strip()
                if also and plan.target.investigator is not None:
                    try:
                        second = plan_check(conn, interaction.user.id, interaction.guild_id, channel_id, also, pending=[])
                    except (CheckTargetError, CharacterError):
                        return []
                    found = list(combined_choices(inv.talents, plan.target, second.target, can_pay))
                found = settle_choices(found, plan, net, asked_difficulty)
                if also:
                    found = [c for c in found if c.keeper or c.effect == "bonus_die"]
        cur = (current or "").strip().lower()
        out: List[app_commands.Choice[str]] = []
        for c in found:
            name = declare_choice_label(c, lang)
            if not cur or cur in name.lower() or cur in c.value:
                out.append(app_commands.Choice(name=name[:100], value=c.value[:100]))
        return out[:limit]

    def read_subjects(it, subject, also):
        if any(s and (" / " in s or s.strip().endswith((")", "]")) or s.strip()[-1:].isdigit() or len(s) >= 100)
               and not s.isdigit() for s in (subject, also)):
            channel = getattr(it, "channel_id", None)
            with get_conn(bot.db_path) as tx:
                lang = replies.language(tx, it)
                ctx = CampaignService(tx).context(it.user.id, channel)
                inv = ctx.investigator if ctx else InvestigatorService(tx).active(it.user.id, it.guild_id)
                ruleset = check_ruleset(tx, it.user.id, it.guild_id, channel)
                subject = subject_value(tx, lang, subject, inv, ruleset, numeric=True)
                also = subject_value(tx, lang, also, inv, ruleset)
        return subject, also

    def read_options(it, subject, also, weapon, declare, net, difficulty):
        from types import SimpleNamespace
        subject, also = read_subjects(it, subject, also)
        if weapon and not (weapon.startswith(P.LIST_PREFIX) or
                           (weapon.startswith(P.SHEET_PREFIX) and weapon[len(P.SHEET_PREFIX):].isdigit())):
            weapon = _weapon_choices(it, "", subject=subject, read=weapon)
        if declare:
            ns = SimpleNamespace(target_or_skill=subject, also=also, bonus_penalty=net, difficulty=difficulty)
            declare = value_for(declare, _declarations(it, "", ns, limit=None))
        return subject, also, weapon, declare

    check.extras["read_options"] = read_options
