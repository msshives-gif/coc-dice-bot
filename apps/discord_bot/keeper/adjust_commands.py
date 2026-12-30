"""Campaign adjustments use one writer. Only explicit quiet changes stay private."""
from __future__ import annotations

import asyncio
import logging
from collections import Counter
from typing import Optional
from types import SimpleNamespace

import discord

from apps.discord_bot.campaigns.campaign_context import campaign_command_context
from engine.discord import replies, tasks
from apps.discord_bot.posts.questions import fresh_recipients
from apps.discord_bot.play.wounds.adjust_post import post_adjustment
from discord import app_commands

from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.keeper.magic_point_shortfall import ask_magic
from cocbot.campaigns.questions import absolute_values
from cocbot.campaigns.quick_adjust import find_investigator, keeper_adjust, player_adjust, quick_adjust
from cocbot.campaigns.membership import KEEPER_ROLES
from cocbot.campaigns.records import resource_value
from cocbot.campaigns.service import CampaignService
from cocbot.characters.collection import suggestion_name, suggestions
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.text.i18n import label, render, Msg
from engine.storage.one_tx import Shared, one_tx
from engine.table.console_text import mention
from engine.text.post_text import escape_markdown
from cocbot.campaigns.sanity_bouts import typed_loss_bout, end_bout
from engine.rolling.adjust import parse_adjust
from cocbot.ui.keeper_text import resource_name
from cocbot.campaigns.hits import typed_questions, seen, zero_stamp as stamp
from cocbot.campaigns.sanity_day import assess

log = logging.getLogger(__name__)

ADJUST_CONFIRM_PREFIX = "tr3_adjust"  # Expiry only. Older posts keep the same custom id.

DESCRIBE = {key: render("tr3_adjust_desc", "en", field=key.upper()) for key in ("hp", "mp", "san", "luck")}
DESCRIBE["reason"] = render("tr3_reason", "en")


def _pending_details(lang, short, targets, reason):
    lines = []
    if short:
        lines.append(render("fx18f3_cost", lang, short=short))
    elif targets.get("mp", 0) < 0:
        lines.append(render("fx18f3_stop", lang))
    why = CampaignService.clean_reason(reason)
    if why:
        lines.append(f"_{escape_markdown(discord.utils.escape_mentions(why))}_")
    return "".join("\n" + line for line in lines)


def hit_choice(conn, ctx, interaction, cid, inv, raw, write, post, *, private=False, short=0, reason=None,
               bout=None, origin=None):
    """Keep the whole typed entry behind the hit decision, including any other fields."""
    from apps.discord_bot.play.wounds.hit_resistance import HitChoice
    from apps.discord_bot.play.wounds.zero_hit import ZeroChoice
    hits, damage, cost = typed_questions(conn, cid, inv, raw, short)
    if not (hits or damage or cost):
        return None
    given = {k: v.strip().replace(" ", "") for k, v in raw.items() if (v or "").strip()}
    seen = {k: resource_value(inv, k) for k in given}
    seen["hp"] = inv.hp  # paying a shortfall writes HP even without a typed HP change
    targets = parse_adjust(given, seen)
    fields = ", ".join(f"{resource_name(k, ctx.lang)} {v}" for k, v in given.items())
    fields += _pending_details(ctx.lang, short, targets, reason)

    def validate(tx, live):
        if not bout and typed_loss_bout(tx, cid, inv.id, raw.get("san")):
            raise InvalidState(Msg("con1c_bout"))
        if hits:
            from apps.discord_bot.keeper.magic_point_shortfall import shortfall
            current = shortfall(raw, live) if short else 0
            now = typed_questions(tx, cid, live, raw, current)[0]
            if len(now) != len(hits) or (view.projected and live.hp == 0):
                raise InvalidState(Msg("con1c_zero"))
            return now

    if hits:
        view = ZeroChoice(ctx.db_path, ctx.lang, inv, cid, interaction.id, hits, stamp(conn, cid, inv.id),
                          lambda tx: write(tx, raw), post, private=private, validate=validate,
                          projected=inv.hp != 0)
        view.ask(ctx.db_path, "typed.zero", "keeper", campaign=cid, investigator=inv.id, channel=ctx.channel_id,
                 premises={"hp": 0} if not view.projected else None,
                 user=inv.owner_user_id, typed=(raw, seen), data=dict(raw=raw, reason=reason, request=interaction.id,
                 actor=ctx.owner_id, short=short, private=private, guild=ctx.guild_id, origin=origin,
                 hits=hits, stamp=view.seen, projected=view.projected), bout=bout[0] if bout else None,
                 tx=conn if isinstance(conn, Shared) or conn.in_transaction else None)
        return view, view.prompt() + "\n" + fields

    def resolve(tx, live, reduce):
        validate(tx, live)
        return write(tx, raw, reduce=reduce)

    view = HitChoice(ctx.db_path, ctx.lang, inv, cid, interaction.id, resolve, post, private=private)
    view.ask(ctx.db_path, "typed.resist", "either", campaign=cid, investigator=inv.id, channel=ctx.channel_id,
             user=inv.owner_user_id, typed=(raw, seen), data=dict(raw=raw, reason=reason, request=interaction.id,
             actor=ctx.owner_id, short=short, private=private, guild=ctx.guild_id, origin=origin), bout=bout[0] if bout else None,
             tx=conn if isinstance(conn, Shared) or conn.in_transaction else None)
    text = view.prompt(f"{damage} + {cost}" if damage and cost else damage or cost)
    if damage and cost:
        text += "\n" + render("fx18f3_both", ctx.lang)
    return view, text + "\n" + fields


