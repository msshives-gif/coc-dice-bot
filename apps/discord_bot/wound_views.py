"""Standard 7e wounds and healing at the table (cocbot.pulp.states, cocbot.campaigns.wounds; Keeper Rulebook
pp. 119-121; docs/CAMPAIGNS.md "Conditions the bot sets").

* A Major Wound above 0 hit points: "Roll CON" for that player (an ordinary CON check; a failure sets Unconscious).
* A stabilised investigator: "Roll CON (hourly)" for that player; a success holds for the hour and posts the button
  again, a failure takes the hit point away and they are dying again (the dying buttons follow).
* /keeper day's post: the Keeper's "A day's rest" (cocbot.campaigns.wounds.day_rest), once per game day; /keeper rest
  gives the same rest for the latest day (an expired button is no reason to begin a new day).
* /keeper recovery: one post listing each investigator with a Major Wound who is due the roll (those left out named
  with why), "Roll recovery" for each (its player or a Keeper), which asks for the dice in one select and makes the
  week's CON roll; past one message's 25 buttons the rest go on more messages. Posted again within twelve hours, it
  says when and by whom first and asks "Post it again".

Presentation only: the rules and the writes are in cocbot.pulp.states and cocbot.campaigns.wounds.
"""
from __future__ import annotations

import logging
from typing import List, Optional

import discord

from apps.discord_bot import announcer

from apps.discord_bot.questions import Decision, Question, QuestionView, QuestionModal

from apps.discord_bot.pulp_next import (_OnceView, _say, con_roll_for, drop_stale, hold, post_check_roll, post_followup)
from apps.discord_bot.views import PANEL_TIMEOUT, Ctx, reply_error
from cocbot.rolls.outcome import outcome
from cocbot.campaigns import wounds as WD
from cocbot.campaigns.service import KEEPER_ROLES, CampaignService
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, localize, render
from cocbot.pulp import states as S
from cocbot.pulp import states_std as S7
from cocbot.ui.keeper_text import mention

log = logging.getLogger(__name__)


def _ctx_for(db_path: str, user_id: object, lang: str) -> Ctx:
    return Ctx(db_path=db_path, owner_id=int(user_id), guild_id=None, lang=lang)


def actor_lang(db_path: str, interaction) -> str:
    """The language of the person pressing (a history reason the bot writes follows it, as the psychic ones do)."""
    from cocbot.preferences import get_language
    with get_conn(db_path) as conn:
        return get_language(conn, interaction.user.id, getattr(interaction, "locale", None))


def _player(db_path: str, campaign_id: int, investigator_id: int, fallback: object) -> object:
    """The player of a participant (a follow-up button is theirs, even when a Keeper pressed for them)."""
    with get_conn(db_path) as conn:
        r = conn.execute("SELECT user_id FROM campaign_investigators WHERE campaign_id=? AND investigator_id=?",
                         (int(campaign_id), int(investigator_id))).fetchone()
    return r[0] if r is not None else fallback


def _owner_ctx(db_path: str, campaign_id: int, investigator_id: int, interaction, lang: str) -> Ctx:
    return _ctx_for(db_path, _player(db_path, campaign_id, investigator_id, interaction.user.id), lang)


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
    or being knocked out at 0 carries Stay conscious (Luck) for that player, as in Pulp (pulp_next.ConsciousView).
    None while the campaign's Luck spending is off."""
    from apps.discord_bot.pulp_next import ConsciousView
    from cocbot.campaigns.service import CampaignService
    with get_conn(db_path) as conn:
        if not CampaignService(conn).channel_rules(campaign_id)[1].luck_spending:
            return None
    return ConsciousView(_ctx_for(db_path, user_id, lang), key, campaign_id, investigator_id, name)


def _above_zero(db_path: str, campaign_id: int, investigator_id: int) -> bool:
    """The investigator has hit points above 0 now (a Major Wound's Roll CON is to stay conscious above 0)."""
    from cocbot.campaigns.service import CampaignService
    with get_conn(db_path) as conn:
        p = CampaignService(conn)._participant(campaign_id, investigator_id)
    return p is not None and p.hp is not None and int(p.hp) > 0


