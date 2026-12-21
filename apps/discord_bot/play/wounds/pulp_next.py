"""The next steps on a Pulp wound post, from rolling CON to avoiding death and rolling Sanity."""
from __future__ import annotations

from typing import Optional
from weakref import WeakValueDictionary
import logging

import discord

from apps.discord_bot.play.rolls.followup_checks import con_roll_for, post_check_roll
from apps.discord_bot.posts import announcer, replies
from apps.discord_bot.posts.once_views import _OnceView, ctx_for, post_followup
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.posts.post_views import shown_view

from cocbot.campaigns import event_kinds as ek
from cocbot.campaigns.service import CampaignService
from cocbot.characters.service import CharacterError, InvalidState
from cocbot.db.connection import get_conn
from cocbot.i18n import Msg, label, localize, render
from cocbot.pulp import rules as R, judged
from cocbot.pulp.conscious import why_not
from cocbot.pulp.psychic import stored
from cocbot.pulp.states import (
    DEAD,
    DYING,
    held,
    UNCONSCIOUS_CON,
    UNCONSCIOUS_ZERO,
    dying_roll_outcome,
    con_owed,     # a typed CON check may have made this roll
    con_failed,
    drop_unfit,
    unfit,
    unfit_line,
    dead_added,
    dying_added,
    con_roll_due,
)
from cocbot.pulp.states_std import con_failed as major_failure
from cocbot.rolls.outcome import outcome
from cocbot.rulesets import PULP
from cocbot.ui.pulp_text import state_lines

log = logging.getLogger(__name__)


_wound_posts = WeakValueDictionary()


async def cancel_replaced_con(db_path, hits):
    """A Tough Guy replacement has its own CON offer if still due."""
    for hit in hits or ():
        view = _wound_posts.get((db_path, hit.event))
        host = shown_view(view) if view else None
        if not host or host.is_finished() or not host.message or view.con_button not in host.children or not view._gone():
            continue
        view.con_button.disabled = True
        view.con_button.label = label("tr1_no_con", view.ctx.lang, 80)
        try:
            if host is view:
                await host.message.edit(content=render("tr1_wound_replaced", view.ctx.lang, name=view._name()),
                                        view=host, allowed_mentions=discord.AllowedMentions.none())
            else:
                await host.message.edit(view=host)
        except discord.HTTPException:
            log.warning("Could not disable Roll CON for replaced hit %s", hit.event)