async def typed_hit(ctx, interaction, cid, inv, raw, reason, *, keeper=False, quiet=False, console=False, bout=None):
    actor = interaction.user.id
    with get_conn(ctx.db_path) as conn:
        public = not quiet

        def write(tx, values, **options):
            result = (keeper_adjust(tx, actor, cid, inv.id, values, reason, quiet, **options) if keeper else
                      player_adjust(tx, actor, ctx.channel_id, values, reason, **options))
            if result.investigator.id != inv.id or result.campaign.id != cid:
                raise InvalidState(Msg("pulp_changed"))
            return assess_sanity_loss(tx, actor, result, ctx.lang)

        async def post(it, out, note):
            result, news = out
            if not result.changes:
                await it.response.send_message(note + "\n" + render("fx18p_zero", ctx.lang), ephemeral=not public)
                return
            await post_adjustment(ctx.db_path, it, result, ctx.lang, public, actor=actor, assessed=news, said=note or None,
                        console=console)

        origin = dict(keeper=keeper, quiet=quiet, console=console)
        if bout:
            offer = any(typed_questions(conn, cid, inv, raw, 0))
        else:
            offer = hit_choice(conn, ctx, interaction, cid, inv, raw, write, post, private=not public,
                               reason=reason, origin=origin)
    if not offer:
        return False
    if bout:
        # A mixed Keeper form uses the same question and the same stale-form checks.
        await ask_adjustment_bout(ctx.db_path, interaction, ctx, cid, inv.id, inv.owner_user_id, inv.name, bout, raw,
                        lambda tx, over, v=raw, **kw: write(tx, _without_san(v, over), **kw), post,
                        public=False, private_hit=not public, reason=reason, origin=origin)
        return True
    view, text = offer
    if console:
        await view.present(interaction, text, ephemeral=not public)
    else:
        await replies.send_parts(None, None, text, view, ephemeral=not public, ping_it=interaction,
                                 notify=fresh_recipients(view) if public else ())
    return True


