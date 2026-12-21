"""Standard wound checks for major wounds, dying and stabilised investigators, and First Aid or Medicine wording."""
from __future__ import annotations

import logging
from typing import Optional

import discord

from apps.discord_bot.play.rolls.followup_checks import con_roll_for
# Restart recovery looks up both CON and recovery controls on this module.
from apps.discord_bot.play.wounds.rest_recovery_views import RecoveryDiceView, RecoveryView, RestDayView, _held
from apps.discord_bot.play.wounds.wound_followups import drop_stale
from apps.discord_bot.posts import replies
from apps.discord_bot.posts.once_views import OnceView, post_followup
from apps.discord_bot.posts.panels import Ctx

from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, render
from cocbot.pulp import judged, states as S, states_std as S7
from cocbot.pulp.states import con_failed as pulp_failure
from cocbot.rolls.outcome import outcome
from cocbot.ui.pulp_text import state_lines

log = logging.getLogger(__name__)


def _ctx_for(db_path: str, user_id: object, lang: str) -> Ctx:
    return Ctx(db_path=db_path, owner_id=int(user_id), guild_id=None, lang=lang)


def _player(db_path: str, campaign_id: int, investigator_id: int, fallback: object) -> object:
    """The player of a participant (a follow-up button is theirs, even when a Keeper pressed for them)."""
    with get_conn(db_path) as conn:
        r = conn.execute("SELECT user_id FROM campaign_investigators WHERE campaign_id=? AND investigator_id=?",
                         (int(campaign_id), int(investigator_id))).fetchone()
    return r[0] if r is not None else fallback


def _owner_ctx(db_path: str, campaign_id: int, investigator_id: int, interaction, lang: str) -> Ctx:
    return _ctx_for(db_path, _player(db_path, campaign_id, investigator_id, interaction.user.id), lang)


def std_view(db_path: str, changes, lang: str, key: str):
    """The buttons a 7e change calls for (None: none), for that investigator's player: Roll CON (dying) for one just
    marked dying, Roll CON (hourly) for one just stabilised, Roll CON for a Major Wound that left them conscious above
    0 (wound_followups.dying_view hands every 7e change here)."""
    dying = S.dying_added(changes)
    if dying is not None and dying.user_id:
        return StdDyingView(_ctx_for(db_path, dying.user_id, lang), dying.campaign_id, dying.investigator_id,
                            dying.name, key)
    stab = S7.state_added(changes, S.STABILISED)
    if stab is not None and stab.user_id:
        return StabilisedView(_ctx_for(db_path, stab.user_id, lang), stab.campaign_id, stab.investigator_id,
                              stab.name, key)
    mw = S7.state_added(changes, S.MAJOR_WOUND)
    if mw is None or not mw.user_id or mw.restored:     # a Major Wound put back by a revert: its roll was made
        z = next((x for x in changes or () if x.added and x.key == S.UNCONSCIOUS_ZERO and x.user_id
                  and not getattr(x, "restored", False)), None)
        if z is None:                                   # knocked out at 0: Stay conscious (Luck), K p. 125
            return None
        return conscious_view(db_path, z.user_id, z.campaign_id, z.investigator_id, z.name, f"nb_conscious:{key}", lang)
    h = _held(db_path, mw.campaign_id, mw.investigator_id)
    if not con_due(h):
        return None
    return MajorConView(_ctx_for(db_path, mw.user_id, lang), mw.campaign_id, mw.investigator_id, mw.name,
                        h[S.MAJOR_WOUND].source)


def conscious_view(db_path: str, user_id, campaign_id: int, investigator_id: int, name: str, key: str, lang: str):
    """(Keeper Rulebook p. 125): in a standard 7e campaign with Luck spending on, a failed Major Wound CON roll
    or being knocked out at 0 carries Stay conscious (Luck) for that player, as in Pulp (wound_followups.ConsciousView).
    None while the campaign's Luck spending is off."""
    from apps.discord_bot.play.wounds.wound_followups import ConsciousView
    with get_conn(db_path) as conn:
        if not CampaignService(conn).channel_rules(campaign_id)[1].luck_spending:
            return None
    return ConsciousView(_ctx_for(db_path, user_id, lang), key, campaign_id, investigator_id, name)


def _above_zero(db_path: str, campaign_id: int, investigator_id: int) -> bool:
    """The investigator has hit points above 0 now (a Major Wound's Roll CON is to stay conscious above 0)."""
    with get_conn(db_path) as conn:
        p = CampaignService(conn)._participant(campaign_id, investigator_id)
    return p is not None and p.hp is not None and int(p.hp) > 0