class WoundNextView(_OnceView):
    """After an applied /pulp wound that calls for a CON roll: "Roll CON". Staying conscious with
    Luck answers a failed roll (p. 61), so it is offered on the failure's post (ConsciousView), not before the roll."""

    def __init__(self, ctx: Ctx, key: str, about: Optional[tuple] = None, hit: Optional[tuple] = None):
        super().__init__(ctx, about)
        self.key = key
        self.hit = hit
        self.keeper_campaign = hit[0] if hit is not None else None
        self.con_button = self.button("nb_btn_con", "🎲", self._con)
        if hit:
            _wound_posts[ctx.db_path, hit[2]] = self
        self.ask(ctx.db_path, "con.wound", "either", user=ctx.owner_id, channel=ctx.channel_id,
                 campaign=self.keeper_campaign, investigator=about[0] if about else None, event=hit[2] if hit else None,
                 data=dict(key=key, about=about, hit=hit))

    def precheck(self) -> Optional[str]:
        return self._gone()

    def validate_press(self, conn, question):
        why = self._still(conn)
        if why:
            raise InvalidState(why)

    def _gone(self) -> Optional[str]:
        """Why the hit's CON roll no longer applies (None: it does): also once the hero is at 0 or marked
        Unconscious, Dying or Dead (a later hit took them there). On the personal sheet, at 0 hit points."""
        with get_conn(self.ctx.db_path) as conn:
            why = self._still(conn)
        return None if why is None else localize(why, self.ctx.lang)

    def _name(self) -> str:
        return self.about[1] if self.about else "?"

    def _still(self, conn):
        """The same reason, read again at Confirm inside the Luck spend's transaction (a Msg: refused)."""
        if self.hit is None:
            return conscious_gone_in(conn, None, self.about[0] if self.about else None, self._name())
        cid, iid, ev = self.hit
        why = reason_gone_in(conn, cid, iid, self._name(), ev, up=True, switch=True)
        if why is None:
            if con_owed(conn, cid, iid) != int(ev):
                # Only attribute it to healing if the gain came before another hit, roll or new day.
                change = conn.execute(
                    f"SELECT kind='{ek.RESOURCE}' AND CAST(new_value AS INTEGER)>CAST(old_value AS INTEGER) "
                    "AND reverted_by_event_id IS NULL FROM campaign_events WHERE campaign_id=? AND event_id>? "
                    "AND (kind=? OR (investigator_id=? AND (field='hp' OR (kind=? AND field=?)))) "
                    "ORDER BY event_id LIMIT 1", (cid, ev, ek.GAME_DAY, iid, ek.JUDGED_ROLL, judged.CON)).fetchone()
                if change and change[0]:
                    return Msg("con_wound_treated", name=self._name())
                return Msg("b16s_con_rolled", name=self._name())
        return why

    async def _con(self, interaction: discord.Interaction) -> bool:
        why = self._gone()
        if why is not None:
            await replies.private(interaction, f"⚠️ {why}")
            return False
        box: dict = {}

        def judge(svc, roll) -> None:
            if self.hit is None:
                return
            cid, iid, ev = self.hit
            standard = svc.channel_rules(cid)[1].ruleset != PULP
            box["standard"] = standard
            fail = major_failure if standard else con_failed
            box["changes"] = judged.judge(
                svc, roll, judged.MAJOR_CON if standard else judged.CON, cid, iid,
                lambda: fail(svc, cid, iid, interaction.user.id, ev))
        roll = await con_roll_for(self, interaction, self.hit[0] if self.hit else None,
                                  self.hit[1] if self.hit else None, judge)
        if roll is None:
            return False
        if box.get("standard"):
            await post_followup(interaction, render("con1c_rules", self.ctx.lang,
                                                   rules=render("pp_ruleset_coc7e", self.ctx.lang)))
        if self.hit is not None and not outcome(roll).regular_passed:
            text = state_lines(box.get("changes") or (), self.ctx.lang).lstrip("\n")
            if text:                                    # the two Luck answers are either/or
                text += "\n" + render("fx12c_conscious_or_luck", self.ctx.lang)
                await post_followup(interaction, text, self.after_failure())
        return True

    def after_failure(self):
        """The failed roll's post carries Stay conscious (Luck) for round 1."""
        cid, iid = (self.hit[0], self.hit[1]) if self.hit is not None else (None, self.about[0] if self.about else None)
        return ConsciousView(self.ctx, f"nb_conscious:{self.key}", cid, iid, self._name())


class ConsciousView(_OnceView):
    """(p. 61): after a failed CON roll to stay conscious, or being knocked out, "Stay conscious (Luck)"
    for that player: the /pulp conscious action for round 1, keyed so it is charged once. In a campaign it lifts the
    Unconscious mark (cocbot.pulp.conscious); the receipt offers the next round and Falls unconscious."""

    def __init__(self, ctx: Ctx, key: str, campaign_id: Optional[int], investigator_id: Optional[int], name: str):
        super().__init__(ctx, (investigator_id, name) if investigator_id is not None else None)
        self.key, self.campaign_id, self.investigator_id, self.name = key, campaign_id, investigator_id, name
        self.conscious_button = self.button("nb_btn_conscious", "💪", self._conscious)
        mark = None
        if campaign_id and investigator_id:
            with get_conn(ctx.db_path) as conn:
                marks = held(conn, campaign_id, investigator_id)
                mark = marks.get(UNCONSCIOUS_CON) or marks.get(UNCONSCIOUS_ZERO)
        self.ask(ctx.db_path, "conscious", "opener", user=ctx.owner_id, campaign=campaign_id,
                 condition=mark.condition_id if mark else None,
                 investigator=investigator_id, channel=ctx.channel_id, data=dict(key=key, name=name))

    psychic_payment = None
    psychic_mark = None

    def _still(self, conn):
        if self.psychic_payment is not None:
            if stored(conn, self.psychic_payment.roll_id) != self.psychic_payment:
                return Msg("sw_w_conscious_awake", name=self.name)
            if self.campaign_id is not None:
                mark = held(conn, self.campaign_id, self.investigator_id).get(UNCONSCIOUS_CON)
                if mark is None or mark != self.psychic_mark:
                    return Msg("fx18z_old_wound")
        return conscious_gone_in(conn, self.campaign_id, self.investigator_id, self.name)

    def precheck(self) -> Optional[str]:
        with get_conn(self.ctx.db_path) as conn:
            why = self._still(conn)
        return None if why is None else localize(why, self.ctx.lang)

    async def _conscious(self, interaction: discord.Interaction) -> bool:
        from apps.discord_bot.play.luck.pulp_views import start_spend
        # used up only once confirmed: Cancel leaves the button live
        await start_spend(interaction, ctx_for(self.ctx.db_path, interaction, self.ctx.lang), "stay_conscious",
                          round_number=1, request_key=self.key,
                          then=self.close_on(getattr(interaction, "message", None)), still=self._still,
                          source=dict(parent=self.question_id))
        return False