def con_due(h) -> bool:
    """A Major Wound's CON roll is due: marked, and not already unconscious, dying or dead."""
    return S.MAJOR_WOUND in h and not ({S.UNCONSCIOUS_CON, S.UNCONSCIOUS_ZERO, S.DYING, S.DEAD, S.STABILISED} & set(h))


class MajorConView(_OnceView):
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
        from cocbot.characters.service import InvalidState
        from cocbot.i18n import Msg
        held = _held(self.ctx.db_path, self.campaign_id, self.investigator_id)
        why = hit_gone(self.ctx.db_path, self.campaign_id, self.investigator_id, self.hit_event, held)
        if why or not con_due(held) or not _above_zero(self.ctx.db_path, self.campaign_id, self.investigator_id):
            raise InvalidState(Msg(why or "s3_con_not_due", name=self.name))

    async def _con(self, interaction: discord.Interaction) -> bool:
        h = _held(self.ctx.db_path, self.campaign_id, self.investigator_id)
        why = hit_gone(self.ctx.db_path, self.campaign_id, self.investigator_id, self.hit_event, h)
        if why is not None:
            await _say(interaction, render(why, self.ctx.lang, name=self.name))
            return False
        if not con_due(h) or not _above_zero(self.ctx.db_path, self.campaign_id, self.investigator_id):
            await _say(interaction, render("s3_con_not_due", self.ctx.lang, name=self.name))
            return False
        box: dict = {}

        def judge(svc, roll) -> None:
            from cocbot.pulp import judged
            from cocbot.pulp.states import con_failed as pulp_failure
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
        from cocbot.ui.pulp_text import state_lines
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
    from cocbot.ui.pulp_text import state_lines
    changes, old, new = out if out is not None else ((), None, None)
    text = render("s3_hourly_fails", lang, name=name, old=old, new=new) + state_lines(changes, lang)
    nxt = (StdDyingView(_owner_ctx(db_path, campaign_id, investigator_id, interaction, lang), campaign_id, investigator_id, name,
                        f"{key}:{roll.id}") if S.dying_added(changes) is not None else None)
    await post_followup(interaction, text, nxt)


class StdDyingView(_OnceView):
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
    """A standard 7e dying roll pressed on a view (its ctx, campaign_id, investigator_id, name, key; a _OnceView, so a
    Keeper may press it for the player): StdDyingView's button, and a Pulp dying post's Roll CON once
    the campaign plays standard 7e, which a plain /check CON is read as too (after_check). False: refused, said."""
    if S.DYING not in _held(view.ctx.db_path, view.campaign_id, view.investigator_id):
        await _say(interaction, render("s1_not_dying", view.ctx.lang, name=view.name))
        return False
    if await drop_stale(interaction, view):
        return True                                     # Dying no longer fitted; nothing rolled
    roll = await con_roll_for(view, interaction, view.campaign_id, view.investigator_id, dying_roll=True)
    if roll is None:
        return False
    await dying_roll(interaction, view.ctx.db_path, view.ctx.lang, view.campaign_id, view.investigator_id,
                     view.name, view.key, roll)
    return True


class StabilisedView(_OnceView):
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
            await _say(interaction, render("s3_not_stabilised", self.ctx.lang, name=self.name))
            return False
        if await drop_stale(interaction, self):
            return True                                 # Stabilised no longer fitted; nothing rolled
        box: dict = {}
        reason = render("s3_hourly_reason", actor_lang(self.ctx.db_path, interaction))[:200]

        def judge(svc, r) -> None:
            from cocbot.pulp import judged
            box["out"] = judged.judge(
                svc, r, judged.HOURLY, self.campaign_id, self.investigator_id,
                lambda: S7.stabilised_failed(svc, self.campaign_id, self.investigator_id, interaction.user.id, reason))
        roll = await con_roll_for(self, interaction, self.campaign_id, self.investigator_id, judge, dying_roll=True)
        if roll is None:
            return False
        await hourly_roll(interaction, self.ctx.db_path, self.ctx.lang, self.campaign_id, self.investigator_id,
                          self.name, self.key, roll, box["out"])
        return True