async def player_command(db_path: str, interaction: discord.Interaction, hp: Optional[str], mp: Optional[str],
                         san: Optional[str], luck: Optional[str], reason: Optional[str], *, confirmed=None) -> Optional[str]:
    ctx = campaign_command_context(db_path, interaction)
    raw = {"hp": hp, "mp": mp, "san": san, "luck": luck}
    user, channel = interaction.user.id, getattr(interaction, "channel_id", None)
    found = None
    with get_conn(db_path) as conn:             # a Sanity loss during a bout asks first
        here = CampaignService(conn).context(user, channel)
        if here is not None:
            found = typed_loss_bout(conn, here.campaign.id, here.investigator.id, san)
    current = seen(here.investigator, raw) if here else {}
    expected = absolute_values(raw, current)
    snapshot = (here.campaign.id, here.investigator.id, expected) if here else None
    if confirmed is not None and snapshot != confirmed:
        return "sfb_set_stale"  # The button replaces its own prompt with this refusal.
    if expected and confirmed is None:
        try:
            targets = parse_adjust(raw, current)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        if any(old is not None and targets[k] < old for k, old in expected.items()):
            from apps.discord_bot.posts.panels import ConfirmView

            closed = "tr3_adjust_expired"

            async def cancel(it):
                nonlocal closed
                if view.is_finished():
                    return await replies.private(it, render(closed, ctx.lang))
                closed = "kp_cancelled"
                view.stop()
                await it.response.edit_message(content=render(closed, ctx.lang), view=None)

            async def accept(it):
                nonlocal closed
                if view.is_finished():
                    return await replies.private(it, render(closed, ctx.lang))
                closed = "sfb_already_set"
                view.stop()
                refusal = await player_command(db_path, it, **raw, reason=reason, confirmed=snapshot)
                if refusal:
                    closed = refusal
                    await it.response.edit_message(content=render(closed, ctx.lang), view=None)
                elif it.message is not None:
                    # Acknowledge Set on its private prompt before the outbox posts
                    # the change. A ruling may already have answered the press.
                    edit = interaction.edit_original_response if it.response.is_done() else it.response.edit_message
                    await edit(content=render("tr3_set_requested", ctx.lang), view=None)

            view = ConfirmView(ctx, accept, cancel)
            view.confirm_button.custom_id = f"{ADJUST_CONFIRM_PREFIX}:{interaction.id}:set"
            view.cancel_button.custom_id = f"{ADJUST_CONFIRM_PREFIX}:{interaction.id}:cancel"
            view.confirm_button.label = label("tr3_set", ctx.lang, 80)
            lines = []
            for k, target in targets.items():
                field = resource_name(k, ctx.lang)
                if k not in expected:
                    lines.append(f"{field} {target - current[k]:+d}")
                    continue
                old = expected[k]
                lines.append(render("tr3_set_prompt", ctx.lang, field=field, new=target, old=old))
                if old is not None and 0 < target < old:
                    lines.append(render("tr3_spend", ctx.lang, field=field, n=target))
            await replies.private(interaction, "\n".join(lines), view=view)
            return
    if not here and hp:
        from apps.discord_bot.play.wounds.zero_hit import personal_offer
        try:
            with get_conn(db_path) as conn:
                personal = (personal_offer(conn, ctx, interaction, raw)
                            if CampaignService(conn).campaign_for_channel(channel) is None else None)
        except CharacterError as e:
            await replies.reply_error(interaction, e, ctx.db_path)
            return
        if personal:
            await replies.private(interaction, personal.prompt(), view=personal)
            return
    if here and await ask_magic(interaction, ctx, here.campaign.id, here.investigator, raw, reason):
        return
    if found is not None:
        cid, iid = here.campaign.id, here.investigator.id

        def write(conn, with_san: bool, values_raw=raw, **options):
            values = _without_san(values_raw, with_san)
            if values is None:
                return None

            def resolve(svc: CampaignService):
                now = svc.context(user, channel)
                if now is None or now.campaign.id != cid or now.investigator.id != iid:
                    raise InvalidState(Msg("fx14l_bout_moved", name=here.investigator.name))
                return now.campaign, now.investigator
            return assess_sanity_loss(conn, user, quick_adjust(conn, user, resolve, values, reason, **options), ctx.lang)

        async def post(it: discord.Interaction, out, said: str) -> None:
            res, news = out if out is not None else (None, None)
            if res is None:
                await _said(it, said, public=True)
            elif not res.changes:
                await _said(it, f"{said}\n{render('qa_nothing', ctx.lang)}", public=False)
            else:
                await post_adjustment(db_path, it, res, ctx.lang, public=res.posted or bool(res.states), actor=user, said=said,
                            assessed=news)
        await ask_adjustment_bout(db_path, interaction, ctx, cid, iid, user, here.investigator.name, found, raw, write, post,
                        public=True, reason=reason, origin=dict(keeper=False, quiet=False))
        return
    try:
        if here and hp and await typed_hit(ctx, interaction, here.campaign.id, here.investigator, raw, reason):
            return
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    await _player_write(db_path, interaction, ctx, user, channel, raw, reason, None,
                        expected=expected if confirmed or hp else None)


