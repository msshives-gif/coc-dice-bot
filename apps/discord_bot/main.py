from __future__ import annotations

import logging
from io import BytesIO
from typing import List, Optional

from apps.discord_bot import announcer
import discord
from discord import app_commands
from discord.ext import commands

from apps.discord_bot.campaign_cog import CampaignCog, KeeperCog
from apps.discord_bot.characters_cog import CharacterCog
from apps.discord_bot.pulp_cog import PulpCog
from apps.discord_bot.views import reply_error
from cocbot.bug_reports import TEXT_LIMIT, issue_link, report
from cocbot.characters.check_target import (
    NUMERIC_MAX,
    NUMERIC_MIN,
    STAT_LABELS,
    CheckTarget,
    CheckTargetError,
)
from cocbot.campaigns.checks import CheckPlan, plan_check, refuse_hidden_roll
from apps.discord_bot.roll_views import CheckArgs, detail_embed, keeper_request, recent_embed, roll_embed, roll_view, \
    run_check
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import CharacterError, InvestigatorService
from cocbot.config import kit_bot_id, settings
from cocbot.db.connection import get_conn
from cocbot.db.bootstrap import bootstrap
from cocbot.db.repo_skill_defs import search_skills
from cocbot.i18n import render
from cocbot.mechanics.checks import RAW_RULES
from cocbot.mechanics.dice import MAX_BONUS_PENALTY_DICE
from cocbot.ui.check_embed_old import CheckEmbedInput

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


class CocBot(commands.Bot):
    def __init__(self, db_path: Optional[str] = None) -> None:
        intents = discord.Intents.default()
        # no message the bot sends notifies anyone (none relies on it; names chosen by users, such as a
        # hero named "@everyone", are shown as text only)
        super().__init__(tree_cls=announcer.Tree, command_prefix=commands.when_mentioned, intents=intents,
                         activity=discord.Game(render("kit_activity")) if kit_bot_id() is not None else None,
                         allowed_mentions=discord.AllowedMentions.none())
        self.db_path = str(db_path or settings.DB_PATH)
        self.b16b_started_at = discord.utils.utcnow()     # posts made before this are a restart's

    def dispatch(self, event_name: str, /, *args, **kwargs) -> None:
        # a press no live view answers is told so (apps/discord_bot/dead_buttons.py); checked here, in
        # the same synchronous call in which discord.py handed the press to its view store
        if event_name == "interaction" and args:
            from apps.discord_bot.dead_buttons import catch
            catch(self, args[0])
        super().dispatch(event_name, *args, **kwargs)

    async def setup_hook(self) -> None:
        # login() has set self.user. The gateway is still closed, and sync would affect the logged-in app.
        expected = kit_bot_id()          # blank counts as unset: a stray line must not stop the live service
        if expected is not None:
            if self.user is None or str(self.user.id) != expected:
                if self.user and expected.isascii() and expected.isdecimal() and len(expected) <= 20:
                    log.error(render("kit_mismatch", actual=self.user.id, expected=expected))
                else:
                    log.error(render("kit_id"))
                await self.close()
                return
            log.info(render("kit_start", path=self.db_path))

        # Schema is always brought up to date before any command can run.
        with get_conn(self.db_path) as conn:
            applied = bootstrap(conn, log=log.info)
        log.info("Database ready at %s (%d migration(s) applied)", self.db_path, len(applied))
        log.info(issue_link(settings.ISSUES_URL)[1])

        await self.add_cog(CharacterCog(self, self.db_path))
        await self.add_cog(CampaignCog(self, self.db_path))
        await self.add_cog(KeeperCog(self, self.db_path))
        await self.add_cog(PulpCog(self, self.db_path))
        register_commands(self)

        # Commands are registered globally, so they show in every server the bot is invited to. A server named in
        # DISCORD_GUILD_ID used to hold its own copies (the only ones there were): they are cleared, or that server
        # would list every command twice. A failure to clear is logged and does not stop the start.
        uploaded = False
        try:
            await self.tree.sync()
            uploaded = True
            log.info("Synced commands globally")
        except Exception as e:     # noqa: BLE001 - a refusal, a timeout, a dropped connection: none may stop the start
            # Discord refused the upload (2026-12-19: a description one character too long kept the bot down). It keeps
            # the last set it accepted, so the bot starts and answers the commands Discord still lists; fix and restart.
            log.error("Discord REFUSED the command upload; the bot runs on with the commands of the last upload: %s", e)
        if uploaded and settings.DISCORD_GUILD_ID:     # never clear a server's own copies when the global set is not up
            guild = discord.Object(id=int(settings.DISCORD_GUILD_ID))
            try:
                self.tree.clear_commands(guild=guild)
                await self.tree.sync(guild=guild)
                log.info("Cleared the old per-server copies in guild %s", settings.DISCORD_GUILD_ID)
            except Exception as e:     # noqa: BLE001 - a refusal, a timeout, a dropped connection: none may stop the start
                log.warning("Could not clear the per-server copies in guild %s: %s", settings.DISCORD_GUILD_ID, e)

    async def on_ready(self) -> None:
        from cocbot.campaigns.questions import expire
        with get_conn(self.db_path) as conn, conn:
            expire(conn)
        await announcer.sweep(self.db_path, bot=self)
        log.info("Logged in as %s (id=%s)", self.user, self.user.id if self.user else "?")


