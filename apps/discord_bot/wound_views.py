"""Lane S3: standard 7e wounds and healing at the table (cocbot.pulp.states, cocbot.campaigns.wounds; Keeper Rulebook
pp. 119-121; docs/CAMPAIGNS.md "Conditions the bot sets").

* A Major Wound above 0 hit points: "Roll CON" for that player (an ordinary CON check; a failure sets Unconscious).
* A stabilised investigator: "Roll CON (hourly)" for that player; a success holds for the hour and posts the button
  again, a failure takes the hit point away and they are dying again (the dying buttons follow).
* /keeper day's post: the Keeper's "A day's rest" (cocbot.campaigns.wounds.day_rest), once per game day.
* /keeper recovery: one post listing each investigator with a Major Wound, "Roll recovery" for each (its player or a
  Keeper), which asks for the dice in one select and makes the week's CON roll.

Presentation only: the rules and the writes are in cocbot.pulp.states and cocbot.campaigns.wounds.
"""
from __future__ import annotations

import logging
from typing import List, Optional

import discord

from apps.discord_bot.pulp_next import _OnceView, _say, hold, post_check_roll, post_followup, write_states
from apps.discord_bot.views import PANEL_TIMEOUT, Ctx, reply_error
from cocbot.campaigns import wounds as WD
from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, render
from cocbot.pulp import states as S
from cocbot.pulp import states_std as S7
from cocbot.ui.keeper_text import mention

log = logging.getLogger(__name__)


def _ctx_for(db_path: str, user_id: object, lang: str) -> Ctx:
    return Ctx(db_path=db_path, owner_id=int(user_id), guild_id=None, lang=lang)


def _held(db_path: str, campaign_id: int, investigator_id: int):
    with get_conn(db_path) as conn:
        return S.held(conn, campaign_id, investigator_id)


def std_view(db_path: str, changes, lang: str, key: str):
    """The buttons a 7e change calls for (None: none), for that investigator's player: Roll CON (dying) for one just
    marked dying, Roll CON (hourly) for one just stabilised, Roll CON for a Major Wound that left them conscious above
    0 (pulp_next.dying_view hands every 7e change here)."""
    dying = S.dying_added(changes)
    if dying is not None and dying.user_id:
        return StdDyingView(_ctx_for(db_path, dying.user_id, lang), dying.campaign_id, dying.investigator_id,
                            dying.name, key)
    stab = S7.state_added(changes, S.STABILISED)
    if stab is not None and stab.user_id:
        return StabilisedView(_ctx_for(db_path, stab.user_id, lang), stab.campaign_id, stab.investigator_id,
                              stab.name, key)
    mw = S7.state_added(changes, S.MAJOR_WOUND)
    if mw is None or not mw.user_id:
        return None
    h = _held(db_path, mw.campaign_id, mw.investigator_id)
    if not con_due(h):
        return None
    return MajorConView(_ctx_for(db_path, mw.user_id, lang), mw.campaign_id, mw.investigator_id, mw.name,
                        h[S.MAJOR_WOUND].source)


def con_due(h) -> bool:
    """A Major Wound's CON roll is due: marked, and not already unconscious, dying or dead."""
    return S.MAJOR_WOUND in h and not ({S.UNCONSCIOUS_CON, S.UNCONSCIOUS_ZERO, S.DYING, S.DEAD, S.STABILISED} & set(h))


