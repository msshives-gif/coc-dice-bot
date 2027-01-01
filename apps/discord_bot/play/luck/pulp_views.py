"""Discord flows for Pulp table actions: confirm privately, then post the outcome publicly.

Presentation only: every rule and number comes from PulpService / cocbot.pulp.rules, and the
texts from cocbot.ui.luck_text. The service request_id is the prompt's key: the id of the
interaction that opened the prompt (a next-round prompt derives its key from the prompt before
it), never the id of a button press, so a second press of one prompt returns the stored result
and changes nothing twice; the prompt's buttons are also disabled on the first press. Every
message is sent in parts instead of being cut, and a public post Discord refuses is never
reported as posted. A confirmation keeps its subject and charges the current balance.
"""
from __future__ import annotations

import logging
from typing import Awaitable, Callable, Optional
from dataclasses import asdict

import discord

from engine.discord import announcer, sheet_receipts, delivery, replies, roll_address

from apps.discord_bot.play.wounds.wound_followups import SanityRollView
from apps.discord_bot.posts.questions import Question
from apps.discord_bot.posts.waiting import finished_roll

from apps.discord_bot.posts.panels import Ctx, OwnedView, ConfirmView
from cocbot.campaigns.membership import Campaign
from cocbot.campaigns.service import CampaignService
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import label, render, Msg
from engine.rolling import dice
from cocbot.pulp.luck_preview import PulpExpectation
from cocbot.pulp.service import PulpService, SanityBout
from cocbot.rulesets import PULP
from cocbot.ui.luck_text import (
    confirm_text, needs_pulp_text, outcome_text, recent_recovery_text, recovery_table,
)
from cocbot.campaigns.questions import finish, check, get
from cocbot.campaigns.sanity_day import assess, pulp_san_event
from engine.storage.one_tx import one_tx
from cocbot.pulp import tough_guy as TG
from cocbot.pulp.tough_guy import latest_is_loss
from cocbot.pulp.states import dying_removed
from cocbot.pulp.conscious import already_back, fall, live_lift
from engine.table import audience

log = logging.getLogger(__name__)

NEXT_ROUND_SEP = ">r"          # a next-round prompt's key: the key of the prompt before it + ">r" + round


def rng():
    """The bot's dice source (tests feed it through engine.rolling.dice.set_rng)."""
    return dice.current_rng()


async def post_public(interaction: discord.Interaction, text: str, view: Optional[discord.ui.View] = None, *,
                      payment=None) -> bool:
    """A table event: non-ephemeral follow-ups in the channel, every part of ``text``. False when
    Discord refused a part (channel gone, no permission), so the caller can say so. ``view``: buttons on the
    last part."""
    status = await announcer.post(interaction, text, view, fallback=False, gm_subject=payment)
    return status is delivery.Status.DELIVERED


def close_confirmation(view: discord.ui.View) -> None:
    """A confirmation is answered once; its buttons are disabled and the view stops listening."""
    for item in view.children:
        if hasattr(item, "disabled"):
            item.disabled = True        # type: ignore[attr-defined]
    view.stop()