def build_check_input(
    target: CheckTarget, user_display_name: str, roll: int, bonus_penalty: int, bp_candidates,
    plan: Optional[CheckPlan] = None,
) -> CheckEmbedInput:
    label = target.label if not target.detail else f"{target.label} ({target.detail})"
    actor = user_display_name
    if target.investigator is not None:
        actor = f"{target.investigator.name} · {user_display_name}"
    return CheckEmbedInput(
        actor_name=actor,
        skill_name_display=label,
        skill_value=target.value,
        rolled=roll,
        bp_dice=abs(bonus_penalty),
        bp_mode="bonus" if bonus_penalty > 0 else "penalty" if bonus_penalty < 0 else None,
        bp_candidates=bp_candidates,
        base_value=target.base_value if target.detail == "trained" else None,
        rules=plan.rules.to_check_rules() if plan is not None else RAW_RULES,
        context_note=plan.note if plan is not None else None,
    )


def specialization_title(conn, plan: CheckPlan, lang: str) -> CheckPlan:
    """A specialization's check is titled with its name in the viewer's language, whatever language it
    was typed in (cocbot.specializations.spec_name)."""
    import dataclasses
    from cocbot.specializations import names_for
    key = plan.target.key
    name = names_for(conn, [key], lang, investigator=plan.target.investigator).get(key) if key else None
    if name is None:
        return plan
    return dataclasses.replace(plan, target=dataclasses.replace(plan.target, label=name))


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


def roll_terms(db_path: str, interaction, expr: str) -> str:
    """/roll's line (each term's dice, then the total), or its refusal starting with "❌ ". `db` is the
    damage bonus of the investigator /check would use here."""
    from cocbot.campaigns.checks import roller_investigator
    from cocbot.i18n import render
    from cocbot.preferences import get_language
    from cocbot.rolls import expression
    channel_id = getattr(interaction, "channel_id", None)
    with get_conn(db_path) as conn:
        lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
        try:
            terms = expression.parse(expr)
        except expression.ExpressionError as e:
            return f"❌ {render(e.msg.code, lang, **e.msg.params)}"
        bonus = None
        if expression.needs_damage_bonus(terms):
            inv = roller_investigator(conn, interaction.user.id, interaction.guild_id, channel_id)
            if inv is None:
                return f"❌ {render('rd_no_investigator', lang)}"
            bonus = expression.damage_bonus_of(inv)
            if bonus is None:
                return f"❌ {render('rd_no_str_siz', lang, name=inv.name)}"
    rolled, total = expression.roll(terms, bonus, lang)
    return expression.line(expr, rolled, total, lang)