class MajorConView(_OnceView):
    """A Major Wound above 0: "Roll CON" for that player; a failure marks Unconscious (keyed to the hit). Each press
    reads the states again: no roll once it is no longer due."""

    def __init__(self, ctx: Ctx, campaign_id: int, investigator_id: int, name: str, hit_event: Optional[int]):
        super().__init__(ctx, (investigator_id, name))
        self.campaign_id, self.investigator_id, self.name, self.hit_event = campaign_id, investigator_id, name, hit_event
        self.con_button = self.button("s3_btn_con", "🎲", self._con)

    async def _con(self, interaction: discord.Interaction) -> bool:
        if not con_due(_held(self.ctx.db_path, self.campaign_id, self.investigator_id)):
            await _say(interaction, render("s3_con_not_due", self.ctx.lang, name=self.name))
            return False
        roll = await post_check_roll(interaction, self.ctx.db_path, "CON", self.ctx.lang)
        if roll is None:
            return False
        if roll.met:
            await post_followup(interaction, render("s3_con_holds", self.ctx.lang, name=self.name))
            return True
        from cocbot.ui.pulp_text import state_lines
        changes = write_states(self.ctx.db_path, lambda svc: S.con_failed(svc, self.campaign_id, self.investigator_id,
                                                                          interaction.user.id, self.hit_event))
        text = state_lines(changes, self.ctx.lang).lstrip("\n")
        if text:
            await post_followup(interaction, text)
        return True


async def dying_roll(interaction: discord.Interaction, db_path: str, lang: str, campaign_id: int, investigator_id: int,
                     name: str, key: str, roll) -> None:
    """A dying investigator's CON roll read (the button's or a plain CON check's): a success holds for the round and
    posts the button again; a failure marks Dead in place of Dying."""
    if roll.met:
        nxt = StdDyingView(_ctx_for(db_path, interaction.user.id, lang), campaign_id, investigator_id, name,
                           f"{key}:{roll.id}")
        await post_followup(interaction, render("s1_holds", lang, name=name), nxt)
        return
    write_states(db_path, lambda svc: S.dying_failed(svc, campaign_id, investigator_id, interaction.user.id))
    await post_followup(interaction, render("s1_dies", lang, name=name))


async def hourly_roll(interaction: discord.Interaction, db_path: str, lang: str, campaign_id: int,
                      investigator_id: int, name: str, key: str, roll) -> None:
    """A stabilised investigator's hourly CON roll read (the button's or a plain CON check's)."""
    if roll.met:
        nxt = StabilisedView(_ctx_for(db_path, interaction.user.id, lang), campaign_id, investigator_id, name,
                             f"{key}:{roll.id}")
        await post_followup(interaction, render("s3_hourly_holds", lang, name=name), nxt)
        return
    from cocbot.ui.pulp_text import state_lines
    reason = render("s3_hourly_reason", "en")
    changes, old, new = write_states(db_path, lambda svc: S7.stabilised_failed(svc, campaign_id, investigator_id,
                                                                               interaction.user.id, reason))
    text = render("s3_hourly_fails", lang, name=name, old=old, new=new) + state_lines(changes, lang)
    nxt = (StdDyingView(_ctx_for(db_path, interaction.user.id, lang), campaign_id, investigator_id, name,
                        f"{key}:{roll.id}") if S.dying_added(changes) is not None else None)
    await post_followup(interaction, text, nxt)


class StdDyingView(_OnceView):
    """A dying 7e investigator: "Roll CON (dying)" for that player (no Avoid death: that is Pulp's). Each press reads
    the states again."""

    def __init__(self, ctx: Ctx, campaign_id: int, investigator_id: int, name: str, key: str):
        super().__init__(ctx, (investigator_id, name))
        self.campaign_id, self.investigator_id, self.name, self.key = campaign_id, investigator_id, name, key
        self.con_button = self.button("s1_btn_con_dying", "🩸", self._con)

    async def _con(self, interaction: discord.Interaction) -> bool:
        if S.DYING not in _held(self.ctx.db_path, self.campaign_id, self.investigator_id):
            await _say(interaction, render("s1_not_dying", self.ctx.lang, name=self.name))
            return False
        roll = await post_check_roll(interaction, self.ctx.db_path, "CON", self.ctx.lang)
        if roll is None:
            return False
        await dying_roll(interaction, self.ctx.db_path, self.ctx.lang, self.campaign_id, self.investigator_id,
                         self.name, self.key, roll)
        return True