async def confirm_then_post(interaction: discord.Interaction, ctx: Ctx, prompt: str,
                            run: Callable[[PulpService, discord.Interaction, str], object],
                            outcome: Callable[..., str],
                            after: Optional[Callable[[object], Optional[discord.ui.View]]] = None, *,
                            request_key: Optional[str] = None,
                            poster: Optional[Callable[[discord.Interaction, str], Awaitable[bool]]] = None,
                            then: Optional[Callable[[object], Awaitable[None]]] = None,
                            confirm_label: Optional[str] = None, details=None, recovery=None) -> None:
    """Ephemeral prompt with Confirm/Cancel. Confirm runs ``run`` with the pressing interaction and the
    prompt's key (``request_key``, by default the id of ``interaction``, the one that opens the prompt).
    Then the private prompt becomes "done" (with the view ``after`` builds from the result, if any)
    and the outcome is posted publicly (never only in the private reply). A replay shows
    the stored outcome privately and posts nothing new. A refused public post turns the private reply
    into a notice with the outcome. ``then`` runs with a new (not replayed) result once it is posted.
    ``confirm_label``: the Confirm button's words, when they are not "Confirm" ("Run it again")."""
    key = request_key if request_key is not None else str(interaction.id)
    view: ConfirmView

    async def confirm(it: discord.Interaction) -> None:
        close_confirmation(view)
        try:
            with view.answering(it, "confirm", validate=validate_recovery if recovery else None) as conn:
                if details and details.get("source") and "parent" in details["source"]:
                    from cocbot.campaigns import questions
                    parent = details["source"]["parent"]
                    questions.check(conn, questions.get(conn, parent))
                    questions.finish(conn, parent, "answered", it.user.id, details["kind"])
                result = run(PulpService(conn), it, key)
                # A replay reads the complete stored receipt. The live post gets
                # balances from the outbox alongside the ruling.
                conn.receipt = outcome(result, archive=True)
                correction = ""
                if expect and result.luck_cost != expect["cost"]:
                    correction = "\n" + render("con1c_price", ctx.lang, old=expect["cost"], new=result.luck_cost)
                    conn.receipt += correction
        except RecoveryChanged:
            await keeper_luck_recovery(it, ctx, recovery[0], key)
            return
        except SanityBout as pending:
            await _ask_sanity_bout(it, ctx, pending, run, key, outcome, poster, details, view.question_id)
            if hasattr(interaction, "edit_original_response"):
                try:
                    await interaction.edit_original_response(view=None)
                except discord.HTTPException:
                    log.warning("Could not clear the private Sanity confirmation")
            return
        except CharacterError as e:
            from cocbot.campaigns.questions import receipt
            with get_conn(ctx.db_path) as conn:
                prior = receipt(conn, view.question_id, it.user.id)
            if prior:
                await replies.edit_private(it, f"{render('pp_replayed', ctx.lang)}\n{prior}", clear_embed=True,
                                           fallback=True)
                return
            await replies.reply_error(it, e, ctx.db_path)
            return
        text = conn.receipt
        if getattr(result, "replayed", False):
            await replies.edit_private(it, f"{render('pp_replayed', ctx.lang)}\n{text}", clear_embed=True,
                                       fallback=True)
            return
        text = outcome(result) + correction
        nxt = after(result) if after is not None else None
        prompt_edit = await replies.edit_private(it, render("pp_posted", ctx.lang), view=nxt, clear_embed=True)
        if not await (poster or post_public)(it, text):
            changes = sheet_receipts.Receipt()
            fallback = f"{render('pp_post_failed', ctx.lang)}\n{changes.with_text(text)}"
            if prompt_edit is None:
                # A partial public post may now be the interaction's original response.
                sent = await replies.private(it, fallback, view=nxt)
            else:
                sent = await replies.edit_private(it, fallback, view=nxt, clear_embed=True)
            if sent is not None:
                changes.claim(private=True)
        if then is not None:
            await then(result)

    def validate_recovery(conn, question):
        camp, seen, ruleset = recovery
        if CampaignService(conn).channel_rules(camp.id)[1].ruleset != ruleset:
            raise RecoveryChanged(Msg("pulp_changed"))
        latest = PulpService(conn).recent_recovery_event(campaign_id=camp.id)
        if latest and latest != seen:
            raise RecoveryChanged(recent_recovery_text(latest[:2], ctx.lang, campaign=camp.name))

    async def cancel(it: discord.Interaction) -> None:
        close_confirmation(view)
        await it.response.edit_message(content=render("kp_cancelled", ctx.lang), embed=None, view=None)

    view = ConfirmView(ctx, confirm, cancel)
    expect = details.get("expect") if details else None
    view.ask(ctx.db_path, "spend" if expect else "campaign.luck", "opener" if expect else "opener_keeper", user=ctx.owner_id, channel=ctx.channel_id, prompt=prompt,
             data=details or dict(request=key),
             investigator=expect["investigator_id"] if expect else None,
             campaign=expect["campaign_id"] if expect else details["campaign"],
             premises={"hp": 0} if expect and details.get("at_zero") else None,
             amounts={"luck": expect["luck"]} if expect else None)
    if confirm_label is not None:
        view.confirm_button.label = confirm_label
    embed = discord.Embed(description=prompt, color=discord.Color.gold())   # measured within EMBED_LIMIT
    await interaction.response.send_message(embed=embed, view=view, ephemeral=True)