async def _player_write(db_path: str, interaction: discord.Interaction, ctx, user: object, channel: object, raw,
                        reason: Optional[str], said: Optional[str], expected=None) -> None:
    try:
        with get_conn(db_path) as db, one_tx(db) as conn:
            res = player_adjust(conn, user, channel, raw, reason, expected=expected)
            _, news = assess_sanity_loss(conn, user, res, ctx.lang)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    if not res.changes:
        await replies.private(interaction, render("qa_nothing", ctx.lang))
        return
    # a change fully stopped at a bound writes nothing; the result is shown to the caller only
    await post_adjustment(db_path, interaction, res, ctx.lang, public=res.posted or bool(res.states), actor=user,
                said=said, assessed=news)      # a hit at 0, both rulesets


async def keeper_command(db_path: str, interaction: discord.Interaction, investigator: str, hp: Optional[str],
                         mp: Optional[str], san: Optional[str], luck: Optional[str], reason: Optional[str],
                         quiet: bool, campaign: Optional[str]) -> None:
    from apps.discord_bot.campaigns.campaign_context import resolve_campaign
    ctx = campaign_command_context(db_path, interaction)
    channel = getattr(interaction, "channel_id", None)
    raw = {"hp": hp, "mp": mp, "san": san, "luck": luck}
    try:
        with get_conn(db_path) as conn:
            svc = CampaignService(conn)
            camp = resolve_campaign(svc, interaction.user.id, channel, campaign, KEEPER_ROLES)
            iid = find_investigator(svc, interaction.user.id, camp.id, investigator)
            if (mp or "").strip().startswith("-"):
                inv = svc.entry(interaction.user.id, camp.id, iid).investigator
                if await ask_magic(interaction, ctx, camp.id, inv, raw, reason, keeper=True, quiet=quiet):
                    return
            # Ask about a loss during a bout before writing it.
            found = typed_loss_bout(conn, camp.id, iid, san)
            entry = svc.entry(interaction.user.id, camp.id, iid) if found is not None else None
            if hp and not found:
                inv = svc.entry(interaction.user.id, camp.id, iid).investigator
                if await typed_hit(ctx, interaction, camp.id, inv, raw, reason, keeper=True, quiet=quiet):
                    return
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    keeper = interaction.user.id
    if entry is not None:
        public = not quiet

        def write(conn, with_san: bool, values_raw=raw, **options):
            values = _without_san(values_raw, with_san)
            if values is None:
                return None
            return assess_sanity_loss(conn, keeper, keeper_adjust(conn, keeper, camp.id, iid, values, reason, quiet, **options), ctx.lang)

        async def post(it: discord.Interaction, out, said: str) -> None:
            res, news = out if out is not None else (None, None)
            if res is None:
                await _said(it, said, public=public)
            elif not res.changes:
                await _said(it, f"{said}\n{render('qa_nothing', ctx.lang)}", public=False)
            else:
                await post_adjustment(db_path, it, res, ctx.lang, public=public and (res.posted or bool(res.states)),
                            actor=keeper, said=said, assessed=news)
        await ask_adjustment_bout(db_path, interaction, ctx, camp.id, iid, entry.participant.user_id, entry.investigator.name,
                        found, raw, write, post, public=False, private_hit=not public, reason=reason, origin=dict(keeper=True, quiet=quiet))
        return
    await _keeper_write(db_path, interaction, ctx, keeper, channel, camp.id, iid, raw, reason, quiet, None,
                        expected=absolute_values(raw, seen(inv, raw)) if hp else None)