class StabilisedView(_OnceView):
    """A stabilised investigator: "Roll CON (hourly)" for that player. Each press reads the states again."""

    def __init__(self, ctx: Ctx, campaign_id: int, investigator_id: int, name: str, key: str):
        super().__init__(ctx, (investigator_id, name))
        self.campaign_id, self.investigator_id, self.name, self.key = campaign_id, investigator_id, name, key
        self.con_button = self.button("s3_btn_con_hourly", "🩹", self._con)

    async def _con(self, interaction: discord.Interaction) -> bool:
        if S.STABILISED not in _held(self.ctx.db_path, self.campaign_id, self.investigator_id):
            await _say(interaction, render("s3_not_stabilised", self.ctx.lang, name=self.name))
            return False
        roll = await post_check_roll(interaction, self.ctx.db_path, "CON", self.ctx.lang)
        if roll is None:
            return False
        await hourly_roll(interaction, self.ctx.db_path, self.ctx.lang, self.campaign_id, self.investigator_id,
                          self.name, self.key, roll)
        return True


async def after_check(db_path: str, interaction: discord.Interaction, roll, lang: str) -> None:
    """A plain /check CON (or Constitution) by a 7e participant in its campaign, posted publicly, counts as the CON roll
    its state calls for: the dying roll when Dying, the hourly roll when Stabilised. Anything else: nothing."""
    try:
        if (roll is None or roll.private or roll.campaign_id is None or roll.investigator_id is None
                or roll.rules.ruleset == "pulp" or roll.luck_scope != "campaign"
                or roll.subject_kind != "characteristic" or (roll.subject_key or "").upper() != "CON"):
            return
        h = _held(db_path, roll.campaign_id, roll.investigator_id)
        name = roll.investigator_name or "?"
        if S.DYING in h:
            await dying_roll(interaction, db_path, lang, roll.campaign_id, roll.investigator_id, name,
                             f"chk:{roll.id}", roll)
        elif S.STABILISED in h:
            await hourly_roll(interaction, db_path, lang, roll.campaign_id, roll.investigator_id, name,
                              f"chk:{roll.id}", roll)
    except Exception:                                   # noqa: BLE001 - the roll stands whatever happens here
        log.warning("Could not read a CON check as a wound's roll (roll %s)", getattr(roll, "id", None), exc_info=True)


def heal_how(dice, lang: str) -> str:
    """How much a 7e heal gave, in words: First Aid's 1 hit point, or Medicine's 1D3 die."""
    return render("s3_how_d3", lang, die=dice[0]) if dice else render("s3_how_first_aid", lang)


# --- a day's rest ---------------------------------------------------------------------------------------------

def rest_text(res: WD.RestResult, keeper_id: object, lang: str) -> str:
    from cocbot.ui.pulp_text import state_lines
    lines = [render("s3_rest_head", lang, day=res.day, keeper=mention(keeper_id)),
             render("s3_rest_pulp_note" if res.pulp else "s3_rest_std_note", lang)]
    for r in res.rows:
        lines.append("• " + render(f"s3_rest_row_{r.outcome}", lang, name=r.name, old=r.old, new=r.new, max=r.maximum))
    if not res.rows:
        lines.append(render("s2_day_empty", lang))
    return "\n".join(lines) + state_lines(res.states, lang)