def subject_choices(conn, lang: str, current: str, inv, ruleset: str,
                    stat_names: bool = False, *, modern_game: Optional[bool] = None) -> List[app_commands.Choice[str]]:
    """/check's target_or_skill choices: ``inv``'s skills by value and its characteristics, then the other skills of
    ``ruleset`` that match. `/keeper party` offers the same list with no investigator (``inv`` None) and
    ``stat_names``: the characteristics, Luck and Sanity by name, without values. For party suggestions
    ``modern_game`` comes from the channel. For an investigator, their campaigns decide instead."""
    from cocbot.i18n import skill_names_by_lang
    from cocbot.occupations.service import all_skill_keys
    choices: List[app_commands.Choice[str]] = []
    offered = set(all_skill_keys(conn, ruleset))
    if inv is not None or modern_game is False:   # /keeper party uses the channel's switch without an investigator
        from cocbot.campaigns import modern
        offered -= modern.hidden(conn, inv, ruleset)
    cur = current.strip().lower()
    if inv is not None:
        by = skill_names_by_lang(conn)
        from cocbot.occupations.service import skill_bases
        from cocbot.specializations import held
        values = dict(inv.skills)
        spec_only = [k for k in held(conn, inv.id) if k not in values]   # picked, at its base
        if spec_only:
            bases = skill_bases(conn, inv)
            values.update({k: bases[k] for k in spec_only if bases.get(k) is not None})
        for key, value in sorted(values.items(), key=lambda kv: -kv[1]):
            en = by["en"].get(key, key)
            zh = by["zh"].get(key) or en
            label = en if lang == "en" or zh == en else zh if lang == "zh" else f"{en} / {zh}"
            if not cur or cur in en.lower() or cur in zh.lower() or cur in key:
                choices.append(app_commands.Choice(name=f"{label} {value} ({inv.name})"[:100], value=key))
    if inv is not None or stat_names:
        for stat, (en, zh) in STAT_LABELS.items():
            value = inv.stat(stat) if inv is not None else None
            if (value is not None or inv is None) and (not cur or cur in en.lower() or cur in zh):
                shown = en if lang == "en" else zh if lang == "zh" else f"{en} / {zh}"
                choices.append(app_commands.Choice(name=shown if value is None else f"{shown} {value}", value=en))
    seen = {c.value for c in choices}
    if inv is not None:                  # the hero's own specializations; nobody else's
        from cocbot.specializations import held
        offered.update(held(conn, inv.id))
    for key, label in search_skills(conn, current, 25 + len(seen), lang, only=offered):
        if key not in seen:
            choices.append(app_commands.Choice(name=label[:100], value=key))
    return choices[:25]


