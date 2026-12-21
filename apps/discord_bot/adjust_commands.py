"""Campaign adjustments use one writer. Only explicit quiet changes stay private."""
from __future__ import annotations

import logging
from typing import List, Optional

import discord

from apps.discord_bot import announcer
from discord import app_commands

from apps.discord_bot.views import reply_error
from apps.discord_bot.magic_views import ask_magic
from cocbot.campaigns.questions import absolute_values
from cocbot.campaigns.quick_adjust import find_investigator, keeper_adjust, player_adjust
from cocbot.campaigns.service import KEEPER_ROLES, CampaignService, resource_value
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import label, render
from cocbot.pulp.one_tx import Shared, one_tx
from cocbot.ui.quick_adjust_text import escape_markdown, result_text

log = logging.getLogger(__name__)

DESCRIBE = {key: render("tr3_adjust_desc", "both", field=key.upper()) for key in ("hp", "mp", "san", "luck")}
DESCRIBE["reason"] = render("tr3_reason", "both")


def _ctx(db_path: str, interaction: discord.Interaction):
    from apps.discord_bot.campaign_cog import _ctx as campaign_ctx
    return campaign_ctx(db_path, interaction)


def _pending_details(lang, short, targets, reason):
    lines = []
    if short:
        lines.append(render("fx18f3_cost", lang, short=short))
    elif targets.get("mp", 0) < 0:
        lines.append(render("fx18f3_stop", lang))
    why = CampaignService._clean_reason(reason)
    if why:
        lines.append(f"_{escape_markdown(discord.utils.escape_mentions(why))}_")
    return "".join("\n" + line for line in lines)


def hit_choice(conn, ctx, interaction, cid, inv, raw, write, post, *, private=False, short=0, reason=None,
               bout=None, origin=None):
    """Keep the whole typed entry behind the hit decision, including any other fields."""
    from apps.discord_bot.pulp_failures import HitChoice
    from cocbot.characters.service import InvalidState
    from cocbot.i18n import Msg
    from apps.discord_bot.zero_hit import ZeroChoice, stamp
    from cocbot.campaigns.sanity_bouts import typed_loss_bout
    from cocbot.campaigns.adjust_parse import parse_adjust
    from cocbot.ui.keeper_text import resource_name
    from cocbot.campaigns.hits import typed_questions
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
            from apps.discord_bot.magic_views import shortfall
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


async def _typed_hit(ctx, interaction, cid, inv, raw, reason, *, keeper=False, quiet=False, console=False, bout=None):
    actor = interaction.user.id
    with get_conn(ctx.db_path) as conn:
        public = not quiet

        def write(tx, values, **options):
            result = (keeper_adjust(tx, actor, cid, inv.id, values, reason, quiet, **options) if keeper else
                      player_adjust(tx, actor, ctx.channel_id, values, reason, **options))
            if result.investigator.id != inv.id or result.campaign.id != cid:
                from cocbot.characters.service import InvalidState
                from cocbot.i18n import Msg
                raise InvalidState(Msg("pulp_changed"))
            return _assess(tx, actor, result, ctx.lang)

        async def post(it, out, note):
            result, news = out
            if not result.changes:
                await it.response.send_message(note + "\n" + render("fx18p_zero", ctx.lang), ephemeral=not public)
                return
            await _post(ctx.db_path, it, result, ctx.lang, public, actor=actor, assessed=news, said=note or None,
                        console=console)

        origin = dict(keeper=keeper, quiet=quiet, console=console)
        if bout:
            from cocbot.campaigns.hits import typed_questions
            offer = any(typed_questions(conn, cid, inv, raw, 0))
        else:
            offer = hit_choice(conn, ctx, interaction, cid, inv, raw, write, post, private=not public,
                               reason=reason, origin=origin)
    if not offer:
        return False
    if bout:
        # A mixed Keeper form uses the same question and the same stale-form checks.
        await _ask_bout(ctx.db_path, interaction, ctx, cid, inv.id, inv.owner_user_id, inv.name, bout, raw,
                        lambda tx, over, v=raw, **kw: write(tx, _without_san(v, over), **kw), post,
                        public=False, private_hit=not public, reason=reason, origin=origin)
        return True
    view, text = offer
    if console:
        await view.present(interaction, text, ephemeral=not public)
    else:
        await interaction.response.send_message(text, view=view, ephemeral=not public)
    return True