class RestDayView(discord.ui.View):
    """/keeper day's post: "A day's rest", for the campaign's Keepers, once."""

    def __init__(self, db_path: str, lang: str, campaign_id: int, day_event: int):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.lang, self.campaign_id, self.day_event = db_path, lang, campaign_id, day_event
        self.message = None
        self.rest_button = discord.ui.Button(label=label("s3_btn_rest", lang, 80), emoji="🛏️",
                                             style=discord.ButtonStyle.primary, row=0)
        self.rest_button.callback = self._rest  # type: ignore[assignment]
        self.add_item(self.rest_button)

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)

    async def _rest(self, interaction: discord.Interaction) -> None:
        ctx = Ctx(db_path=self.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=self.lang,
                  channel_id=getattr(interaction, "channel_id", None))
        with get_conn(self.db_path) as conn:
            keeper = CampaignService(conn).role_of(self.campaign_id, interaction.user.id) in KEEPER_ROLES
        if not keeper:
            await _say(interaction, f"⚠️ {render('nt_keeper_only', self.lang)}")
            return
        try:
            with get_conn(self.db_path) as conn:
                res = WD.day_rest(conn, interaction.user.id, self.campaign_id, self.day_event)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        from cocbot.ui.pulp_text import split_message
        parts = split_message(rest_text(res, interaction.user.id, self.lang))
        await interaction.response.send_message(parts[0], allowed_mentions=discord.AllowedMentions.none())
        for part in parts[1:]:
            await interaction.followup.send(part, allowed_mentions=discord.AllowedMentions.none())
        self.rest_button.disabled = True
        self.stop()
        message = getattr(interaction, "message", None)
        if message is not None:
            try:
                await message.edit(view=self)
            except discord.HTTPException:
                log.warning("Could not disable A day's rest")


# --- a week's recovery ----------------------------------------------------------------------------------------

def recovery_text(campaign_name: str, keeper_id: object, rows: List[WD.Wounded], pulp: bool, lang: str) -> str:
    lines = [render("s3_rec_head", lang, campaign=campaign_name, keeper=mention(keeper_id))]
    for w in rows:
        lines.append("• " + render("s3_rec_row", lang, name=w.name, user=mention(w.user_id),
                                   hp="—" if w.hp is None else w.hp, max="—" if w.maximum is None else w.maximum))
    if not rows:
        lines.append(render("s3_rec_none_pulp" if pulp else "s3_rec_none", lang))
    else:
        lines.append(render("s3_rec_rules", lang))
    if len(rows) > 25:
        lines.append(render("s3_rec_more", lang, n=len(rows) - 25))
    return "\n".join(lines)


def result_text(res: WD.Recovery, lang: str) -> str:
    from cocbot.ui.pulp_text import state_lines
    dice_ = render(f"s3_rec_dice_{dict((b, k) for k, b in WD.RECOVERY_DICE)[res.bp]}", lang)
    if res.candidates:
        dice_ += f" ({', '.join(f'{c:02d}' for c in res.candidates)})"
    head = render("s3_rec_roll", lang, name=res.name, roll=f"{res.roll:02d}", con=res.con, dice=dice_,
                  level=render(f"lvl_{res.level.name}", lang))
    lines = [head]
    if res.fumble:
        lines.append(render("s3_rec_fumble", lang, name=res.name))
    elif not res.success:
        lines.append(render("s3_rec_fail", lang, name=res.name))
    else:
        code = "s3_rec_extreme" if res.extreme else "s3_rec_success"
        lines.append(render(code, lang, name=res.name, dice=" + ".join(str(d) for d in res.dice),
                            gain=sum(res.dice), old=res.old, new=res.new, max=res.maximum))
    return "\n".join(lines) + state_lines(res.states, lang)


class RecoveryDiceView(discord.ui.View):
    """The dice of one week's roll (private to the presser): one select."""

    def __init__(self, parent: "RecoveryView", investigator_id: int, owner_id: int):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.parent, self.investigator_id, self.owner_id = parent, investigator_id, owner_id
        lang = parent.lang
        options = [discord.SelectOption(label=label(f"s3_rec_dice_{k}", lang, 100),
                                        description=label(f"s3_rec_dice_{k}_why", lang, 100), value=k)
                   for k, _ in WD.RECOVERY_DICE]
        self.select = discord.ui.Select(placeholder=label("s3_rec_pick", lang, 150), options=options, row=0)
        self.select.callback = self._picked  # type: ignore[assignment]
        self.add_item(self.select)

    async def _picked(self, interaction: discord.Interaction) -> None:
        values = getattr(self.select, "values", None) or []
        if not values:
            return
        bp = dict(WD.RECOVERY_DICE)[values[0]]
        p = self.parent
        ctx = Ctx(db_path=p.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=p.lang,
                  channel_id=getattr(interaction, "channel_id", None))
        try:
            with get_conn(p.db_path) as conn:
                res = WD.roll_recovery(conn, interaction.user.id, p.campaign_id, p.post_event, self.investigator_id,
                                       bp)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        self.stop()
        await interaction.response.edit_message(content=render("pp_posted", p.lang), view=None)
        try:
            await interaction.followup.send(result_text(res, p.lang)[:2000],
                                            allowed_mentions=discord.AllowedMentions.none())
        except discord.HTTPException:
            log.warning("Could not post a recovery roll")
        await p.spent(self.investigator_id)