def _plain_con(roll) -> bool:
    return not (roll is None or roll.private or roll.campaign_id is None or roll.investigator_id is None
                or roll.rules.ruleset == "pulp" or roll.luck_scope != "campaign"
                or roll.subject_kind != "characteristic" or (roll.subject_key or "").upper() != "CON"
                or getattr(roll, "combined", None) is not None)     # never a combined roll


def judge_standard_dying(conn, roll):
    """As in Pulp, the roll and any death it causes commit together."""
    if not _plain_con(roll):
        return
    from cocbot.pulp import judged
    cid, iid = roll.campaign_id, roll.investigator_id
    svc = CampaignService(conn)
    if S.DYING in S.held(conn, cid, iid) and not S.unfit(svc, cid, iid)[0] and not judged.judged(conn, roll.id):
        judged.judge(svc, roll, judged.DYING, cid, iid, lambda: S.dying_failed(svc, cid, iid, roll.user_id))


def judge_standard_check(conn, roll, actor_id, lang):
    """Settle a typed CON check before releasing the lock that guarded its difficulty."""
    if not _plain_con(roll):
        return None
    from cocbot.pulp import judged
    cid, iid = roll.campaign_id, roll.investigator_id
    svc = CampaignService(conn)
    h = S.held(conn, cid, iid)
    if S.DYING not in h and S.STABILISED not in h:
        return None
    keys, hp, name = S.drop_unfit(svc, cid, iid, actor_id)
    if keys:
        return "stale", S.unfit_line(name, hp, keys, lang)
    if S.DYING in h:
        judged.judge(svc, roll, judged.DYING, cid, iid, lambda: S.dying_failed(svc, cid, iid, actor_id))
        return "dying", None
    from cocbot.preferences import get_language
    reason = render("s3_hourly_reason", get_language(conn, actor_id, None))[:200]
    return "hourly", judged.judge(svc, roll, judged.HOURLY, cid, iid,
                                  lambda: S7.stabilised_failed(svc, cid, iid, actor_id, reason))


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


# --- a day's rest ---------------------------------------------------------------------------------------------

def rest_text(res: WD.RestResult, keeper_id: object, lang: str, *, brief=False, low_mp=False) -> str:
    from cocbot.ui.pulp_text import state_lines
    if brief:
        lines = [render("tr2_rest", lang, day=res.day)]
        if res.rows and all(r.outcome == "full" for r in res.rows):
            lines.append(render("tr2_rest_none", lang))
    else:
        lines = [render("s3_rest_head", lang, day=res.day, keeper=mention(keeper_id)),
                 render("s3_rest_pulp_note" if res.pulp else "s3_rest_std_note", lang)]
    if low_mp:
        lines.append(render("tr2_mp", lang))
    for r in res.rows:
        if r.old == r.new and not (brief and r.outcome == "full"):
            lines.append("• " + render(f"s3_rest_row_{r.outcome}", lang, name=r.name, old=r.old, new=r.new, max=r.maximum))
        if getattr(r, "quick_off", False):          # Quick Healer not counted (Amnesia)
            lines.append(render("am_rest_quick_off", lang, name=r.name))
    if not res.rows:
        lines.append(render("s2_day_empty", lang))
    return "\n".join(lines) + state_lines(res.states, lang)