def restore_sanity_bout(conn, db, q, lang):
    from apps.discord_bot.play.sanity.bout_gate import BoutQuestionView, TypedLoss
    from apps.discord_bot.play.sanity.sanity_day_views import follow, with_lines
    data = q["snapshot"]["data"]
    spend, owner = data["spend"], data["actor"]
    cid, iid = q["campaign_id"], q["investigator_id"]
    channel, guild = data["channel"], data["guild"]
    hero = PulpService(conn).acting_hero(owner, guild, channel, bound=iid)

    def write(tx, over):
        check(tx, get(tx, data["parent"]))
        finish(tx, data["parent"], "answered", owner, "over" if over else "still")
        if over:
            result = PulpService(tx).halve_sanity(owner, spend["loss"], spend["resilient"],
                      halve=spend["halve"], guild_id=guild, channel_id=channel,
                      request_id=spend["request"], expect=PulpExpectation(**spend["expect"]))
            news = assess(tx, owner, cid, iid, pulp_san_event(tx, result.event_id), lang)
            return result, news

    async def post(it, out, said):
        if out is None:
            return await post_public(it, said)
        result, news = out
        lines, view, news = follow(db, owner, cid, iid, None, lang, assessed=news)
        text = outcome_text(result, lang, hero.ctx.campaign.name, tuple(hero.inv.talents), insanity_line=news is None)
        await post_public(it, said + "\n" + with_lines(text, lines), view=view)

    entry = TypedLoss(db, lang, data["name"], write, post, campaign_id=cid, investigator_id=iid,
                      player_id=owner, expected_bout=q["bout_id"], details=data)
    return BoutQuestionView(entry, cid, q["bout_id"], data["name"])


async def _ask_sanity_bout(player, ctx, pending, run, key, outcome, poster, details, parent):
    """The Keeper answers in the channel. The spend still belongs to the player and the original confirmation."""
    from apps.discord_bot.play.sanity.bout_gate import TypedLoss, ask_typed_bout

    def write(conn, over):
        finish(conn, parent, "answered", player.user.id, "over" if over else "still")
        return run(PulpService(conn), player, key) if over else None

    async def post(press, result, said):
        if result is None:
            await post_public(press, said)
        else:
            text = said + "\n" + outcome(result)
            if not await (poster or post_public)(press, text):
                await replies.private(press, render("pp_post_failed", ctx.lang) + "\n" + text)

    entry = TypedLoss(ctx.db_path, ctx.lang, pending.name, write, post, campaign_id=pending.campaign_id,
                      investigator_id=pending.investigator_id, player_id=player.user.id, expected_bout=pending.bout[0],
                      details=dict(spend=details, parent=parent, name=pending.name, actor=player.user.id,
                                   channel=ctx.channel_id, guild=ctx.guild_id))
    await ask_typed_bout(player, entry, pending.campaign_id, pending.bout, str(pending.loss), public=True)


# --- Luck spends (docs/PULP.md 2.2-2.6, talents 1.8) ---------------------------------------------