async def player_command(db_path: str, interaction: discord.Interaction, hp: Optional[str], mp: Optional[str],
                         san: Optional[str], luck: Optional[str], reason: Optional[str], *, confirmed=None) -> Optional[str]:
    from cocbot.campaigns.hits import seen
    from cocbot.campaigns.adjust_parse import parse_adjust
    from cocbot.ui.keeper_text import resource_name
    ctx = _ctx(db_path, interaction)
    raw = {"hp": hp, "mp": mp, "san": san, "luck": luck}
    user, channel = interaction.user.id, getattr(interaction, "channel_id", None)
    found = None
    with get_conn(db_path) as conn:             # a Sanity loss during a bout asks first
        here = CampaignService(conn).context(user, channel)
        if here is not None:
            from cocbot.campaigns.sanity_bouts import typed_loss_bout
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
            await reply_error(interaction, e, ctx)
            return
        if any(old is not None and targets[k] < old for k, old in expected.items()):
            from apps.discord_bot.keeper_views import ConfirmView

            closed = "tr3_adjust_expired"

            async def cancel(it):
                nonlocal closed
                if view.is_finished():
                    return await _say(it, render(closed, ctx.lang))
                closed = "kp_cancelled"
                view.stop()
                await it.response.edit_message(content=render(closed, ctx.lang), view=None)

            async def accept(it):
                nonlocal closed
                if view.is_finished():
                    return await _say(it, render(closed, ctx.lang))
                closed = "sfb_already_set"
                view.stop()
                refusal = await player_command(db_path, it, **raw, reason=reason, confirmed=snapshot)
                if refusal:
                    closed = refusal
                    await it.response.edit_message(content=render(closed, ctx.lang), view=None)
                elif it.message is not None:
                    await interaction.edit_original_response(content=render("tr3_set_requested", ctx.lang), view=None)

            view = ConfirmView(ctx, accept, cancel)
            view.confirm_button.custom_id = f"tr3_adjust:{interaction.id}:set"
            view.cancel_button.custom_id = f"tr3_adjust:{interaction.id}:cancel"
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
            await interaction.response.send_message("\n".join(lines), ephemeral=True, view=view)
            return
    if not here and hp:
        from apps.discord_bot.zero_hit import personal_offer
        try:
            with get_conn(db_path) as conn:
                personal = (personal_offer(conn, ctx, interaction, raw)
                            if CampaignService(conn).campaign_for_channel(channel) is None else None)
        except CharacterError as e:
            await reply_error(interaction, e, ctx)
            return
        if personal:
            await interaction.response.send_message(personal.prompt(), view=personal, ephemeral=True)
            return
    if here and await ask_magic(interaction, ctx, here.campaign.id, here.investigator, raw, reason):
        return
    if found is not None:
        cid, iid = here.campaign.id, here.investigator.id

        def write(conn, with_san: bool, values_raw=raw, **options):
            from cocbot.campaigns.quick_adjust import quick_adjust
            from cocbot.characters.service import InvalidState
            from cocbot.i18n import Msg
            values = _without_san(values_raw, with_san)
            if values is None:
                return None

            def resolve(svc: CampaignService):
                now = svc.context(user, channel)
                if now is None or now.campaign.id != cid or now.investigator.id != iid:
                    raise InvalidState(Msg("fx14l_bout_moved", name=here.investigator.name))
                return now.campaign, now.investigator
            return _assess(conn, user, quick_adjust(conn, user, resolve, values, reason, **options), ctx.lang)

        async def post(it: discord.Interaction, out, said: str) -> None:
            res, followed = out if out is not None else (None, None)
            if res is None:
                await _said(it, said, public=True)
            elif not res.changes:
                await _said(it, f"{said}\n{render('qa_nothing', ctx.lang)}", public=False)
            else:
                await _post(db_path, it, res, ctx.lang, public=res.posted or bool(res.states), actor=user, said=said,
                            followed=followed)
        await _ask_bout(db_path, interaction, ctx, cid, iid, user, here.investigator.name, found, raw, write, post,
                        public=True, reason=reason, origin=dict(keeper=False, quiet=False),
                        ready=_ready(db_path, ctx.lang, user, lambda res: res.posted or bool(res.states)))
        return
    try:
        if here and hp and await _typed_hit(ctx, interaction, here.campaign.id, here.investigator, raw, reason):
            return
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    await _player_write(db_path, interaction, ctx, user, channel, raw, reason, None,
                        expected=expected if confirmed or hp else None)