def con_due(h) -> bool:
    """A Major Wound's CON roll is due: marked, and not already unconscious, dying or dead."""
    return S.MAJOR_WOUND in h and not ({S.UNCONSCIOUS_CON, S.UNCONSCIOUS_ZERO, S.DYING, S.DEAD, S.STABILISED} & set(h))


class MajorConView(OnceView):
    """A Major Wound above 0: "Roll CON" for that player; a failure marks Unconscious (keyed to the hit). Each press
    reads the states again: no roll once it is no longer due."""

    def __init__(self, ctx: Ctx, campaign_id: int, investigator_id: int, name: str, hit_event: Optional[int]):
        super().__init__(ctx, (investigator_id, name))
        self.campaign_id, self.investigator_id, self.name, self.hit_event = campaign_id, investigator_id, name, hit_event
        self.keeper_campaign = campaign_id      # a Keeper may make the roll for the player
        self.con_button = self.button("s3_btn_con", "🎲", self._con)
        mark = _held(ctx.db_path, campaign_id, investigator_id).get(S.MAJOR_WOUND)
        self.ask(ctx.db_path, "con.major", "either", user=ctx.owner_id, channel=ctx.channel_id,
                 campaign=campaign_id, investigator=investigator_id, condition=mark.condition_id if mark else None,
                 data=dict(name=name, key=hit_event))

    def validate_press(self, tx, question):
        held = _held(self.ctx.db_path, self.campaign_id, self.investigator_id)
        why = hit_gone(self.ctx.db_path, self.campaign_id, self.investigator_id, self.hit_event, held)
        if why or not con_due(held) or not _above_zero(self.ctx.db_path, self.campaign_id, self.investigator_id):
            raise InvalidState(Msg(why or "s3_con_not_due", name=self.name))

    async def _con(self, interaction: discord.Interaction) -> bool:
        h = _held(self.ctx.db_path, self.campaign_id, self.investigator_id)
        why = hit_gone(self.ctx.db_path, self.campaign_id, self.investigator_id, self.hit_event, h)
        if why is not None:
            await replies.private(interaction, render(why, self.ctx.lang, name=self.name))
            return False
        if not con_due(h) or not _above_zero(self.ctx.db_path, self.campaign_id, self.investigator_id):
            await replies.private(interaction, render("s3_con_not_due", self.ctx.lang, name=self.name))
            return False
        box: dict = {}

        def judge(svc, roll) -> None:
            pulp = svc.channel_rules(self.campaign_id)[1].ruleset == "pulp"
            box["pulp"] = pulp
            fail = pulp_failure if pulp else S.con_failed
            box["changes"] = judged.judge(
                svc, roll, judged.CON if pulp else judged.MAJOR_CON, self.campaign_id, self.investigator_id,
                lambda: fail(svc, self.campaign_id, self.investigator_id, interaction.user.id, self.hit_event))
        # never read as the dying or the hourly roll (only a plain CON check or that state's own button is)
        roll = await con_roll_for(self, interaction, self.campaign_id, self.investigator_id, judge)
        if roll is None:
            return False
        if box.get("pulp"):
            await post_followup(interaction, render("con1c_rules", self.ctx.lang,
                                                   rules=render("pp_ruleset_pulp", self.ctx.lang)))
        if outcome(roll).regular_passed:
            await post_followup(interaction, render("s3_con_holds", self.ctx.lang, name=self.name))
            return True
        text = state_lines(box.get("changes") or (), self.ctx.lang).lstrip("\n")
        if text:
            view = conscious_view(self.ctx.db_path, self.ctx.owner_id, self.campaign_id, self.investigator_id, self.name,
                                  f"b14l_major:{getattr(interaction, 'id', '')}", self.ctx.lang)
            if view is not None:                        # the two Luck answers are either/or
                text += "\n" + render("fx12c_conscious_or_luck", self.ctx.lang)
            await post_followup(interaction, text, view)
        return True


def hit_gone(db_path: str, campaign_id: int, investigator_id: int, hit: Optional[int], h) -> Optional[str]:
    """Why a Major Wound's Roll CON no longer belongs to its hit (a string code; None: it does): the hit was reverted,
    the Major Wound held now came from another hit, or a later hit has been taken since."""
    mw = h.get(S.MAJOR_WOUND)
    with get_conn(db_path) as conn:
        if hit is not None:
            r = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE event_id=?", (int(hit),)).fetchone()
            if r is None or r[0] is not None:
                return "s1_hit_reverted"
            if mw is not None and mw.source is not None and int(mw.source) != int(hit):
                return "s3_con_later_hit"
        # also a Major Wound with no hit of its own here (one carried in with its roll owed):
        # the first roll settles it
        # (Keeper Rulebook p. 120): a later hit does not cancel the roll; once it is made it is made
        if mw is not None and major_pending(conn, campaign_id, investigator_id) is None:
            return "sw_w_major_rolled"
    return None