async def give_rest(db_path: str, interaction: discord.Interaction, lang: str, campaign_id: int,
                    day_event: Optional[int], question=None) -> bool:
    """The day's rest, for a Keeper of the campaign (the button's and /keeper rest's one path; day_event None: the
    latest day). Posted as the answer, split at a line when long. False: refused (said)."""
    ctx = Ctx(db_path=db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=lang,
              channel_id=getattr(interaction, "channel_id", None))
    with get_conn(db_path) as conn:
        keeper = CampaignService(conn).role_of(campaign_id, interaction.user.id) in KEEPER_ROLES
    if not keeper:
        await _say(interaction, f"⚠️ {render('nt_keeper_only', lang)}")
        return False
    try:
        with (question.answering(interaction, "rest") if question else get_conn(db_path)) as conn:
            res = WD.day_rest(conn, interaction.user.id, campaign_id, day_event, actor_lang(db_path, interaction))
        with get_conn(db_path) as conn:
            from apps.discord_bot.sanity_day_views import previous_rest, post_recovery, recovery_offers
            offers = recovery_offers(conn, ctx, campaign_id)
            since = previous_rest(conn, campaign_id, res.day)
            brief = since is not None
            remind = not brief or conn.execute(
                "SELECT 1 FROM campaign_events WHERE campaign_id=? AND event_id>? "
                "AND (kind='join' OR field='mp') LIMIT 1", (campaign_id, since)).fetchone()
            low_mp = remind and any(
                inv.mp is not None and inv.mp < (inv.derived().mp_max or 0)
                for inv in (e.investigator for e in CampaignService(conn).roster(interaction.user.id, campaign_id)))
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return False
    from apps.discord_bot.sanity_day_views import send_post
    await announcer.post(interaction, rest_text(res, interaction.user.id, lang, brief=brief, low_mp=low_mp))
    await post_recovery(interaction, offers)
    return True


class RestDayView(QuestionView):
    """/keeper day's post: "A day's rest", for the campaign's Keepers, once (/keeper rest gives the same rest)."""

    def __init__(self, db_path: str, lang: str, campaign_id: int, day_event: int):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.lang, self.campaign_id, self.day_event = db_path, lang, campaign_id, day_event
        self.message = None
        self.rest_button = discord.ui.Button(label=label("s3_btn_rest", lang, 80), emoji="🛏️",
                                             style=discord.ButtonStyle.primary, row=0)
        self.rest_button.callback = self._rest  # type: ignore[assignment]
        self.add_item(self.rest_button)
        self.ask(db_path, "rest", "keeper", amounts=("hp",), campaign=campaign_id, event=day_event)

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)

    async def _rest(self, interaction: discord.Interaction) -> None:
        if not await give_rest(self.db_path, interaction, self.lang, self.campaign_id, self.day_event, self):
            return
        self.rest_button.disabled = True
        self.stop()
        message = getattr(interaction, "message", None)
        if message is not None:
            try:
                await message.edit(view=self)
            except discord.HTTPException:
                log.warning("Could not disable A day's rest")


async def rest_command(db_path: str, interaction: discord.Interaction) -> None:
    """/keeper rest: in a campaign channel, a Keeper gives the latest game day's rest (as the button on /keeper day's
    post does, once per day)."""
    from apps.discord_bot.campaign_cog import _ctx
    ctx = _ctx(db_path, interaction)
    with get_conn(db_path) as conn:
        camp = CampaignService(conn).campaign_for_channel(getattr(interaction, "channel_id", None))
    if camp is None:
        await interaction.response.send_message(render("s3_rest_need_channel", ctx.lang), ephemeral=True)
        return
    await give_rest(db_path, interaction, ctx.lang, camp.id, None)


# --- a week's recovery ----------------------------------------------------------------------------------------

PER_MESSAGE = 25            # buttons one message holds (5 rows of 5)


def recovery_text(campaign_name: str, keeper_id: object, rows, pulp: bool, lang: str, left_out=()) -> str:
    """The post: each investigator due the week's roll, the rules, those left out and why, and (past one message's
    buttons) where the rest of the buttons are."""
    lines = [render("s3_rec_head", lang, campaign=campaign_name, keeper=mention(keeper_id))]
    for w in rows:
        lines.append("• " + render("s3_rec_row", lang, name=w.name, user=mention(w.user_id),
                                   hp="—" if w.hp is None else w.hp, max="—" if w.maximum is None else w.maximum))
    if not rows:
        lines.append(render("s3_rec_none_due" if left_out else "s3_rec_none_pulp" if pulp else "s3_rec_none", lang))
    else:
        lines.append(render("s3_rec_rules", lang))
    if left_out:
        if lang == "both":
            lines += [_left_line(left_out, c) for c in ("en", "zh")]
        else:
            lines.append(_left_line(left_out, lang))
    if len(rows) > PER_MESSAGE:
        lines.append(render("s3_rec_more", lang, n=len(rows) - PER_MESSAGE))
    return "\n".join(lines)