async def _player_write(db_path: str, interaction: discord.Interaction, ctx, user: object, channel: object, raw,
                        reason: Optional[str], said: Optional[str], expected=None) -> None:
    try:
        with get_conn(db_path) as db, one_tx(db) as conn:
            res = player_adjust(conn, user, channel, raw, reason, expected=expected)
            _, news = _assess(conn, user, res, ctx.lang)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if not res.changes:
        await _say(interaction, render("qa_nothing", ctx.lang))
        return
    # a change fully stopped at a bound writes nothing; the result is shown to the caller only
    await _post(db_path, interaction, res, ctx.lang, public=res.posted or bool(res.states), actor=user,
                said=said, assessed=news)      # a hit at 0, both rulesets


async def keeper_command(db_path: str, interaction: discord.Interaction, investigator: str, hp: Optional[str],
                         mp: Optional[str], san: Optional[str], luck: Optional[str], reason: Optional[str],
                         quiet: bool, campaign: Optional[str]) -> None:
    from apps.discord_bot.campaign_cog import resolve_campaign
    ctx = _ctx(db_path, interaction)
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
            from cocbot.campaigns.sanity_bouts import typed_loss_bout      # asked before writing
            found = typed_loss_bout(conn, camp.id, iid, san)
            entry = svc.entry(interaction.user.id, camp.id, iid) if found is not None else None
            if hp and not found:
                inv = svc.entry(interaction.user.id, camp.id, iid).investigator
                if await _typed_hit(ctx, interaction, camp.id, inv, raw, reason, keeper=True, quiet=quiet):
                    return
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    keeper = interaction.user.id
    if entry is not None:
        public = not quiet

        def write(conn, with_san: bool, values_raw=raw, **options):
            values = _without_san(values_raw, with_san)
            if values is None:
                return None
            return _assess(conn, keeper, keeper_adjust(conn, keeper, camp.id, iid, values, reason, quiet, **options), ctx.lang)

        async def post(it: discord.Interaction, out, said: str) -> None:
            res, followed = out if out is not None else (None, None)
            if res is None:
                await _said(it, said, public=public)
            elif not res.changes:
                await _said(it, f"{said}\n{render('qa_nothing', ctx.lang)}", public=False)
            else:
                await _post(db_path, it, res, ctx.lang, public=public and (res.posted or bool(res.states)),
                            actor=keeper, said=said, followed=followed)
        await _ask_bout(db_path, interaction, ctx, camp.id, iid, entry.participant.user_id, entry.investigator.name,
                        found, raw, write, post, public=False, private_hit=not public, reason=reason, origin=dict(keeper=True, quiet=quiet),
                        ready=_ready(db_path, ctx.lang, keeper, lambda res: public and (res.posted or bool(res.states))))
        return
    from cocbot.campaigns.hits import seen
    await _keeper_write(db_path, interaction, ctx, keeper, channel, camp.id, iid, raw, reason, quiet, None,
                        expected=absolute_values(raw, seen(inv, raw)) if hp else None)


async def _keeper_write(db_path: str, interaction: discord.Interaction, ctx, keeper: object, channel: object,
                        campaign_id: int, iid: int, raw, reason: Optional[str], quiet: bool,
                        said: Optional[str], expected=None) -> None:
    try:
        with get_conn(db_path) as db, one_tx(db) as conn:
            res = keeper_adjust(conn, keeper, campaign_id, iid, raw, reason, quiet, expected=expected)
            _, news = _assess(conn, keeper, res, ctx.lang)
            here = CampaignService(conn).campaign_for_channel(channel)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if not res.changes:
        await _say(interaction, render("qa_nothing", ctx.lang))
        return
    public = (not quiet
              and (res.posted or bool(res.states)))           # a hit at 0 that set a state, both rulesets
    if public and (not here or here.id != campaign_id):
        await _say(interaction, render("kp_applied", ctx.lang))
    await _post(db_path, interaction, res, ctx.lang, public=public, actor=keeper, said=said, assessed=news)