def major_pending(conn, campaign_id: int, investigator_id: int) -> Optional[int]:
    """(Keeper Rulebook p. 120): the hit (its campaign event) whose Major Wound's CON roll is still owed:
    the Major Wound is held and no CON roll has been judged for it since it was marked. None: none owed (whether the
    investigator can still make it, con_due says). The one reading is states_std.major_con_owed (a
    Major Wound that arrived with its roll made owes none)."""
    return S7.major_con_owed(conn, campaign_id, investigator_id)


def pending_view(db_path: str, campaign_id: int, investigator_id: int, hit: Optional[int], lang: str):
    """On the post of a later hit in a 7e campaign, the Major Wound's CON roll still owed from an earlier
    hit (Roll CON), while the investigator is above 0 and not unconscious, dying or dead. None: none owed, or this hit
    is the one that marked it (its own post carries it)."""
    with get_conn(db_path) as conn:
        source = major_pending(conn, campaign_id, investigator_id)
        h = S.held(conn, campaign_id, investigator_id)
        r = conn.execute("SELECT user_id FROM campaign_investigators WHERE campaign_id=? AND investigator_id=?",
                         (int(campaign_id), int(investigator_id))).fetchone()
        name = S._who(conn, campaign_id, investigator_id)[0]
    if source is None or r is None or (hit is not None and source == int(hit)) or not con_due(h):
        return None
    if not _above_zero(db_path, campaign_id, investigator_id):
        return None
    return MajorConView(_ctx_for(db_path, r[0], lang), campaign_id, investigator_id, name, source or None)


async def dying_roll(interaction: discord.Interaction, db_path: str, lang: str, campaign_id: int, investigator_id: int,
                     name: str, key: str, roll) -> None:
    """Post the dying judgement saved with this roll."""
    if outcome(roll).regular_passed:
        nxt = StdDyingView(_owner_ctx(db_path, campaign_id, investigator_id, interaction, lang), campaign_id, investigator_id, name,
                           f"{key}:{roll.id}")
        await post_followup(interaction, render("s1_holds", lang, name=name), nxt)
        return
    await post_followup(interaction, render("s1_dies", lang, name=name))


async def hourly_roll(interaction: discord.Interaction, db_path: str, lang: str, campaign_id: int,
                      investigator_id: int, name: str, key: str, roll, out) -> None:
    """Post the hourly judgement saved with this roll."""
    if outcome(roll).regular_passed:
        nxt = StabilisedView(_owner_ctx(db_path, campaign_id, investigator_id, interaction, lang), campaign_id, investigator_id, name,
                             f"{key}:{roll.id}")
        await post_followup(interaction, render("s3_hourly_holds", lang, name=name), nxt)
        return
    changes, old, new = out if out is not None else ((), None, None)
    text = render("s3_hourly_fails", lang, name=name, old=old, new=new) + state_lines(changes, lang)
    nxt = (StdDyingView(_owner_ctx(db_path, campaign_id, investigator_id, interaction, lang), campaign_id, investigator_id, name,
                        f"{key}:{roll.id}") if S.dying_added(changes) is not None else None)
    await post_followup(interaction, text, nxt)


class StdDyingView(OnceView):
    """A dying 7e investigator: "Roll CON (dying)" for that player (no Avoid death: that is Pulp's). Each press reads
    the states again."""

    def __init__(self, ctx: Ctx, campaign_id: int, investigator_id: int, name: str, key: str):
        super().__init__(ctx, (investigator_id, name))
        self.campaign_id, self.investigator_id, self.name, self.key = campaign_id, investigator_id, name, key
        self.keeper_campaign = campaign_id      # a Keeper may make the roll for the player
        self.con_button = self.button("s1_btn_con_dying", "🩸", self._con)
        mark = _held(ctx.db_path, campaign_id, investigator_id).get(S.DYING)
        self.ask(ctx.db_path, "con.standard", "either", user=ctx.owner_id, channel=ctx.channel_id,
                 campaign=campaign_id, investigator=investigator_id, condition=mark.condition_id if mark else None,
                 data=dict(name=name, key=key))

    async def _con(self, interaction: discord.Interaction) -> bool:
        return await std_dying_con(self, interaction)