async def start_spend(interaction: discord.Interaction, ctx: Ctx, kind: str, *, loss: int = 0, resilient: int = 0,
                      round_number: int = 0, talent_key: str = "", request_key: Optional[str] = None,
                      halve: bool = True, then: Optional[Callable[[object], Awaitable[None]]] = None,
                      still: Optional[Callable[[object], object]] = None, actor: Optional[object] = None,
                      receipt: bool = True, in_tx: Optional[Callable[[object, int], None]] = None,
                      source=None, restore=None, hit_receipt=None, bound=None) -> bool:
    """One Luck action: the private confirmation from ``PulpService.preview`` (refused there when the
    action would be refused), then Confirm runs the action with the prompt's key as request_id
    (``request_key``, by default the id of ``interaction``). False: refused, no prompt shown. ``still`` (Avoid death,
    Stay conscious from a button): read at Confirm inside the spend's transaction; a Msg refuses, spending nothing.
    ``actor``: whose spend it is when not the presser's (a Keeper pressing Tough Guy on a hit's post
    for the hero's player: the player's spend, as a Keeper's CON press is the player's roll); ``receipt`` False: no
    Enter the damage (the hit's own post takes the points off). ``in_tx`` (talent spends): run at Confirm
    inside the spend's transaction with the payment's event; a refusal there spends nothing."""
    guild, channel = interaction.guild_id, getattr(interaction, "channel_id", None)
    who = interaction.user.id if actor is None else actor
    key = request_key if request_key is not None else str(interaction.id)
    try:
        with get_conn(ctx.db_path) as conn:
            svc = PulpService(conn)
            bound = (restore or {}).get("investigator_id", bound)
            hero = svc.acting_hero(who, guild, channel, bound=bound)
            if bound is not None and hero.inv.id != bound:
                raise InvalidState(Msg("pulp_changed"))
            camp = hero.ctx.campaign.name if hero.ctx is not None else None
            if hero.rules.ruleset != PULP and kind != "stay_conscious":
                # staying conscious with Luck is an optional 7e rule too (Keeper Rulebook p. 125): the preview
                # below allows it, or refuses it while the campaign's Luck spending is off
                await replies.private(interaction, needs_pulp_text(hero.inv, camp, ctx.lang))
                return False
            # a prompt keyed by a button (request_key) is opened at its moment: no warning lines
            plan = svc.preview(who, kind, guild, channel, loss=loss, use_resilient=resilient,
                               round_number=round_number, talent_key=talent_key, halve=halve,
                               warn=request_key is None, bound=bound)
            held = tuple(hero.inv.talents)      # manual parts at the Sanity loss (Hardened)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return False
    prompt = confirm_text(plan, ctx.lang, held)
    expect = plan.expected()
    if restore:
        expect = PulpExpectation(**restore)
    details = dict(request=key, expect=asdict(expect), guild=guild, actor=actor, kind=kind, loss=loss,
                   resilient=resilient, round_number=round_number, talent_key=talent_key, halve=halve,
                   receipt=receipt, source=source, at_zero=kind == "avoid_death" and plan.hp == 0)

    def run(svc: PulpService, it: discord.Interaction, request_id: str):
        where = dict(guild_id=guild, channel_id=channel, request_id=request_id, expect=expect)
        uid = it.user.id if actor is None else actor
        if kind == "scratch":
            return svc.scratch(uid, rng(), **where)
        if kind == "avoid_death":
            return svc.avoid_death(uid, rng(), still=still, **where)
        if kind == "ignore_fumble":
            return svc.ignore_fumble(uid, still=still, **where)
        if kind == "halve_sanity":
            with one_tx(svc.conn) as tx:
                res = PulpService(tx).halve_sanity(uid, loss, resilient, halve=halve, **where)
                if res.campaign_id is not None and not res.replayed and res.san_after < res.san_before:
                    box["news"] = assess(tx, uid, res.campaign_id, res.investigator_id,
                                         pulp_san_event(tx, res.event_id), ctx.lang)
                return res
        if kind == "stay_conscious":
            return svc.stay_conscious(uid, round_number, still=still, **where)
        res = svc.talent_spend(uid, talent_key, in_tx=in_tx, **where)
        if soak and hero.ctx and not res.replayed:
            from apps.discord_bot.posts.waiting import Payment
            hit["payment"] = Payment(hero.ctx.campaign.id, hero.inv.id, res.event_id)
        return res

    after = None
    poster = None
    if kind == "stay_conscious":    # the next round and Falls unconscious go on the public post
        rounds: dict = {}

        def after(res):            # noqa: F811 - nothing on the private reply; the view goes with the post
            rounds["view"] = NextRoundView(ctx, res, key)
            return None

        async def poster(it: discord.Interaction, text: str) -> bool:
            return await post_public(it, text, view=rounds.get("view"))
    from apps.discord_bot.play.combat.soak_views import SoakView, damage_allowance
    hit = {}
    soak = damage_allowance(talent_key) if kind == "talent_spend" else 0
    if soak and receipt:            # Tough Guy: the receipt carries "Enter the damage"
        after = lambda res: SoakView(ctx, soak, key, getattr(res, "event_id", None), bound=res.investigator_id)  # noqa: E731
    outcome = lambda res, archive=False: outcome_text(res, ctx.lang, camp, held, archive=archive)  # noqa: E731
    if soak and not receipt:        # paid on the hit's own post, which takes the points off
        # no "press Enter the damage" step here (the hit's own post does it)
        prompt = confirm_text(plan, ctx.lang, held, manual=False) + "\n\n" + render("b15t_on_post", ctx.lang)

        def outcome(res, archive=False):
            if not archive and hit_receipt:
                combined = hit_receipt()
                if combined:
                    text, hit["view"] = combined
                    return text
            return (f"{outcome_text(res, ctx.lang, camp, held, manual=False, archive=archive)}\n"
                    f"{render('b15t_on_post', ctx.lang)}")

    if soak:
        async def poster(it, text):
            return await post_public(it, text, view=hit.get("view"), payment=hit.get("payment"))
    if soak and receipt and in_tx is None and hero.ctx is not None:   # one payment open at a time
        cid_, iid_, name_ = hero.ctx.campaign.id, hero.inv.id, hero.inv.name
        with get_conn(ctx.db_path) as conn:
            if TG.open_payment(conn, cid_, iid_) is not None:
                await replies.private(interaction, f"⚠️ {render('b15t_open_now', ctx.lang, name=name_)}")
                return False

        def in_tx(conn, event_id: int) -> None:     # noqa: F811 - read again at Confirm
            before = TG.payment(conn, cid_, iid_, before=event_id)
            if before is not None and before.left > 0:
                raise InvalidState(Msg("b15t_open_now", name=name_))
    if soak and receipt and hero.ctx is not None:   # a hit already applied: its own post's buttons
        with get_conn(ctx.db_path) as conn:
            if latest_is_loss(conn, hero.ctx.campaign.id, hero.inv.id):
                prompt += "\n\n" + render("b15t_tg_applied", ctx.lang)
    if kind == "avoid_death":       # a Sanity roll follows; the post carries "Roll Sanity"
        outcome = lambda res, archive=False: f"{outcome_text(res, ctx.lang, camp, held, archive=archive)}\n{render('nb_cheat_death_san', ctx.lang)}"  # noqa: E731

        async def poster(it: discord.Interaction, text: str) -> bool:
            return await post_public(it, text, view=SanityRollView(ctx, (hero.inv.id, hero.inv.name)))
    if kind == "scratch" and hero.ctx is not None:     # (pp. 61, 66-67): back from dying, a Sanity roll
        saved: dict = {}

        def outcome(res, archive=False) -> str:          # noqa: F811 - the scratch's outcome, with the near-death Sanity roll
            text = outcome_text(res, ctx.lang, camp, held, archive=archive)
            if dying_removed(getattr(res, "states", ()) or ()):
                if not archive:
                    saved["view"] = SanityRollView(ctx, (hero.inv.id, hero.inv.name))
                text += "\n" + render("sw_w_saved_san", ctx.lang, name=hero.inv.name)
            return text

        async def poster(it: discord.Interaction, text: str) -> bool:
            return await post_public(it, text, view=saved.get("view"))
    if kind == "halve_sanity" and hero.ctx is not None:
        # in a campaign, the loss's post carries the day's total, any insanity and Roll INT (sanity_day_views)
        from apps.discord_bot.play.sanity.sanity_day_views import follow, with_lines
        box: dict = {}

        def outcome(res, archive=False) -> str:          # noqa: F811 - the campaign's form of the outcome above
            if "follow" not in box:
                box["follow"] = follow(ctx.db_path, who, res.campaign_id, res.investigator_id, None,
                                       ctx.lang, assessed=box.get("news") if not res.replayed else None)
            lines, view, news = box["follow"]
            box["view"] = view
            return with_lines(outcome_text(res, ctx.lang, camp, held, insanity_line=news is None, archive=archive), lines)

        async def poster(it: discord.Interaction, text: str) -> bool:
            return await post_public(it, text, view=box.get("view"))
    await confirm_then_post(interaction, ctx, prompt, run, outcome, after, request_key=key, poster=poster, then=then, details=details)
    return True