def reason_gone(db_path: str, campaign_id: int, investigator_id: int, name: str, hit: Optional[int] = None,
                want: tuple = (), up: bool = False) -> Optional[str]:
    """Why a state's button no longer applies, read now (None: it still does): the hero left the campaign,
    the campaign is no longer Pulp, the hit it belongs to was reverted, (want: the states one of which must be
    held) the hero no longer holds them, or (up: a hit's CON roll above 0) the hero is at 0 or marked Dying or Dead.
    A Msg: the caller renders it in the reader's language."""
    with get_conn(db_path) as conn:
        return reason_gone_in(conn, campaign_id, investigator_id, name, hit, want, up)


def reason_gone_in(conn, campaign_id: int, investigator_id: int, name: str, hit: Optional[int] = None,
                   want: tuple = (), up: bool = False, switch=False):
    """reason_gone on an open connection (Confirm reads it inside the Luck spend's transaction)."""
    svc = CampaignService(conn)
    p = svc._participant(campaign_id, investigator_id)
    if p is None or p.status != "active":
        return Msg("rs3_left", name=name)
    if not switch and svc.channel_rules(campaign_id)[1].ruleset != PULP:
        return Msg("s1_not_pulp", name=name)
    if hit is not None:
        r = conn.execute("SELECT reverted_by_event_id FROM campaign_events WHERE event_id=?", (int(hit),)).fetchone()
        if r is None or r[0] is not None:
            return Msg("s1_hit_reverted", name=name)
    h = held(conn, campaign_id, investigator_id) if (want or up) else {}
    if up and ((p.hp is not None and int(p.hp) <= 0) or {DYING, DEAD, UNCONSCIOUS_ZERO, UNCONSCIOUS_CON} & set(h)):
        return Msg("fx_x_wound_gone", name=name)        # Unconscious too
    if want and not any(k in h for k in want):
        if DYING in want and DEAD not in want and DEAD in h:
            return Msg("s1_dead_now", name=name)
        return Msg("s1_not_dying" if want == (DYING,) else "s1_avoid_gone", name=name)
    return None


def conscious_gone_in(conn, campaign_id: Optional[int], investigator_id: Optional[int], name: str):
    """Why a Stay conscious (Luck) button no longer applies for the hero now (a Msg; None: it does), read at the press
    and again at Confirm. (p. 61): the spend answers a failed CON roll or being knocked out, so in a
    campaign it applies while the hero holds an Unconscious mark or is kept awake by an earlier round
    (cocbot.pulp.conscious), and not once they left the campaign or are marked Dead. On the personal sheet the bot
    holds no marks: it always applies."""
    if investigator_id is None or campaign_id is None:
        return None
    p = CampaignService(conn)._participant(campaign_id, investigator_id)
    if p is None or p.status != "active":
        return Msg("rs3_left", name=name)
    why = why_not(conn, campaign_id, investigator_id)
    return None if why is None else Msg(f"sw_w_conscious_{why}", name=name)


async def drop_stale(interaction, view):
    """Remove an unfit mark only if it is still the one the question named."""
    cid, iid, lang = view.campaign_id, view.investigator_id, view.ctx.lang
    with get_conn(view.ctx.db_path) as conn:
        if not unfit(CampaignService(conn), cid, iid)[0]:
            return False
    try:
        with view.answering(interaction, "remove") as tx:
            keys, hp, name = drop_unfit(CampaignService(tx), cid, iid, interaction.user.id)
    except CharacterError as exc:
        await replies.reply_error(interaction, exc, view.ctx.db_path)
        return True
    if not keys:
        return True
    text = unfit_line(name, hp, keys, lang)
    try:
        await announcer.post(interaction, text)
    except discord.HTTPException:
        log.warning("Could not post a removed mark")
    return True


def write_states(db_path: str, fn):
    """One state writer (cocbot.pulp.states) in its own transaction; returns its changes."""
    with get_conn(db_path) as conn:
        if conn.in_transaction:
            conn.commit()
        conn.execute("BEGIN IMMEDIATE")
        try:
            out = fn(CampaignService(conn))
        except Exception:
            conn.rollback()
            raise
        conn.commit()
    return out