def register_commands(bot: CocBot) -> None:
    from cocbot.i18n import render
    tree = bot.tree

    # No sheet edits. Even checking for pending announcements could block again after a busy refusal.
    @tree.command(name="report", description=render("rep_command"), announce=False)
    @app_commands.describe(text=render("rep_text", limit=TEXT_LIMIT), roll=render("rep_roll"))
    async def report_bug(interaction: discord.Interaction, text: app_commands.Range[str, 1, TEXT_LIMIT],
                         roll: Optional[int] = None) -> None:
        with get_conn(bot.db_path) as conn:
            reply = report(conn, interaction.user.id, interaction.guild_id, interaction.channel_id,
                           getattr(interaction, "locale", None), text, roll)
        if reply.body:
            try:
                file = discord.File(BytesIO(reply.body.encode("utf-8")), filename=reply.filename)
                await interaction.response.send_message(reply.text, file=file, ephemeral=True, suppress_embeds=True)
                return
            except Exception:
                # Do not save twice or ask for an attachment that never arrived.
                if interaction.response.is_done():
                    await interaction.followup.send(reply.fallback, ephemeral=True, suppress_embeds=True)
                    return
        await interaction.response.send_message(reply.fallback or reply.text, ephemeral=True, suppress_embeds=True)

    @tree.command(name="roll", description="Roll dice like d20, 2d6+1, 1d3+1d4, 1d8+db.")
    @app_commands.describe(expr="Dice expression (e.g., d20, 2d6+1, 1d10+1d6, 1d8+db for your damage bonus)",
                           hidden="Only you see the result (a campaign's players cannot use it in the campaign's channels)")
    async def roll(interaction: discord.Interaction, expr: str, hidden: bool = False) -> None:
        if hidden:      # refused as /check hidden:true is (before the expression is read; nothing rolled)
            from apps.discord_bot.views import Ctx
            from cocbot.preferences import get_language
            lang, channel_id = "en", getattr(interaction, "channel_id", None)
            try:
                with get_conn(bot.db_path) as conn:
                    lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
                    refuse_hidden_roll(conn, interaction.user.id, interaction.guild_id, channel_id)
            except CharacterError as e:
                await reply_error(interaction, e, Ctx(bot.db_path, interaction.user.id, interaction.guild_id, lang,
                                                      channel_id))
                return
        text = roll_terms(bot.db_path, interaction, expr)      # every expression, term by term
        if text.startswith("❌ "):
            await interaction.response.send_message(text, ephemeral=True)
            return
        await interaction.response.send_message(text, **({"ephemeral": True} if hidden else {}))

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
        also="Combined roll: a second skill or characteristic of yours the same one roll is compared with",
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
        from cocbot.i18n import render
        from cocbot.preferences import get_language
        args = CheckArgs(target_or_skill, bonus_penalty, difficulty.value if difficulty else "regular", talents, hidden,
                         declare, range.value if range else None, int(bullets or 0), int(shots or 0),
                         (weapon or "").strip() or None, also=(also or "").strip() or None,
                         need=need.value if need else "both", targets=targets if targets is not None else 1,
                         yards=yards or 0, volley=volley)
        with get_conn(bot.db_path) as conn:
            lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
        if (not bullets and any(x is not None for x in (targets, yards, volley))) or (yards and args.targets < 2):
            await interaction.response.send_message(render("fx18a_options", lang), ephemeral=True)
            return
        if abs(bonus_penalty) > MAX_BONUS_PENALTY_DICE:
            await interaction.response.send_message(render("fx18w_dice", lang), ephemeral=True)
            return
        if dual:                                # dual wielding (Pulp Cthulhu p. 71)
            from cocbot.combat_dual import with_args
            refused = with_args(args, bullets=bool(bullets))
            if refused is not None:
                await interaction.response.send_message(f"❌ {render(refused, lang)}", ephemeral=True)
                return
            import dataclasses
            args = dataclasses.replace(args, dual=True, bonus_penalty=args.bonus_penalty - 1)
        if args.also:                           # a combined roll is no attack or opposed roll
            from cocbot.rolls.combined import not_with
            with_ = not_with(opposed=opposed, bullets=bullets, shots=bool(shots and shots > 1), range=range,
                             weapon=args.weapon)
            if with_ is not None:
                await interaction.response.send_message(f"❌ {render('b16r_not_with', lang, option=with_)}",
                                                        ephemeral=True)
                return
        elif need is not None:                  # need: alone asks for nothing; said, not ignored
            await interaction.response.send_message(f"❌ {render('b16r_need_alone', lang)}", ephemeral=True)
            return
        if shots and shots > 1 and (bullets or opposed):     # several shots are neither
            await interaction.response.send_message(f"❌ {render('sw_d_shots_not_with', lang)}", ephemeral=True)
            return
        if (range or bullets) and opposed:      # a range or bullets go with an attack, not an opposed roll
            # a Throw's extended distance is one penalty die, typed by hand here (K p. 77)
            why = "fx16t_not_opposed_range" if range and range.value in ("long", "very_long") and not bullets \
                else "cb_not_opposed"
            await interaction.response.send_message(f"❌ {render(why, lang)}", ephemeral=True)
            return
        from apps.discord_bot.weapon_pick_views import picking      # the weapon before the dice

        async def go(interaction, args) -> None:
            if shots and shots > 1:             # several shots in a round, one post as automatic fire
                from apps.discord_bot.combat_views import several_shots
                await several_shots(bot.db_path, interaction, args, lang)
                return
            if bullets:                         # automatic fire, its volleys and one summary
                from apps.discord_bot.combat_views import auto_fire
                await auto_fire(bot.db_path, interaction, args, lang)
                return
            if opposed:                         # the first side of an opposed roll
                from apps.discord_bot.opposed_views import start_opposed
                await start_opposed(bot.db_path, interaction, args)
                return
            await plain_check(interaction, args)
        await picking(bot.db_path, interaction, args, lang, go)

    async def plain_check(interaction, args, stored=None, question=None) -> None:
        """stored: called with the roll once it is written, before any Discord call (a party prompt counts
        it and enters its Sanity loss there)."""
        from apps.discord_bot.views import Ctx
        from cocbot.i18n import render
        from cocbot.preferences import get_language
        from cocbot.pulp.roll_talents import RollStored
        lang = "en"
        channel_id = getattr(interaction, "channel_id", None)
        try:
            with get_conn(bot.db_path) as conn:
                lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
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
            from cocbot.i18n import localize
            await interaction.response.send_message(f"❌ {localize(e.args[0] if e.args else e, lang)}", ephemeral=True)
            return
        except CharacterError as e:
            from apps.discord_bot.ammo_views import empty_reply      # an empty gun offers Reload
            if await empty_reply(bot.db_path, interaction, e, lang):
                return
            # every refusal of the declare option follows the viewer's language, as the apply refusals do
            await reply_error(interaction, e, Ctx(bot.db_path, interaction.user.id, interaction.guild_id, lang,
                                                  getattr(interaction, "channel_id", None)))
            return
        except RollStored:                      # the roll is stored; reading it back failed
            log.exception("/check: the roll is stored, but reading it back failed")
            await interaction.response.send_message(f"⚠️ {render('kv_roll_stored', lang)}", ephemeral=True)
            return
        if out.ask is not None:
            # a Keeper picks the declared part's effect first; the request is public, nothing is rolled
            text, request = keeper_request(bot.db_path, plan, out.ask, args, roller=interaction.user.id,
                                           display_name=interaction.user.display_name, lang=lang,
                                           guild_id=interaction.guild_id, channel_id=channel_id,
                                           request_id=getattr(interaction, "id", None))
            await interaction.response.send_message(text, view=request)
            request.sent()                      # its window counts from the posting
            return
        roll = out.roll
        if stored is not None and not question:
            stored(roll)

        from apps.discord_bot.wound_views import after_check
        from apps.discord_bot.roll_views import difficulty_dropped_line
        judged_now = out.wound
        embed = roll_embed(bot.db_path, roll, interaction.user.display_name, lang,
                           extra_lines=difficulty_dropped_line(args, roll, lang))
        kwargs = {"embed": embed}
        view = roll_view(bot.db_path, roll, interaction.user.display_name, lang)
        if view is not None:
            kwargs["view"] = view
        if roll.private:
            kwargs["ephemeral"] = True
        from apps.discord_bot.pulp_next import hold         # its buttons are removed from it when their time is up
        changes = announcer.Receipt()
        if not roll.private:
            changes.attach(embed)
        hold(view, await interaction.response.send_message(**kwargs))
        if not roll.private:
            changes.claim(attack=f"roll:{roll.id}")
        await after_check(bot.db_path, interaction, roll, lang, judged_now)
        from apps.discord_bot.pulp_next import after_read       # one follow-up
        await after_read(bot.db_path, interaction, roll, lang)
        from apps.discord_bot.pulp_next import after_augment     # an augmented use's Sanity
        await after_augment(bot.db_path, interaction, roll, lang)

    check.extras["plain_check"] = plain_check      # a party prompt's roll (party_views.PromptView)

    @tree.command(name="rolls", description="Your recent checks (private)")
    @app_commands.describe(roll="Show one roll in detail (its number, e.g. 12)")
    async def rolls(interaction: discord.Interaction, roll: Optional[app_commands.Range[int, 1]] = None) -> None:
        from cocbot.preferences import get_language
        with get_conn(bot.db_path) as conn:
            lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
        view = line = None
        if roll is not None:            # a stored attack's Roll damage, attached again
            from apps.discord_bot.dead_buttons import damage_again
            view, line = damage_again(bot.db_path, interaction.user.id, roll, getattr(interaction, "channel_id", None),
                                      interaction.user.display_name, lang)
        try:
            embed = (recent_embed(bot.db_path, interaction.user.id, lang) if roll is None
                     else detail_embed(bot.db_path, interaction.user.id, roll, lang,
                                       show_luck=bool(getattr(view, "luck_button", None))))
        except CharacterError as e:
            if view is None and line is None:
                from apps.discord_bot.combat_views import finished_damage
                receipt = finished_damage(bot.db_path, interaction.user.id, getattr(interaction, "channel_id", None),
                                          lang, roll=roll)
                if receipt:
                    from apps.discord_bot.sanity_day_views import send_parts
                    await send_parts(interaction.response.send_message, interaction.followup.send, receipt, None,
                                     ephemeral=True)
                    return
                await reply_error(interaction, e)
                return
            from cocbot.i18n import render
            from cocbot.campaigns.service import CampaignService, KEEPER_ROLES
            embed = None
            with get_conn(bot.db_path) as conn:
                subject = conn.execute("SELECT campaign_id FROM rolls WHERE roll_id=?", (roll,)).fetchone()
                keeper = (subject and subject[0] and
                          CampaignService(conn).role_of(subject[0], interaction.user.id) in KEEPER_ROLES)
            code = "fx16a_rolls_keeper" if keeper else "con1c_on_roll"
            line = "\n".join(x for x in (render(code, lang, id=roll), line) if x)
        kwargs = {"embed": embed, "ephemeral": True} if embed is not None else {"ephemeral": True}
        if view is not None:
            kwargs["view"] = view
        if line is not None:
            kwargs["content"] = line
        await interaction.response.send_message(**kwargs)

    @check.autocomplete("weapon")
    async def weapon_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
        """The roller's sheet weapons for the skill typed (all of them when it cannot be read), then
        the weapons list (a search of what is typed, else the weapons for the skill)."""
        try:                                    # an autocomplete that fails offers nothing, never raises
            return _weapon_choices(interaction, current)
        except Exception:                       # noqa: BLE001 - the box shows no choices; typing the weapon still works
            log.warning("/check weapon autocomplete failed", exc_info=True)
            return []

    def _weapon_choices(interaction, current: str) -> List[app_commands.Choice[str]]:
        from cocbot import combat_pick as P
        from cocbot import weapon_list as WL
        from cocbot.campaigns.checks import plan_check
        from cocbot.characters.sheet_rest import load_weapons
        from cocbot.i18n import render
        from cocbot.preferences import get_language
        cur = (current or "").strip()
        out: List[app_commands.Choice[str]] = []
        with get_conn(bot.db_path) as conn:
            lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
            skill, inv, ruleset = None, None, None
            modern = False
            raw = str(getattr(getattr(interaction, "namespace", None), "target_or_skill", "") or "")
            try:
                plan = plan_check(conn, interaction.user.id, interaction.guild_id,
                                  getattr(interaction, "channel_id", None), raw)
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
                    if (skill is None or w.skill_key == skill) and (not low or low in w.name.casefold()):
                        out.append(app_commands.Choice(name=f"🎒 {w.name}"[:100], value=f"{P.SHEET_PREFIX}{w.id}"))
                if skill == P.UNARMED_SKILL and (not low or low in render("b15w_opt_unarmed", lang).casefold()):
                    out.append(app_commands.Choice(name=render("b15w_opt_unarmed", lang)[:100], value=P.UNARMED))
            found = WL.search(cur) if cur else (P.list_for_skill(skill, ruleset) if skill else WL.weapons())
            for e in WL.available(found, modern, ruleset):
                if len(out) >= 25:
                    break
                name = e["zh"] if lang == "zh" else e["en"]
                out.append(app_commands.Choice(name=f"📜 {name}"[:100], value=f"{P.LIST_PREFIX}{e['id']}"[:100]))
        return out[:25]

    @check.autocomplete("also")
    async def also_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
        """The same subjects as target_or_skill, without a plain number."""
        if current.strip().isdigit():
            return []
        return await check_autocomplete(interaction, current)

    @check.autocomplete("target_or_skill")
    async def check_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
        if current.strip().isdigit():
            return [app_commands.Choice(name=f"Target {current.strip()}"[:100], value=current.strip()[:100])]
        from cocbot.campaigns.checks import check_ruleset
        from cocbot.preferences import get_language
        with get_conn(bot.db_path) as conn:
            lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
            channel_id = getattr(interaction, "channel_id", None)
            ctx = CampaignService(conn).context(interaction.user.id, channel_id)
            inv = ctx.investigator if ctx is not None else \
                InvestigatorService(conn).active(interaction.user.id, interaction.guild_id)
            # the ruleset /check resolves names under here; Pulp-only skills only where Pulp is in force
            return subject_choices(conn, lang, current, inv,
                                   check_ruleset(conn, interaction.user.id, interaction.guild_id, channel_id))

    @check.autocomplete("declare")
    async def declare_autocomplete(interaction: discord.Interaction, current: str) -> List[app_commands.Choice[str]]:
        """The hero's held talent parts that can act on a roll, for the subject typed when it resolves
        (every such part when it does not); declare-only parts and free ones."""
        from cocbot.preferences import get_language
        from cocbot.pulp.roll_talents import declare_choices, settle_choices
        from cocbot.campaigns.rules import standalone_profile
        from cocbot.rolls.service import luck_scope
        from cocbot.rulesets import PULP
        from cocbot.ui.pulp_text import declare_choice_label
        ns = getattr(interaction, "namespace", None)
        typed = str(getattr(ns, "target_or_skill", None) or "").strip()
        channel_id = getattr(interaction, "channel_id", None)
        # the other options as filled in so far (who settles a two-effect part depends on them)
        net, asked_difficulty = _asked(ns)
        with get_conn(bot.db_path) as conn:
            lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
            plan = None
            if typed:
                try:
                    plan = plan_check(conn, interaction.user.id, interaction.guild_id, channel_id, typed)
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
                from cocbot.characters.service import playing_campaign      # its Luck only in its campaign
                can_pay = luck_scope(plan, inv) != "none" and (plan.context is not None
                                                                or playing_campaign(conn, inv.id) is None)
                found = (declare_choices(inv.talents, plan.target.kind, plan.target.key, plan.target.alias,
                                         can_pay=can_pay) if plan.target.investigator is not None
                         else declare_choices(inv.talents, can_pay=can_pay))
                also = str(getattr(ns, "also", None) or "").strip()
                if also and plan.target.investigator is not None:
                    from cocbot.pulp.roll_talents import combined_choices
                    try:
                        second = plan_check(conn, interaction.user.id, interaction.guild_id, channel_id, also)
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
        return out[:25]

    @tree.command(name="language", description="Display language for creation steps and skill lists")
    @app_commands.describe(language="English, Chinese, or both")
    @app_commands.choices(language=[
        app_commands.Choice(name="English", value="en"),
        app_commands.Choice(name="Chinese (Simplified)", value="zh"),
        app_commands.Choice(name="Bilingual (English + Chinese)", value="both"),
    ])
    async def language(interaction: discord.Interaction,
                       language: Optional[app_commands.Choice[str]] = None) -> None:
        from cocbot.i18n import LANG_NAMES, render
        from cocbot.preferences import get_language, set_language
        with get_conn(bot.db_path) as conn:
            if language is None:
                lang = get_language(conn, interaction.user.id, getattr(interaction, "locale", None))
                text = render("lang_current", lang, name=LANG_NAMES[lang])
            else:
                lang = set_language(conn, interaction.user.id, language.value)
                text = render("lang_set", lang, name=LANG_NAMES[lang])
        await interaction.response.send_message(text, ephemeral=True)

    @tree.error
    async def on_app_command_error(interaction: discord.Interaction, error: app_commands.AppCommandError) -> None:
        # Single error funnel for every command (including the /character group):
        # user-facing CharacterErrors are shown as-is, anything else is logged.
        await reply_error(interaction, getattr(error, "original", error))

    from apps.discord_bot.adjust_commands import register_adjust
    register_adjust(bot)        # /adjust


def check_default_ruleset() -> None:
    """Start-up check: an unknown COC_DEFAULT_RULESET would make every new investigator fail later."""
    from cocbot.rulesets import ENV_DEFAULT, default_ruleset
    try:
        default_ruleset()
    except ValueError:
        raise SystemExit(f"{ENV_DEFAULT} has an unknown value. Set it to coc7e (standard Call of Cthulhu 7e) "
                         f"or pulp (Pulp Cthulhu), or leave it unset for coc7e.") from None


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    check_default_ruleset()
    if not settings.DISCORD_TOKEN:
        raise SystemExit("DISCORD_TOKEN is missing. Copy .env.example to .env and set it.")
    CocBot().run(settings.DISCORD_TOKEN, log_handler=None)


if __name__ == "__main__":
    main()