def _left_line(left_out, lang: str) -> str:
    who = ", ".join(render("s3_rec_left_one", lang, name=name, why=render(f"s3_rec_why_{why}", lang))
                    for name, why in left_out)
    return render("s3_rec_left_out", lang, who=who)


async def post_recovery_luck(interaction: discord.Interaction, rec, lang: str, pushed: bool = False) -> None:
    """After Luck on a roll, a week's recovery roll it was settles again from its final result (the dice the
    better result earns beyond the first); the public line says what changed. rec is what
    WD.luck_resettle wrote, in the Luck spend's own transaction (roll_views.LuckConfirmView); None: nothing to say."""
    from cocbot.ui.pulp_text import state_lines
    if rec is None:
        return
    text = render("b15j_rec_push" if pushed else "b14l_rec_luck", lang, name=rec.name, level=render(f"lvl_{rec.after.name}", lang),
                  dice=" + ".join(str(d) for d in rec.dice) or "0", gain=sum(rec.dice), old=rec.old, new=rec.new,
                  max=rec.maximum) + state_lines(rec.states, lang)
    try:
        await announcer.post(interaction, text, receipt=announcer.Receipt(interaction, fields={"hp", "condition"}))
    except discord.HTTPException:
        log.warning("Could not post a recovery's Luck line")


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


class RecoveryDiceView(QuestionView):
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
        offer = parent.buttons.get(investigator_id)
        if offer is not None:
            self.question_db = parent.db_path
            self.question_id = offer.question.question_id
            self.tag()
        else:
            self.ask(parent.db_path, "week", "opener", user=owner_id, amounts=("hp",), campaign=parent.campaign_id,
                     investigator=investigator_id, event=parent.post_event)

    async def _picked(self, interaction: discord.Interaction) -> None:
        values = getattr(self.select, "values", None) or []
        if not values:
            return
        bp = dict(WD.RECOVERY_DICE)[values[0]]
        p = self.parent
        ctx = Ctx(db_path=p.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id, lang=p.lang,
                  channel_id=getattr(interaction, "channel_id", None))
        # (Keeper Rulebook p. 121): the week's CON roll is the investigator's own CON check, stored and posted
        # with its Luck button (for its player, even when a Keeper pressed); what it heals follows its final result
        from apps.discord_bot.roll_views import CheckArgs, RequestGone, roll_embed, roll_view, run_check
        from cocbot.characters.check_target import CheckTargetError
        try:
            with self.answering(interaction, bp) as conn:
                WD.check_recovery(conn, interaction.user.id, p.campaign_id, p.post_event, self.investigator_id)
                player = CampaignService(conn)._participant(p.campaign_id, self.investigator_id).user_id
                _, out = run_check(p.db_path, player, interaction.guild_id, getattr(interaction, "channel_id", None),
                                   CheckArgs("CON", bonus_penalty=bp, talents=False), p.lang, None,
                                   pin=(p.campaign_id, self.investigator_id), judge_dying=False, tx=conn)
                res = WD.roll_recovery(conn, interaction.user.id, p.campaign_id, p.post_event, self.investigator_id,
                                       bp, actor_lang(p.db_path, interaction), roll=out.roll)
        except (CharacterError, CheckTargetError, RequestGone) as e:
            if isinstance(e, CharacterError):
                await reply_error(interaction, e, ctx)
            else:
                await interaction.response.send_message(render("b14l_rec_channel", p.lang), ephemeral=True)
            return
        self.stop()
        await interaction.response.edit_message(content=render("pp_posted", p.lang), view=None)
        from apps.discord_bot.sanity_day_views import send_parts
        roll = out.roll
        name = interaction.user.display_name
        view = roll_view(p.db_path, roll, name, p.lang)
        try:
            kwargs = {"embed": roll_embed(p.db_path, roll, name, p.lang), "allowed_mentions": discord.AllowedMentions.none()}
            if view is not None:
                kwargs["view"] = view
            changes = announcer.Receipt(interaction)
            kwargs["content"] = changes.with_text(result_text(res, p.lang))
            hold(view, await interaction.followup.send(**kwargs))
            changes.claim()
        except discord.HTTPException:
            log.warning("Could not post a recovery roll")
        await p.spent(self.investigator_id, res)