async def _say(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


def _without_san(raw, with_san: bool):
    """The values typed, without the Sanity loss on "Still in the bout" (None: nothing else)."""
    values = dict(raw) if with_san else {**raw, "san": None}
    return values if any((v or "").strip() for v in values.values()) else None


async def _said(interaction: discord.Interaction, text: str, public: bool) -> None:
    try:
        send = interaction.followup.send if interaction.response.is_done() else interaction.response.send_message
        await send(text[:2000], ephemeral=not public, allowed_mentions=discord.AllowedMentions.none())
    except discord.HTTPException:
        log.warning("Could not say the bout question's answer")


def _assess(conn, actor, res, lang):
    """Include the day's consequences in the same write as the typed loss."""
    from cocbot.campaigns.sanity_day import assess
    return res, assess(conn, actor, res.campaign.id, res.investigator.id, res.san_event, lang)


def _ready(db_path: str, lang: str, actor: object, public_of):
    """What follows from a typed Sanity loss (the day's total, an insanity it sets) is worked out
    and written as soon as the answer's entry is committed, before any Discord call, as the Console's form does; a
    failed edit of the question then loses only the message."""
    from apps.discord_bot.sanity_day_views import follow

    def ready(written):
        res, news = written
        if not res.changes:
            return res, None
        return res, follow(db_path, actor, res.campaign.id, res.investigator.id, res.san_event, lang,
                           public=public_of(res), assessed=news)
    return ready


async def _ask_bout(db_path: str, interaction: discord.Interaction, ctx, campaign_id: int, investigator_id: int,
                    player_id: object, name: str, found, raw, write, post, public: bool, ready=None,
                    private_hit=False, short=0, reason=None, origin=None) -> None:
    """Hold the whole typed entry until the Keeper answers about this bout."""
    from apps.discord_bot.sanity_loss_views import TypedLoss, ask_typed_bout
    from cocbot.campaigns.adjust_parse import parse_adjust
    from cocbot.ui.keeper_text import resource_name
    lang = ctx.lang
    given = {f: v.strip().replace(" ", "") for f, v in raw.items() if (v or "").strip()}
    try:
        with get_conn(db_path) as conn:
            svc = CampaignService(conn)
            p = svc._participant(campaign_id, investigator_id)
            inv = svc._view(p) if p is not None else None
            seen = {f: resource_value(inv, f) if inv is not None else None for f in given}
            if short and inv:
                seen["hp"] = inv.hp
            targets = parse_adjust(given, seen)
            details = _pending_details(lang, short, targets, reason)
            from cocbot.campaigns.hits import typed_questions
            pending = inv and any(typed_questions(conn, campaign_id, inv, given, short))
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    typed = ", ".join(f"{resource_name(f, lang)} {v}" for f, v in given.items())

    entry = TypedLoss(db_path, lang, name, write, post, campaign_id=campaign_id, investigator_id=investigator_id,
                      player_id=player_id, san=f"{resource_name('san', lang)} {str(raw.get('san') or '').strip()}",
                      ready=ready, expected_bout=found[0],
                      details=dict(typed=True, name=name, raw=raw, seen=seen, actor=ctx.owner_id, guild=ctx.guild_id,
                                   channel=ctx.channel_id, origin=origin, short=short, reason=reason, private=private_hit,
                                   request=interaction.id, pending=bool(pending), player=player_id))
    rest = ", ".join(f"{resource_name(f, lang)} {v}" for f, v in given.items() if f != "san")
    if pending:
        question = _pending_bout(entry, ctx, interaction, campaign_id, investigator_id, name, found, raw,
                                 write, post, ready, private_hit, short, reason, origin)
        text = render("fx18f3_bout", lang, name=name, bout=found[1], typed=typed, rest=rest)
        await question.present(interaction, (text + details)[:2000], ephemeral=not public)
        return
    await ask_typed_bout(interaction, entry, campaign_id, found, typed, public=public, rest=rest)


def _pending_bout(entry, ctx, interaction, campaign_id, investigator_id, name, found, raw,
                  write, post, ready, private_hit, short, reason, origin):
    db_path = ctx.db_path
    # The Keeper's answer selects the fields. Save the answer and those fields together on the hit press.
    from apps.discord_bot.sanity_loss_views import BoutQuestionView
    from cocbot.campaigns.sanity_bouts import end_bout

    async def answer(it, question, over):
        actor = it.user.id

        def enter(tx, values, **kwargs):
            entry.recheck(tx, actor)
            if over:
                end_bout(tx, actor, campaign_id, investigator_id, found[0])
            return write(tx, over, values, **kwargs)

        async def announce(press, result, note):
            await post(press, ready(result) if ready else result, note)

        try:
            with question.answering(it, "over" if over else "still") as db:
                entry.recheck(db, actor)
                target = CampaignService(db).entry(actor, campaign_id, investigator_id).investigator
                from apps.discord_bot.magic_views import shortfall
                current = shortfall(raw, target) if short else 0
                offer = hit_choice(db, ctx, interaction, campaign_id, target, _without_san(raw, over),
                                   enter, announce, private=private_hit, short=current, reason=reason, bout=found,
                                   origin=dict(**(origin or {}), over=over, keeper_answer=actor))
                if not offer:
                    out = enter(db, _without_san(raw, over))
        except CharacterError as e:
            await reply_error(it, e, ctx)
            return
        if not offer:
            await question._close(it, "fx14l_bout_over_closed" if over else "fx13z_bout_still_closed")
            await announce(it, out, render("fx13z_bout_over_said" if over else "fx14l_bout_still_rest",
                                          ctx.lang, name=name, san=entry.san))
            return
        view, text = offer
        await question._close(it, "fx18p_pending_all" if over else "fx18p_pending_rest")
        await it.followup.send(text, view=view, ephemeral=private_hit)

    return BoutQuestionView(entry, campaign_id, found[0], name, answer=answer)


def restore_adjustment(conn, db, q, lang):
    from types import SimpleNamespace
    from apps.discord_bot.magic_views import MagicChoice
    from apps.discord_bot.sanity_loss_views import TypedLoss, BoutQuestionView
    from apps.discord_bot.views import Ctx
    from cocbot.campaigns.sanity_bouts import end_bout
    from cocbot.characters.service import InvalidState
    from cocbot.i18n import Msg
    cid, iid = q["campaign_id"], q["investigator_id"]
    data = q["snapshot"]["data"]
    actor, raw, reason = data["actor"], data["raw"], data["reason"]
    origin = data["origin"] or {}
    ctx = Ctx(db, actor, data["guild"], lang, data.get("channel") or q["channel_id"])
    svc = CampaignService(conn)
    p = svc._participant(cid, iid)
    if not p or p.status != "active":
        return None
    target = svc._view(p)
    magic = MagicChoice(ctx, cid, target, **origin["magic"]) if "magic" in origin else None
    private = data["private"]
    request = SimpleNamespace(id=data["request"])
    bout = (q["bout_id"],) if q["bout_id"] is not None else None

    def write(tx, over, values=None, **options):
        live = CampaignService(tx)._participant(cid, iid)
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
        return _assess(tx, actor, result, lang)

    async def post(it, out, note):
        if out is None:
            return await _said(it, note, public=not private)
        result, news = out[:2]
        public, console = not private, origin.get("console", False)
        if magic:
            public, console = out[2], magic.console
            note = magic.payment_note(out, origin["pay"], note)
        await _post(db, it, result, lang, public, actor=actor, assessed=news, said=note, console=console)

    if q["kind"] == "bout":
        entry = TypedLoss(db, lang, data["name"], write, post, campaign_id=cid, investigator_id=iid,
                          player_id=data["player"], expected_bout=bout[0], details=data, san=raw["san"])
        if data["pending"]:
            return _pending_bout(entry, ctx, request, cid, iid, target.name, bout, raw, write, post, None,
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


async def _post(db_path: str, interaction: discord.Interaction, res, lang: str, public: bool,
                actor: Optional[object] = None, said: Optional[str] = None, followed=None,
                tough: bool = True, console: bool = False, assessed=None) -> None:
    actor = interaction.user.id if actor is None else actor
    text, joined = post_content(db_path, res, lang, public, actor, str(interaction.id), followed, tough, assessed)
    if console and not interaction.response.is_done():
        await _say(interaction, render("kp_applied", lang))
    # A stopped shortfall has its own line and no sheet write to annotate.
    receipt = announcer.Receipt(interaction, iid=res.investigator.id, asked={c.field: c.asked for c in res.changes if c.applied})
    if not receipt.text and not public:
        await _say(interaction, "\n".join(filter(None, (said, text))))
    elif text or joined or said or (receipt.req and receipt.req.quiet) or any(c.stopped for c in res.changes):
        await announcer.post(interaction, "\n".join(filter(None, (said, text))), joined, receipt=receipt)


def post_content(db_path, res, lang, public, actor, key, followed=None, tough=True, assessed=None):
    from apps.discord_bot.pulp_next import con_view, dying_view
    from apps.discord_bot.post_views import join_views
    from apps.discord_bot.sanity_day_views import follow, with_lines
    lines, view, news = followed if followed is not None else follow(
        db_path, actor, res.campaign.id, res.investigator.id, res.san_event, lang, public=public, assessed=assessed)
    states = res.states
    marks = None
    if res.prior_hp or res.zero_hit:
        # The second hit may have killed a patient the first left dying.
        from cocbot.pulp.states import DEAD, held
        with get_conn(db_path) as conn:
            marks = held(conn, res.campaign.id, res.investigator.id)
        states = tuple(s for s in states if s.added and s.key in marks and (DEAD not in marks or s.key == DEAD))
    dying = dying_view(db_path, states, lang, key) if public else None
    hit = res.hp_event_id
    if public and res.prior_hp:
        # At most one of the two hits can take half the maximum and leave the hero above zero.
        from cocbot.pulp.states import con_roll_due
        from cocbot.rulesets import PULP
        if res.ruleset == PULP:
            with get_conn(db_path) as conn:
                due = con_roll_due(conn, res.campaign.id, res.investigator.id)
            hit = due if due in (hit, res.prior_hp.hp_event_id) else None
        elif dying:
            hit = None  # the standard Major Wound or Dying view already owns this check
    con = con_view(db_path, res.campaign.id, res.investigator.id, hit, lang, key) \
        if public else None                 # a big hit above 0: the player's Roll CON (as /pulp wound's)
    text = with_lines(result_text(res, lang, insanity_line=news is None, final=marks), lines).strip()
    hit_receipt = (res.prior_hp or res).receipt
    if hit_receipt and hit_receipt.damage:
        from cocbot.ui.quick_adjust_text import armour_note
        with get_conn(db_path) as conn:
            note = armour_note(conn, res.investigator.id, res.investigator.name, lang, hit_receipt.source)
        if note:
            text += "\n" + note
    tg = None
    if public and tough and hit_receipt and hit_receipt.policy.tough:
        from apps.discord_bot.pulp_tough_guy import typed_view
        tg = typed_view(db_path, res.prior_hp or res, lang)
    try:
        joined = join_views(dying, con, view, tg)
    except ValueError:                      # no room left: the post keeps its other buttons
        joined = join_views(dying, con, view)
    return text, joined


async def post_result(db_path: str, interaction: discord.Interaction, res, lang: str, said: Optional[str] = None,
                      *, first_hit: bool = False) -> None:
    """Only the first application of a hit offers Tough Guy. Reductions keep the original controls."""
    await _post(db_path, interaction, res, lang, public=True, said=said, tough=first_hit)


async def investigator_choices(db_path: str, interaction: discord.Interaction,
                               current: str) -> List[app_commands.Choice[str]]:
    """The campaign's active participants by name (the value is the investigator's id), for its Keepers only."""
    from apps.discord_bot.campaign_cog import resolve_campaign
    ref = getattr(getattr(interaction, "namespace", None), "campaign", None)
    try:
        with get_conn(db_path) as conn:
            svc = CampaignService(conn)
            camp = resolve_campaign(svc, interaction.user.id, getattr(interaction, "channel_id", None), ref,
                                    KEEPER_ROLES)
            roster = svc.roster(interaction.user.id, camp.id)
    except CharacterError:
        return []
    cur = (current or "").strip().casefold()
    return [app_commands.Choice(name=e.investigator.name[:100], value=str(e.investigator.id))
            for e in roster if not cur or cur in e.investigator.name.casefold()][:25]


def register_adjust(bot) -> None:
    """The top-level `/adjust` (short to type), added by apps.discord_bot.main.register_commands."""
    @bot.tree.command(name="adjust", description="Change your campaign investigator's HP, MP, SAN or Luck (posted here)")
    @app_commands.describe(**DESCRIBE)
    async def adjust(interaction: discord.Interaction, hp: Optional[str] = None, mp: Optional[str] = None,
                     san: Optional[str] = None, luck: Optional[str] = None, reason: Optional[str] = None) -> None:
        await player_command(bot.db_path, interaction, hp, mp, san, luck, reason)


__all__ = ["DESCRIBE", "investigator_choices", "keeper_command", "player_command", "post_result", "register_adjust"]