async def dying_followup(interaction, ctx, roll):
    """Read the stored Pulp judgment, whether the player typed CON or used a button."""
    with get_conn(ctx.db_path) as conn:
        outcome = dying_roll_outcome(conn, roll.id)
        mark = held(conn, roll.campaign_id, roll.investigator_id).get(DEAD if outcome == "died" else DYING)
    if outcome not in ("held", "died") or mark is None:
        return
    name = roll.investigator_name or "?"
    dead = outcome == "died"
    nxt = DyingView(ctx, roll.campaign_id, roll.investigator_id, name, f"dying:{roll.id}",
                    hit=mark.source, dead=dead, mark=mark)
    text = render("s1_dies" if dead else "s1_holds", ctx.lang, name=name)
    if dead:
        text += "\n" + render("sw_w_blaze", ctx.lang)
    await post_followup(interaction, text, nxt if nxt.children else None)


class DyingView(_OnceView):
    """On the post for a dying hero, for that player: "Roll CON (dying)" (an ordinary CON check: a
    success holds on for the round and posts the button again, a failure marks Dead in place of Dying) and "Avoid
    death (all Luck)" (the /pulp cheat_death action, offered when the hero has the Luck for it and the campaign
    allows it)."""

    def __init__(self, ctx: Ctx, campaign_id: int, investigator_id: int, name: str, key: str,
                 hit: Optional[int] = None, dead: bool = False, mark=None):
        super().__init__(ctx, (investigator_id, name))
        self.campaign_id, self.investigator_id, self.name, self.key = campaign_id, investigator_id, name, key
        with get_conn(ctx.db_path) as conn:
            self.mark = mark or held(conn, campaign_id, investigator_id).get(DEAD if dead else DYING)
        self.hit = hit          # the hit the state came from (a press after it was reverted changes nothing)
        self.keeper_campaign = campaign_id      # a Keeper may make the dying roll for the player
        if not dead:            # a dead hero's post carries Avoid death only
            self.con_button = self.button("s1_btn_con_dying", "🩸", self._con)
        if _avoid_offered(ctx.db_path, campaign_id, investigator_id):
            self.avoid_button = self.button("s1_btn_avoid_death", "💀", self._avoid)
        if self.children:
            self.ask(ctx.db_path, "con.dying", "either", user=ctx.owner_id, channel=ctx.channel_id,
                     campaign=campaign_id, investigator=investigator_id,
                     condition=self.mark.condition_id if self.mark else None,
                     data=dict(name=name, key=key, hit=hit, dead=dead))

    def precheck(self) -> Optional[str]:
        if self._standard_now():                # Roll CON follows 7e; Avoid death refuses (_gone)
            return None
        return self._gone(())

    def _standard_now(self) -> bool:
        """The campaign plays standard 7e now (switched from Pulp since this post)."""
        with get_conn(self.ctx.db_path) as conn:
            return CampaignService(conn).channel_rules(self.campaign_id)[1].ruleset != PULP

    def _gone(self, want) -> Optional[str]:
        with get_conn(self.ctx.db_path) as conn:
            why = self._still(conn, want)
        return None if why is None else localize(why, self.ctx.lang)

    def _still(self, conn, want):
        why = reason_gone_in(conn, self.campaign_id, self.investigator_id, self.name, self.hit, want)
        if not why and self.mark and self.mark != held(conn, self.campaign_id, self.investigator_id).get(self.mark.key):
            return Msg("fx18z_old_wound")
        return why

    async def _con(self, interaction: discord.Interaction) -> bool:
        if self._standard_now():                # the dying roll by the campaign's rules now (7e), as
            from apps.discord_bot.play.wounds.wound_views import std_dying_con      # a plain /check CON is read
            return await std_dying_con(self, interaction)
        why = self._gone((DYING,))
        if why is not None:
            await replies.private(interaction, f"⚠️ {why}")
            return False
        if await drop_stale(interaction, self):
            return True                                 # Dying no longer fitted; nothing rolled
        roll = await con_roll_for(self, interaction, self.campaign_id, self.investigator_id, dying_roll=True)
        if roll is None:
            return False
        await dying_followup(interaction, self.ctx, roll)
        return True

    async def _avoid(self, interaction: discord.Interaction) -> bool:
        from apps.discord_bot.play.luck.pulp_views import start_spend
        if self.by_keeper(interaction):                 # the player's Luck, the player's choice
            await replies.private(interaction, f"⚠️ {render('sw_w_luck_player_only', self.ctx.lang, name=self.name)}")
            return False
        why = self._gone((DYING, DEAD))
        if why is not None:
            await replies.private(interaction, f"⚠️ {why}")
            return False
        if await drop_stale(interaction, self):
            return True                                 # the Dying it was for no longer fitted; no Luck
        # used up only once confirmed: Cancel leaves both buttons live; Confirm reads the reason again
        await start_spend(interaction, ctx_for(self.ctx.db_path, interaction, self.ctx.lang), "avoid_death",
                          request_key=f"s1_avoid:{self.key}", then=self.close_on(getattr(interaction, "message", None)),
                          still=lambda conn: self._still(conn, (DYING, DEAD)), source=dict(parent=self.question_id))
        return False