async def _keeper_write(db_path: str, interaction: discord.Interaction, ctx, keeper: object, channel: object,
                        campaign_id: int, iid: int, raw, reason: Optional[str], quiet: bool,
                        said: Optional[str], expected=None) -> None:
    try:
        with get_conn(db_path) as db, one_tx(db) as conn:
            res = keeper_adjust(conn, keeper, campaign_id, iid, raw, reason, quiet, expected=expected)
            _, news = assess_sanity_loss(conn, keeper, res, ctx.lang)
            here = CampaignService(conn).campaign_for_channel(channel)
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    if not res.changes:
        await replies.private(interaction, render("qa_nothing", ctx.lang))
        return
    public = (not quiet
              and (res.posted or bool(res.states)))           # a hit at 0 that set a state, both rulesets
    if public and (not here or here.id != campaign_id):
        await replies.private(interaction, render("kp_applied", ctx.lang))
    await post_adjustment(db_path, interaction, res, ctx.lang, public=public, actor=keeper, said=said, assessed=news)


def _without_san(raw, with_san: bool):
    """The values typed, without the Sanity loss on "Still in the bout" (None: nothing else)."""
    values = dict(raw) if with_san else {**raw, "san": None}
    return values if any((v or "").strip() for v in values.values()) else None


async def _said(interaction: discord.Interaction, text: str, public: bool) -> None:
    if not public:
        await replies.private(interaction, text, allowed_mentions=discord.AllowedMentions.none())
        return
    try:
        send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await send(text[:2000], ephemeral=False, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        log.warning("Could not say the bout question's answer")


def assess_sanity_loss(conn, actor, res, lang):
    """Include the day's consequences in the same write as the typed loss."""
    return res, assess(conn, actor, res.campaign.id, res.investigator.id, res.san_event, lang)


async def ask_adjustment_bout(db_path: str, interaction: discord.Interaction, ctx, campaign_id: int, investigator_id: int,
                    player_id: object, name: str, found, raw, write, post, public: bool,
                    private_hit=False, short=0, reason=None, origin=None) -> None:
    """Hold the whole typed entry until the Keeper answers about this bout."""
    from apps.discord_bot.play.sanity.bout_gate import TypedLoss, ask_typed_bout
    lang = ctx.lang
    given = {f: v.strip().replace(" ", "") for f, v in raw.items() if (v or "").strip()}
    try:
        with get_conn(db_path) as conn:
            svc = CampaignService(conn)
            p = svc.participant(campaign_id, investigator_id)
            inv = svc._view(p) if p is not None else None
            seen = {f: resource_value(inv, f) if inv is not None else None for f in given}
            if short and inv:
                seen["hp"] = inv.hp
            targets = parse_adjust(given, seen)
            details = _pending_details(lang, short, targets, reason)
            pending = inv and any(typed_questions(conn, campaign_id, inv, given, short))
    except CharacterError as e:
        await replies.reply_error(interaction, e, ctx.db_path)
        return
    typed = ", ".join(f"{resource_name(f, lang)} {v}" for f, v in given.items())

    entry = TypedLoss(db_path, lang, name, write, post, campaign_id=campaign_id, investigator_id=investigator_id,
                      player_id=player_id, san=f"{resource_name('san', lang)} {str(raw.get('san') or '').strip()}",
                      expected_bout=found[0],
                      details=dict(typed=True, name=name, raw=raw, seen=seen, actor=ctx.owner_id, guild=ctx.guild_id,
                                   channel=ctx.channel_id, origin=origin, short=short, reason=reason, private=private_hit,
                                   request=interaction.id, pending=bool(pending), player=player_id))
    rest = ", ".join(f"{resource_name(f, lang)} {v}" for f, v in given.items() if f != "san")
    if pending:
        question = _pending_bout(entry, ctx, interaction, campaign_id, investigator_id, name, found, raw,
                                 write, post, private_hit, short, reason, origin)
        text = render("fx18f3_bout", lang, name=name, bout=found[1], typed=typed, rest=rest)
        text += details
        await question.present(interaction, text[:2000] if public else text, ephemeral=not public)
        return
    await ask_typed_bout(interaction, entry, campaign_id, found, typed, public=public, rest=rest)


def _pending_bout(entry, ctx, interaction, campaign_id, investigator_id, name, found, raw,
                  write, post, private_hit, short, reason, origin):
    db_path = ctx.db_path
    # The Keeper's answer selects the fields. Save the answer and those fields together on the hit press.
    from apps.discord_bot.play.sanity.bout_gate import BoutQuestionView
    async def answer(it, question, over):
        actor = it.user.id

        def enter(tx, values, **kwargs):
            entry.recheck(tx, actor)
            if over:
                end_bout(tx, actor, campaign_id, investigator_id, found[0])
            return write(tx, over, values, **kwargs)

        try:
            with question.answering(it, "over" if over else "still") as db:
                entry.recheck(db, actor)
                target = CampaignService(db).entry(actor, campaign_id, investigator_id).investigator
                from apps.discord_bot.keeper.magic_point_shortfall import shortfall
                current = shortfall(raw, target) if short else 0
                offer = hit_choice(db, ctx, interaction, campaign_id, target, _without_san(raw, over),
                                   enter, post, private=private_hit, short=current, reason=reason, bout=found,
                                   origin=dict(**(origin or {}), over=over, keeper_answer=actor))
                if not offer:
                    out = enter(db, _without_san(raw, over))
        except CharacterError as e:
            await replies.reply_error(it, e, ctx.db_path)
            return
        if not offer:
            await question._close(it, "fx14l_bout_over_closed" if over else "fx13z_bout_still_closed")
            await post(it, out, render("fx13z_bout_over_said" if over else "fx14l_bout_still_rest",
                                       ctx.lang, name=name, san=entry.san))
            return
        view, text = offer
        await question._close(it, "fx18p_pending_all" if over else "fx18p_pending_rest")
        await view.present(it, text, followup=True, ephemeral=private_hit)

    return BoutQuestionView(entry, campaign_id, found[0], name, answer=answer)


def restore_adjustment(conn, db, q, lang):
    from apps.discord_bot.keeper.magic_point_shortfall import MagicChoice
    from apps.discord_bot.play.sanity.bout_gate import TypedLoss, BoutQuestionView
    cid, iid = q["campaign_id"], q["investigator_id"]
    data = q["snapshot"]["data"]
    actor, raw, reason = data["actor"], data["raw"], data["reason"]
    origin = data["origin"] or {}
    ctx = Ctx(db, actor, data["guild"], lang, data.get("channel") or q["channel_id"])
    svc = CampaignService(conn)
    p = svc.participant(cid, iid)
    if not p or p.status != "active":
        return None
    target = svc._view(p)
    magic = MagicChoice(ctx, cid, target, **origin["magic"]) if "magic" in origin else None
    private = data["private"]
    request = SimpleNamespace(id=data["request"])
    bout = (q["bout_id"],) if q["bout_id"] is not None else None

    def write(tx, over, values=None, **options):
        live = CampaignService(tx).participant(cid, iid)
        if not live or live.user_id != p.user_id:
            raise InvalidState(Msg("pulp_changed"))
        if magic:
            return magic._write(tx, over, values, pay=origin["pay"], **options)
        values = _without_san(values or raw, over)
        if not values:
            return None
        result = (keeper_adjust(tx, actor, cid, iid, values, reason, origin["quiet"], **options)
                  if origin.get("keeper") else player_adjust(tx, actor, ctx.channel_id, values, reason, **options))
        if result.investigator.id != iid or result.campaign.id != cid:
            raise InvalidState(Msg("pulp_changed"))
        return assess_sanity_loss(tx, actor, result, lang)

    async def post(it, out, note):
        if out is None:
            return await _said(it, note, public=not private)
        result, news = out[:2]
        public, console = not private, origin.get("console", False)
        if magic:
            public, console = out[2], magic.console
            note = magic.payment_note(out, origin["pay"], note)
        await post_adjustment(db, it, result, lang, public, actor=actor, assessed=news, said=note, console=console)

    if q["kind"] == "bout":
        entry = TypedLoss(db, lang, data["name"], write, post, campaign_id=cid, investigator_id=iid,
                          player_id=data["player"], expected_bout=bout[0], details=data, san=raw["san"])
        if data["pending"]:
            return _pending_bout(entry, ctx, request, cid, iid, target.name, bout, raw, write, post,
                                 private, data["short"], reason, origin)
        return BoutQuestionView(entry, cid, bout[0], target.name)

    def settle(tx, values, **options):
        if origin.get("over") and bout:
            end_bout(tx, origin["keeper_answer"], cid, iid, bout[0])
        return write(tx, origin.get("over", True), values, **options)

    offer = hit_choice(conn, ctx, request, cid, target, raw, settle, post, private=private,
                       short=data["short"], reason=reason, bout=bout, origin=origin)
    if not offer or not hasattr(offer[0], "question_id"):
        return None
    view = offer[0]
    if "stamp" in data:
        view.seen = data["stamp"]
        view.projected = data["projected"]
    return view


_players = tasks.RequestLimit(64)


async def _choice_player(interaction, uid, lookup=None):
    """Choices are plain text. Resolve the refusal's mention without holding up autocomplete."""
    guild = getattr(interaction, "guild", None)
    client = getattr(interaction, "client", None)
    player = guild.get_member(uid) if guild else None
    if not player and client:
        player = client.get_user(uid)
    fetch = getattr(guild, "fetch_member", None) or getattr(client, "fetch_user", None)
    if not player and fetch:
        try:
            player = await (lookup or _players.batch(1))(fetch, uid)
        except (tasks.RequestBusy, discord.HTTPException, OSError, asyncio.TimeoutError):
            pass
    return f"@{player.display_name}" if player else mention(uid)


async def investigator_choices(db_path: str, interaction: discord.Interaction,
                               current: str, *, campaign=None, read=None):
    """The campaign's active participants by name or number, for its Keepers only."""
    from apps.discord_bot.campaigns.campaign_context import resolve_campaign
    ref = campaign or getattr(getattr(interaction, "namespace", None), "campaign", None)
    try:
        with get_conn(db_path) as conn:
            svc = CampaignService(conn)
            camp = resolve_campaign(svc, interaction.user.id, getattr(interaction, "channel_id", None), ref,
                                    KEEPER_ROLES)
            roster = svc.roster(interaction.user.id, camp.id)
    except CharacterError:
        return []
    from apps.discord_bot.posts.option_labels import labels, numbered
    matches = suggestions(roster, current, investigator=lambda entry: entry.investigator, fold=str.casefold)[:25]
    counts = Counter(e.investigator.name.casefold() for e in roster)
    lookup = _players.batch(1)

    async def row(entry):
        inv = entry.investigator
        label = inv.name
        if counts[inv.name.casefold()] > 1 and entry in matches:
            player = await _choice_player(interaction, int(entry.participant.user_id), lookup)
            suffix = f" #{inv.id} {player}"
            label = label[:100 - len(suffix)] + suffix
        elif suggestion_name(inv, current) != inv.name:
            label = numbered(inv.name, inv.id)
        return str(inv.id), inv.name, label

    rows = await asyncio.gather(*(row(e) for e in roster))
    if read:
        return labels(rows, read=read, number_search=True)
    by_id = {c.value: c for c in labels(rows, number_search=True)}
    return [by_id[str(e.investigator.id)] for e in matches]


async def investigator_value(path, it, campaign, text):
    import re
    match = re.search(r" #([0-9]+) | \(#([0-9]+)\)$", text.strip())
    if not match:
        return text
    query = match[2] or text[:match.start()].strip()
    return await investigator_choices(path, it, query, campaign=campaign, read=text) or text


def register_adjust(bot) -> None:
    """The top-level `/adjust` (short to type), added by engine.discord.bot.register_commands."""
    @bot.tree.command(name="adjust", description="Change your campaign investigator's HP, MP, SAN or Luck (posted here)")
    @app_commands.describe(**DESCRIBE)
    async def adjust(interaction: discord.Interaction, hp: Optional[str] = None, mp: Optional[str] = None,
                     san: Optional[str] = None, luck: Optional[str] = None, reason: Optional[str] = None) -> None:
        await player_command(bot.db_path, interaction, hp, mp, san, luck, reason)


__all__ = ["DESCRIBE", "investigator_choices", "keeper_command", "player_command", "register_adjust",
           "ADJUST_CONFIRM_PREFIX", "ask_adjustment_bout", "assess_sanity_loss", "hit_choice", "restore_adjustment",
           "typed_hit"]