class NextRoundView(Question, OwnedView):
    """After staying conscious for round n: one button for round n + 1 at the cost the service
    returned (docs/PULP.md 2.6). It opens the usual confirmation, whose key comes from
    the prompt that produced this result: pressing the button twice reopens the same prompt key,
    so round n + 1 is charged at most once. The button works once."""

    def __init__(self, ctx: Ctx, result, parent_key: str):
        super().__init__(ctx)
        # the hero this is for, read again at the press and at Confirm (wound_followups.conscious_gone_in)
        self.hero = (getattr(result, "campaign_id", None), getattr(result, "investigator_id", None),
                     getattr(result, "investigator_name", None) or "?")
        self.next_round = int(result.round_number) + 1
        self.cost = getattr(result, "next_round_cost", None)
        self.request_key = f"{parent_key}{NEXT_ROUND_SEP}{self.next_round}"
        self.message = None             # the public post it is on (post_public holds it)
        b = discord.ui.Button(label=label("pp_btn_next_round", ctx.lang, 80, round=self.next_round,
                                          cost=result.next_round_cost),
                              emoji="💪", style=discord.ButtonStyle.primary)
        b.callback = self._next  # type: ignore[assignment]
        self.next_button = b
        self.add_item(b)
        self.fall_button = None
        if self.hero[0] is not None:    # in a campaign the lifted mark comes back when paying stops
            f = discord.ui.Button(label=label("sw_w_btn_fall", ctx.lang, 80), emoji="😵",
                                  style=discord.ButtonStyle.secondary)
            f.callback = self._fall  # type: ignore[assignment]
            self.fall_button = f
            self.add_item(f)
        self.ask(ctx.db_path, "round", "either", user=ctx.owner_id, campaign=self.hero[0],
                 investigator=self.hero[1], channel=ctx.channel_id, data=dict(name=self.hero[2], key=parent_key,
                 number=self.next_round, cost=self.cost, guild=ctx.guild_id))

    async def interaction_check(self, interaction: discord.Interaction) -> bool:
        """The player's view; in a campaign a Keeper or assistant may press Falls unconscious too (each callback then
        checks who pressed)."""
        if self.fall_button is None:
            return await super().interaction_check(interaction)
        return True

    async def _fall(self, interaction: discord.Interaction) -> None:
        """The hero stops paying Luck: the Unconscious mark the rounds lifted is put back, with a public
        line (cocbot.pulp.conscious.fall)."""
        if not await replies.admit(interaction, audience.ACTOR_OR_GM, audience.About(
                campaign=self.hero[0], actor=self.ctx.owner_id, name=self.hero[2]), self.ctx.db_path):
            return
        try:
            with self.answering(interaction, "fall"):
                text = self._fall_text(interaction.user.id)
        except CharacterError as exc:
            await replies.reply_error(interaction, exc, self.ctx.db_path)
            return
        close_confirmation(self)
        await announcer.post(interaction, text)
        await self._drop(getattr(interaction, "message", None))

    def _fall_text(self, actor_id) -> str:
        """Put the lifted mark back (cocbot.pulp.conscious.fall) and say what happened; a mark an
        earlier press already put back is said so."""
        from apps.discord_bot.play.wounds.wound_followups import write_states
        cid, iid, name = self.hero
        with get_conn(self.ctx.db_path) as conn:
            again = already_back(conn, cid, iid)
        if again:
            return render("fx12a_fell_already", self.ctx.lang, name=name)
        changes, back = write_states(self.ctx.db_path, lambda svc: fall(svc, cid, iid, actor_id))
        return render("sw_w_fell" if back else "sw_w_fell_gone", self.ctx.lang, name=name)

    async def _drop(self, message) -> None:
        """This post's buttons removed (the round was paid on, or the hero fell)."""
        for m in {id(x): x for x in (message, self.message) if x is not None}.values():
            try:
                # After a private payment confirmation only the held public address may remain.
                path, channel = self.ctx.db_path, self.ctx.channel_id
                async with delivery.edit_lock(path, channel, getattr(m, "id", None)):
                    post = await roll_address.read_for_edit(m, channel)
                    if channel is not None:
                        with get_conn(path) as tx:
                            sheet_receipts.guard_link(tx, channel)
                    await m.edit(view=None, allowed_mentions=discord.AllowedMentions.none(),
                                 **finished_roll(post, "wl_round"))
            except (OSError, discord.HTTPException):
                log.warning("Could not remove the next-round buttons")

    def _still(self, conn):
        from apps.discord_bot.play.wounds.wound_followups import conscious_gone_in
        return conscious_gone_in(conn, *self.hero)

    async def _next(self, interaction: discord.Interaction) -> None:
        if not await replies.admit(interaction, audience.ACTOR, audience.About(actor=self.ctx.owner_id,
                                                                            name=self.hero[2]), self.ctx.db_path):
            return
        cid, iid, name = self.hero
        with get_conn(self.ctx.db_path) as conn:
            why = self._still(conn)
            lifted = None if cid is None or iid is None else live_lift(conn, cid, iid)

        def still(conn):                # at Confirm, the round is still on offer (no Falls unconscious since)
            gone = self._still(conn)
            if gone is None and lifted is not None and live_lift(conn, cid, iid) != lifted:
                return Msg("fx12c_round_gone", name=name)
            return gone
        if why is not None:             # unconscious, dying, dead or at 0 now: refused, no Luck spent
            await replies.reply_error(interaction, InvalidState(why), self.ctx.db_path)
            return
        short = self._short()
        if short is not None:           # the round cannot be paid: said, and the mark goes back
            cid, iid, name = self.hero
            try:
                with self.answering(interaction, "fall"):
                    text = render("fx12a_cannot_pay", self.ctx.lang, name=name, round=self.next_round,
                                  cost=self.cost, luck=short) + "\n" + self._fall_text(interaction.user.id)
            except CharacterError as exc:
                await replies.reply_error(interaction, exc, self.ctx.db_path)
                return
            close_confirmation(self)
            await interaction.response.send_message(text, allowed_mentions=discord.AllowedMentions.none())
            await self._drop(getattr(interaction, "message", None))
            return

        async def paid(_res) -> None:   # only a round paid closes this post (Cancel leaves it)
            close_confirmation(self)
            await self._drop(self.message)
        await start_spend(interaction, self.ctx, "stay_conscious", round_number=self.next_round, bound=iid,
                          request_key=self.request_key, still=still, then=paid, source=dict(parent=self.question_id, lift=lifted))

    def _short(self) -> Optional[int]:
        """In a campaign, the hero's Luck when it is less than the next round's cost (None: it
        can be paid, or this is not known here and the spend decides)."""
        cid, iid, _name = self.hero
        if cid is None or iid is None or self.cost is None:
            return None
        with get_conn(self.ctx.db_path) as conn:
            luck = CampaignService(conn).participant_luck(cid, iid, self.ctx.owner_id)
        return int(luck) if luck is not None and int(luck) < int(self.cost) else None