def _avoid_offered(db_path: str, campaign_id: int, investigator_id: int) -> bool:
    with get_conn(db_path) as conn:
        svc = CampaignService(conn)
        p = svc._participant(campaign_id, investigator_id)
        return p is not None and R.avoid_death_eligible(p.luck) and svc.channel_rules(campaign_id)[1].pulp_avoid_death


def dying_view(db_path: str, changes, lang: str, key: str) -> Optional["DyingView"]:
    """The buttons for the hero a change has just marked dying (Roll CON (dying), Avoid death) or dead
    (Avoid death, where it is offered) (None: nobody, or nothing to offer)."""
    if any(getattr(x, "std", False) for x in changes or ()):     # a standard 7e campaign's own buttons
        from apps.discord_bot.play.wounds.wound_views import std_view
        return std_view(db_path, changes, lang, key)
    c = dying_added(changes or ())
    dead = False
    if c is None:
        c, dead = dead_added(changes or ()), True
    if c is None:               # knocked out at 0 (not dying): Stay conscious (Luck), p. 61
        z = next((x for x in changes or () if x.added and x.key == UNCONSCIOUS_ZERO and x.user_id), None)
        if z is None:
            return None
        zctx = Ctx(db_path=db_path, owner_id=int(z.user_id), guild_id=None, lang=lang)
        return ConsciousView(zctx, f"nb_conscious:{key}", z.campaign_id, z.investigator_id, z.name)
    if not c.user_id:
        return None
    with get_conn(db_path) as conn:
        h = held(conn, c.campaign_id, c.investigator_id).get(DEAD if dead else DYING)
    ctx = Ctx(db_path=db_path, owner_id=int(c.user_id), guild_id=None, lang=lang)
    view = DyingView(ctx, c.campaign_id, c.investigator_id, c.name, key, h.source if h is not None else None, dead)
    return view if view.children else None


def con_view(db_path: str, campaign_id: Optional[int], investigator_id: Optional[int], hit: Optional[int], lang: str,
             key: str) -> Optional["WoundNextView"]:
    """A written hit of at least half the maximum that leaves a Pulp hero above 0 (any writer: /adjust,
    /keeper adjust, the Console, a table's Apply) carries that player's Roll CON and Stay conscious (Luck), as
    /pulp wound's post does. None: the hit calls for no CON roll."""
    if campaign_id is None or investigator_id is None or hit is None:
        return None
    with get_conn(db_path) as conn:
        svc = CampaignService(conn)
        p = svc._participant(campaign_id, investigator_id)
        if p is None:
            return None
        if svc.channel_rules(campaign_id)[1].ruleset != PULP:
            from apps.discord_bot.play.wounds.wound_views import pending_view
            return pending_view(db_path, campaign_id, investigator_id, hit, lang)
        if con_roll_due(conn, campaign_id, investigator_id) != hit:
            return None
        inv = svc._view(p)
    ctx = Ctx(db_path=db_path, owner_id=int(p.user_id), guild_id=None, lang=lang)
    return WoundNextView(ctx, key, (inv.id, inv.name), (campaign_id, investigator_id, int(hit)))


class SanityRollView(_OnceView):
    """After Avoiding Certain Death, "Roll Sanity" for that player (an ordinary SAN check)."""

    def __init__(self, ctx: Ctx, about: Optional[tuple] = None):
        super().__init__(ctx, about)
        self.san_button = self.button("nb_btn_san", "🧠", self._san)
        self.ask(ctx.db_path, "san.roll", "opener", user=ctx.owner_id, channel=ctx.channel_id, data=dict(about=about))

    async def _san(self, interaction: discord.Interaction) -> bool:
        return await post_check_roll(interaction, self.ctx.db_path, "SAN", self.ctx.lang,
                                     question=self, near_death=True) is not None


__all__ = ["DyingView", "SanityRollView", "WoundNextView", "con_view", "dying_view",
           "reason_gone", "reason_gone_in", "write_states"]