class RecoveryView(QuestionView):
    """/keeper recovery's post: "Roll recovery: <name>" per investigator due the roll (at most 25 on one message)."""

    def __init__(self, db_path: str, lang: str, campaign_id: int, post_event: int, rows: List[WD.Wounded]):
        super().__init__(timeout=PANEL_TIMEOUT)
        self.db_path, self.lang, self.campaign_id, self.post_event = db_path, lang, campaign_id, post_event
        self.rows = {w.investigator_id: w for w in rows}
        self.content = None
        self.message = None
        self.buttons = {}
        for n, w in enumerate(rows[:PER_MESSAGE]):
            b = discord.ui.Button(label=label("s3_btn_rec", lang, 80, name=w.name), emoji="🩹",
                                  style=discord.ButtonStyle.primary, row=n // 5)
            b.callback = self._press(w)  # type: ignore[assignment]
            mark = _held(db_path, campaign_id, w.investigator_id).get(S.MAJOR_WOUND)
            Decision(b).ask(db_path, "week", "either", user=w.user_id, campaign=campaign_id,
                            investigator=w.investigator_id, event=post_event,
                            condition=mark.condition_id if mark else None, amounts={"hp": w.hp},
                            prompt=render("s3_rec_ask", lang, name=w.name))
            self.buttons[w.investigator_id] = b
            self.add_item(b)

    async def on_timeout(self) -> None:
        from apps.discord_bot.pulp_next import drop_buttons
        await drop_buttons(self)

    def _press(self, w: WD.Wounded):
        async def cb(interaction: discord.Interaction) -> None:
            ctx = Ctx(db_path=self.db_path, owner_id=interaction.user.id, guild_id=interaction.guild_id,
                      lang=self.lang, channel_id=getattr(interaction, "channel_id", None))
            if self.content is None and getattr(interaction, "message", None) is not None:
                self.message = interaction.message
                self.content = getattr(self.message, "content", "")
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

    async def spent(self, investigator_id: int, res: WD.Recovery) -> None:
        b = self.buttons.get(investigator_id)
        if b is None:
            return
        b.disabled = True
        if self.message is not None:
            w = self.rows[investigator_id]
            before = render("s3_rec_row", self.lang, name=w.name, user=mention(w.user_id), hp=w.hp, max=w.maximum)
            cleared = any(c.key == S.MAJOR_WOUND and not c.added for c in res.states)
            code = "tr2_major_cleared" if cleared else "tr2_major_stays"
            status = {c: render(code, c) for c in ("en", "zh")}
            after = render("tr2_week_done", self.lang, name=res.name, hp=res.new, max=res.maximum, status=status)
            if len(self.rows) == 1 and self.content and before in self.content:
                self.content = after
            elif self.content and before in self.content:
                self.content = self.content.replace(before, after, 1)
            else:
                b.label = after[:80]
            try:
                await self.message.edit(view=self, allowed_mentions=discord.AllowedMentions.none(),
                                        **({"content": self.content} if self.content else {}))
            except discord.HTTPException:
                log.warning("Could not disable a Roll recovery button")


async def _post_recovery(db_path: str, first, rest, keeper_id: object, lang: str, camp) -> None:
    """Make the post (WD.post_recovery) and send it: the text split at a line when long, the first 25 buttons on its
    last message, each further 25 on a message of their own."""
    from apps.discord_bot.sanity_day_views import send_parts
    with get_conn(db_path) as conn:
        post = WD.post_recovery(conn, keeper_id, camp.id)
    rows = list(post.rows)
    text = recovery_text(camp.name, keeper_id, rows, post.pulp, lang, post.left_out)
    view = RecoveryView(db_path, lang, camp.id, post.event, rows) if rows else None
    none = discord.AllowedMentions.none()
    await send_parts(first, rest, text, view, allowed_mentions=none)
    chunks = [rows[i:i + PER_MESSAGE] for i in range(PER_MESSAGE, len(rows), PER_MESSAGE)]
    for n, chunk in enumerate(chunks, start=2):
        more = RecoveryView(db_path, lang, camp.id, post.event, chunk)
        await send_parts(rest, rest, render("s3_rec_part", lang, i=n, n=len(chunks) + 1), more, allowed_mentions=none)


async def recovery_command(db_path: str, interaction: discord.Interaction) -> None:
    """/keeper recovery: in a campaign channel, a Keeper posts the week's recovery rolls there. Posted again within
    twelve hours, it names the last post (when, by whom) and asks "Post it again" first."""
    from apps.discord_bot.campaign_cog import _ctx
    ctx = _ctx(db_path, interaction)
    channel = getattr(interaction, "channel_id", None)
    try:
        with get_conn(db_path) as conn:
            svc = CampaignService(conn)
            camp = svc.campaign_for_channel(channel)
            if camp is None:
                await interaction.response.send_message(render("s3_rec_need_channel", ctx.lang), ephemeral=True)
                return
            svc.require_keeper(interaction.user.id, camp.id)
            last = WD.last_recovery_post(conn, camp.id)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if last is None:
        try:
            await _post_recovery(db_path, interaction.response.send_message, interaction.followup.send,
                                 interaction.user.id, ctx.lang, camp)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
        return
    from apps.discord_bot.keeper_views import ConfirmView
    from apps.discord_bot.pulp_views import _close
    view: ConfirmView

    async def again(it: discord.Interaction) -> None:
        _close(view)
        try:
            await it.response.edit_message(content=render("pp_posted", ctx.lang), embed=None, view=None)
            await _post_recovery(db_path, it.followup.send, it.followup.send, it.user.id, ctx.lang, camp)
        except CharacterError as e:
            await it.followup.send(f"⚠️ {localize(e.args[0] if e.args else e, ctx.lang)}", ephemeral=True)

    async def cancel(it: discord.Interaction) -> None:
        _close(view)
        await it.response.edit_message(content=render("kp_cancelled", ctx.lang), embed=None, view=None)

    view = ConfirmView(ctx, again, cancel)
    view.confirm_button.label = label("s3_btn_rec_again", ctx.lang, 80)
    await interaction.response.send_message(recent_text(last, camp.name, ctx.lang), view=view, ephemeral=True,
                                            allowed_mentions=discord.AllowedMentions.none())


def recent_text(last, campaign: str, lang: str) -> str:
    """The question before a second recovery post within twelve hours: when (in the reader's own zone) and by whom."""
    from datetime import datetime, timezone
    at, who = last
    try:
        stamp = int(datetime.strptime(at, "%Y-%m-%dT%H:%M:%S.%fZ").replace(tzinfo=timezone.utc).timestamp())
        when, at_text = f"<t:{stamp}:R>", f"<t:{stamp}:f>"
    except ValueError:
        when, at_text = at, at
    return render("s3_rec_recent", lang, campaign=campaign, when=when, at=at_text, who=f"<@{who}>")


__all__ = ["MajorConView", "PER_MESSAGE", "RecoveryDiceView", "RecoveryView", "RestDayView", "StabilisedView",
           "StdDyingView", "std_dying_con", "actor_lang", "after_check", "con_due", "dying_roll", "give_rest", "heal_how", "hit_gone",
           "hourly_roll", "recent_text", "recovery_command", "recovery_text", "rest_command", "rest_text",
           "result_text", "std_view"]