class RecoveryChanged(InvalidState):
    """The Keeper needs to see the current rule or a more recent recovery."""


async def keeper_luck_recovery(interaction: discord.Interaction, ctx: Ctx, camp: Campaign, request=None) -> None:
    """/keeper luck_recovery: Keeper roles only (checked before the prompt, and by the service
    again on Confirm); one table of results posted in the channel (docs/PULP.md 2.9; each hero's change
    is in the history). A standard 7e campaign rolls the 7e recovery (docs/CAMPAIGNS.md) when Luck spending
    is on; a recovery made for the campaign in the last twelve hours is named first and Confirm reads "Run it again"."""
    try:
        with get_conn(ctx.db_path) as conn:
            svc = CampaignService(conn)
            svc.require_keeper(interaction.user.id, camp.id)
            _, rules = svc.channel_rules(camp.id)
            last = PulpService(conn).recent_recovery_event(campaign_id=camp.id)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    standard = rules.ruleset != PULP           # a standard 7e campaign rolls the 7e recovery
    if standard and not rules.luck_spending:
        await replies.private(interaction, render("lk_recover_off", ctx.lang))
        return
    prompt = render("lk_kp_recover_confirm" if standard else "pp_kp_recover_confirm", ctx.lang, campaign=camp.name)
    if last is not None:
        prompt = f"{recent_recovery_text(last[:2], ctx.lang, campaign=camp.name)}\n\n{prompt}"

    def run(svc: PulpService, it: discord.Interaction, request_id: str):
        return svc.recover_luck_campaign(it.user.id, camp.id, rng(), request_id=request_id)

    await confirm_then_post(interaction, ctx, prompt, run,
                            lambda rec, archive=False: recovery_table(rec, camp.name, ctx.lang, standard=standard, archive=archive),
                            request_key=request, details=dict(campaign=camp.id, guild=ctx.guild_id, request=request or str(interaction.id)),
                            recovery=(camp, last, rules.ruleset),
                            confirm_label=None if last is None else label("lk_btn_again", ctx.lang, 80))


__all__ = ["NEXT_ROUND_SEP", "NextRoundView", "confirm_then_post", "keeper_luck_recovery", "post_public", "rng",
           "start_spend", "close_confirmation", "restore_sanity_bout"]