class RecoveryView(discord.ui.View):
    """/keeper recovery's post: "Roll recovery: <name>" per investigator with a Major Wound (at most 25)."""

    def __init__(self, db_path: str, lang: str, campaign_id: int, post_event: int, rows: List[WD.Wounded]):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.lang, self.campaign_id, self.post_event = db_path, lang, campaign_id, post_event
        self.message = None
        self.buttons = {}
        for n, w in enumerate(rows[:25]):
            b = discord.ui.Button(label=label("s3_btn_rec", lang, 80, name=w.name), emoji="🩹",
                                  style=discord.ButtonStyle.primary, row=n // 5)
            b.callback = self._press(w)  # type: ignore[assignment]
            self.buttons[w.investigator_id] = b
            self.add_item(b)

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)

    def _press(self, w: WD.Wounded):
        async def cb(interaction: discord.Interaction) -> None:
            ctx = Ctx(db_path=self.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id,
                      lang=self.lang, channel_id=getattr(interaction, "channel_id", None))
            if self.message is None and getattr(interaction, "message", None) is not None:
                self.message = interaction.message
            try:
                with get_conn(self.db_path) as conn:
                    WD.check_recovery(conn, interaction.user.id, self.campaign_id, self.post_event, w.investigator_id)
            except CharacterError as e:
                await reply_error(interaction, e, ctx)
                return
            await interaction.response.send_message(render("s3_rec_ask", self.lang, name=w.name), ephemeral=True,
                                                    view=RecoveryDiceView(self, w.investigator_id,
                                                                          interaction.user.id))
        return cb

    async def spent(self, investigator_id: int) -> None:
        b = self.buttons.get(investigator_id)
        if b is None:
            return
        b.disabled = True
        if self.message is not None:
            try:
                await self.message.edit(view=self)
            except discord.HTTPException:
                log.warning("Could not disable a Roll recovery button")


async def recovery_command(db_path: str, interaction: discord.Interaction) -> None:
    """/keeper recovery: in a campaign channel, a Keeper posts the week's recovery rolls there."""
    from apps.discord_bot.campaign_cog import _ctx
    ctx = _ctx(db_path, interaction)
    channel = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as conn:
            camp = CampaignService(conn).campaign_for_channel(channel)
            if camp is None:
                await interaction.response.send_message(render("s3_rec_need_channel", ctx.lang), ephemeral=True)
                return
            ev, rows, pulp = WD.post_recovery(conn, interaction.user.id, camp.id)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    text = recovery_text(camp.name, interaction.user.id, rows, pulp, ctx.lang)
    view = RecoveryView(db_path, ctx.lang, camp.id, ev, rows) if rows else None
    kw = {"view": view} if view is not None else {}
    hold(view, await interaction.response.send_message(text[:2000], allowed_mentions=discord.AllowedMentions.none(),
                                                       **kw))


__all__ = ["MajorConView", "RecoveryDiceView", "RecoveryView", "RestDayView", "StabilisedView", "StdDyingView",
           "after_check", "con_due", "dying_roll", "heal_how", "hourly_roll", "recovery_command", "recovery_text",
           "rest_text", "result_text", "std_view"]