async def std_dying_con(view, interaction: discord.Interaction) -> bool:
    """A standard 7e dying roll pressed on a view (its ctx, campaign_id, investigator_id, name, key; a OnceView, so a
    Keeper may press it for the player): StdDyingView's button, and a Pulp dying post's Roll CON once
    the campaign plays standard 7e, which a plain /check CON is read as too (after_check). False: refused, said."""
    if S.DYING not in _held(view.ctx.db_path, view.campaign_id, view.investigator_id):
        await replies.private(interaction, render("s1_not_dying", view.ctx.lang, name=view.name))
        return False
    if await drop_stale(interaction, view):
        return True                                     # Dying no longer fitted; nothing rolled
    roll = await con_roll_for(view, interaction, view.campaign_id, view.investigator_id, dying_roll=True)
    if roll is None:
        return False
    await dying_roll(interaction, view.ctx.db_path, view.ctx.lang, view.campaign_id, view.investigator_id,
                     view.name, view.key, roll)
    return True


class StabilisedView(OnceView):
    """A stabilised investigator: "Roll CON (hourly)" for that player. Each press reads the states again."""

    def __init__(self, ctx: Ctx, campaign_id: int, investigator_id: int, name: str, key: str):
        super().__init__(ctx, (investigator_id, name))
        self.campaign_id, self.investigator_id, self.name, self.key = campaign_id, investigator_id, name, key
        self.keeper_campaign = campaign_id      # a Keeper may make the roll for the player
        self.con_button = self.button("s3_btn_con_hourly", "🩹", self._con)
        mark = _held(ctx.db_path, campaign_id, investigator_id).get(S.STABILISED)
        self.ask(ctx.db_path, "con.hourly", "either", user=ctx.owner_id, channel=ctx.channel_id,
                 campaign=campaign_id, investigator=investigator_id, condition=mark.condition_id if mark else None,
                 data=dict(name=name, key=key))

    async def _con(self, interaction: discord.Interaction) -> bool:
        if S.STABILISED not in _held(self.ctx.db_path, self.campaign_id, self.investigator_id):
            await replies.private(interaction, render("s3_not_stabilised", self.ctx.lang, name=self.name))
            return False
        if await drop_stale(interaction, self):
            return True                                 # Stabilised no longer fitted; nothing rolled
        box: dict = {}
        reason = render("s3_hourly_reason", replies.language(self.ctx.db_path, interaction))[:200]

        def judge(svc, r) -> None:
            box["out"] = judged.judge(
                svc, r, judged.HOURLY, self.campaign_id, self.investigator_id,
                lambda: S7.stabilised_failed(svc, self.campaign_id, self.investigator_id, interaction.user.id, reason))
        roll = await con_roll_for(self, interaction, self.campaign_id, self.investigator_id, judge, dying_roll=True)
        if roll is None:
            return False
        await hourly_roll(interaction, self.ctx.db_path, self.ctx.lang, self.campaign_id, self.investigator_id,
                          self.name, self.key, roll, box["out"])
        return True


async def after_check(db_path: str, interaction: discord.Interaction, roll, lang: str, judged_now) -> None:
    """A plain /check CON (or Constitution) by a 7e participant in its campaign, posted publicly, counts as the CON roll
    its state calls for: the dying roll when Dying, the hourly roll when Stabilised. Anything else: nothing.
    judged_now is the outcome saved with the check."""
    try:
        pre = judged_now
        if pre is None:
            return
        name = roll.investigator_name or "?"
        if pre[0] == "stale":
            await post_followup(interaction, pre[1])
        elif pre[0] == "dying":
            await dying_roll(interaction, db_path, lang, roll.campaign_id, roll.investigator_id, name,
                             f"chk:{roll.id}", roll)
        else:
            await hourly_roll(interaction, db_path, lang, roll.campaign_id, roll.investigator_id, name,
                              f"chk:{roll.id}", roll, pre[1])
    except Exception:                                   # noqa: BLE001 - the roll stands whatever happens here
        log.warning("Could not read a CON check as a wound's roll (roll %s)", getattr(roll, "id", None), exc_info=True)


def heal_how(dice, lang: str) -> str:
    """How much a 7e heal gave, in words: First Aid's 1 hit point, or Medicine's 1D3 die."""
    return render("s3_how_d3", lang, die=dice[0]) if dice else render("s3_how_first_aid", lang)


__all__ = ["MajorConView", "RecoveryDiceView", "RecoveryView", "RestDayView", "StabilisedView", "StdDyingView",
           "std_dying_con", "after_check", "con_due", "dying_roll", "heal_how", "hit_gone", "hourly_roll",
           "std_view", "pending_view"]
