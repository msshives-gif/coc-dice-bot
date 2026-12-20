"""Lane Rs1: `/adjust` (a player's own campaign investigator) and `/keeper adjust` (the Keepers).

Both hand the change to the one writer, cocbot.campaigns.quick_adjust. A player's change is posted in the channel; a
Keeper's is posted in a channel linked to that campaign unless `quiet` is set, and shown only to the Keeper anywhere
else. An MP shortfall or a possible bout asks before writing. The Keeper can revert changes from History.
"""
from __future__ import annotations

import logging
from typing import List, Optional

import discord
from discord import app_commands

from apps.discord_bot.views import reply_error
from apps.discord_bot.magic_views import ask_magic
from cocbot.campaigns.quick_adjust import check_resources, find_investigator, keeper_adjust, player_adjust
from cocbot.campaigns.service import KEEPER_ROLES, CampaignService, resource_value
from cocbot.characters.service import CharacterError
from cocbot.db.connection import get_conn
from cocbot.i18n import render
from cocbot.pulp.one_tx import one_tx
from cocbot.ui.quick_adjust_text import escape_markdown, result_text

log = logging.getLogger(__name__)

FIELD_DESC = "{name}: 7 sets it, +2 or -3 changes it, blank leaves it"
DESCRIBE = {"hp": FIELD_DESC.format(name="Hit points"), "mp": FIELD_DESC.format(name="Magic points"),
            "san": FIELD_DESC.format(name="Sanity"), "luck": FIELD_DESC.format(name="Luck"),
            "reason": "Why (kept in the campaign history, 200 characters at most)"}


def _ctx(db_path: str, interaction: discord.Interaction):
    from apps.discord_bot.campaign_cog import _ctx as campaign_ctx
    return campaign_ctx(db_path, interaction)


def _resistible_hits(conn, cid, inv, raw, short):
    from apps.discord_bot.pulp_failures import can_resist
    from cocbot.ui.keeper_text import parse_adjust
    if inv.hp is None or not can_resist(conn, inv, cid):
        return 0, 0
    # Keep the full hit even when it would take the hero below zero.
    hp = parse_adjust({"hp": raw.get("hp")}, {"hp": inv.hp}).get("hp", inv.hp)
    return max(0, inv.hp - hp), short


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
               bout=None):
    """Keep the whole typed entry behind the hit decision, including any other fields."""
    from apps.discord_bot.pulp_failures import HitChoice
    from cocbot.characters.service import InvalidState
    from cocbot.i18n import Msg
    from apps.discord_bot.zero_hit import ZeroChoice, stamp, typed_hits
    from cocbot.campaigns.sanity_bouts import typed_loss_bout
    from cocbot.ui.keeper_text import parse_adjust, resource_name
    hits = typed_hits(conn, cid, inv, raw, short)
    damage, cost = _resistible_hits(conn, cid, inv, raw, short)
    if not (hits or damage or cost):
        return None
    given = {k: v.strip().replace(" ", "") for k, v in raw.items() if (v or "").strip()}
    seen = {k: resource_value(inv, k) for k in given}
    seen["hp"] = inv.hp  # paying a shortfall writes HP even without a typed HP change
    targets = parse_adjust(given, seen)
    fields = ", ".join(f"{resource_name(k, ctx.lang)} {v}" for k, v in given.items())
    fields += _pending_details(ctx.lang, short, targets, reason)

    def validate(tx, live):
        check_resources(live, seen)
        if not bout and typed_loss_bout(tx, cid, inv.id, raw.get("san")):
            raise InvalidState(Msg("pulp_changed"))

    if hits:
        view = ZeroChoice(ctx.db_path, ctx.lang, inv, cid, interaction.id, hits, stamp(conn, cid, inv.id),
                          lambda tx: write(tx, raw), post, private=private, validate=validate)
        return view, view.prompt() + "\n" + fields

    def resolve(tx, live, reduce):
        validate(tx, live)
        values = dict(raw, hp=f"-{reduce(damage)}") if damage else raw
        if cost:
            return write(tx, values, short_damage=reduce(cost))
        return write(tx, values)

    view = HitChoice(ctx.db_path, ctx.lang, inv, cid, interaction.id, resolve, post, private=private)
    text = view.prompt(f"{damage} + {cost}" if damage and cost else damage or cost)
    if damage and cost:
        text += "\n" + render("fx18f3_both", ctx.lang)
    return view, text + "\n" + fields


async def _typed_hit(ctx, interaction, cid, inv, raw, reason, *, keeper=False, quiet=False, expected=None, bout=None):
    from cocbot.campaigns.quick_adjust import refuse_if_changed
    actor = interaction.user.id
    with get_conn(ctx.db_path) as conn:
        here = CampaignService(conn).campaign_for_channel(ctx.channel_id)
        public = bool(here and here.id == cid and not quiet)

        def write(tx, values):
            if expected:
                refuse_if_changed(CampaignService(tx), actor, cid, inv.id,
                                  {k: v for k, v in expected.items() if (values.get(k) or "").strip()})
            result = (keeper_adjust(tx, actor, cid, inv.id, values, reason, quiet) if keeper else
                      player_adjust(tx, actor, ctx.channel_id, values, reason))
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
                        console=bool(expected))

        offer = hit_choice(conn, ctx, interaction, cid, inv, raw, write, post, private=not public, reason=reason)
    if not offer:
        return False
    if bout:
        # A mixed Keeper form uses the same question and the same stale-form checks.
        await _ask_bout(ctx.db_path, interaction, ctx, cid, inv.id, inv.owner_user_id, inv.name, bout, raw,
                        lambda tx, over, v=raw: write(tx, _without_san(v, over)), post,
                        public=False, private_hit=not public, reason=reason)
        return True
    view, text = offer
    await interaction.response.send_message(text, view=view, ephemeral=not public)
    return True


async def player_command(db_path: str, interaction: discord.Interaction, hp: Optional[str], mp: Optional[str],
                         san: Optional[str], luck: Optional[str], reason: Optional[str]) -> None:
    ctx = _ctx(db_path, interaction)
    raw = {"hp": hp, "mp": mp, "san": san, "luck": luck}
    user, channel = interaction.user.id, getattr(interaction, "channel_id", None)
    found = None
    with get_conn(db_path) as conn:             # batch 14 S-2: a Sanity loss during a bout asks first
        here = CampaignService(conn).context(user, channel)
        if here is not None:
            from cocbot.campaigns.sanity_bouts import typed_loss_bout
            found = typed_loss_bout(conn, here.campaign.id, here.investigator.id, san)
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

        def write(conn, with_san: bool, values_raw=raw):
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
            return _assess(conn, user, quick_adjust(conn, user, resolve, values, reason), ctx.lang)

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
                        public=True, reason=reason,
                        ready=_ready(db_path, ctx.lang, user, lambda res: res.posted or bool(res.states)))
        return
    try:
        if here and hp and await _typed_hit(ctx, interaction, here.campaign.id, here.investigator, raw, reason):
            return
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    await _player_write(db_path, interaction, ctx, user, channel, raw, reason, None)


async def _player_write(db_path: str, interaction: discord.Interaction, ctx, user: object, channel: object, raw,
                        reason: Optional[str], said: Optional[str]) -> None:
    try:
        with get_conn(db_path) as db, one_tx(db) as conn:
            res = player_adjust(conn, user, channel, raw, reason)
            _, news = _assess(conn, user, res, ctx.lang)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if not res.changes:
        await _say(interaction, render("qa_nothing", ctx.lang))
        return
    # lane Un-c: a change fully stopped at a bound writes nothing; the result is shown to the caller only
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
            from cocbot.campaigns.sanity_bouts import typed_loss_bout      # batch 14 S-2: asked before writing
            found = typed_loss_bout(conn, camp.id, iid, san)
            entry = svc.entry(interaction.user.id, camp.id, iid) if found is not None else None
            here = svc.campaign_for_channel(channel)
            if hp and not found:
                inv = svc.entry(interaction.user.id, camp.id, iid).investigator
                if await _typed_hit(ctx, interaction, camp.id, inv, raw, reason, keeper=True, quiet=quiet):
                    return
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    keeper = interaction.user.id
    if entry is not None:
        # fix run FX14L, FL-3: a quiet change, or one made outside the campaign's channel, stays with the Keeper
        public = here is not None and here.id == camp.id and not quiet

        def write(conn, with_san: bool, values_raw=raw):
            values = _without_san(values_raw, with_san)
            if values is None:
                return None
            return _assess(conn, keeper, keeper_adjust(conn, keeper, camp.id, iid, values, reason, quiet), ctx.lang)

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
                        found, raw, write, post, public=False, private_hit=not public, reason=reason,
                        ready=_ready(db_path, ctx.lang, keeper, lambda res: public and (res.posted or bool(res.states))))
        return
    await _keeper_write(db_path, interaction, ctx, keeper, channel, camp.id, iid, raw, reason, quiet, None)


async def _keeper_write(db_path: str, interaction: discord.Interaction, ctx, keeper: object, channel: object,
                        campaign_id: int, iid: int, raw, reason: Optional[str], quiet: bool,
                        said: Optional[str]) -> None:
    try:
        with get_conn(db_path) as db, one_tx(db) as conn:
            res = keeper_adjust(conn, keeper, campaign_id, iid, raw, reason, quiet)
            _, news = _assess(conn, keeper, res, ctx.lang)
            here = CampaignService(conn).campaign_for_channel(channel)
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    if not res.changes:
        await _say(interaction, render("qa_nothing", ctx.lang))
        return
    public = (here is not None and here.id == res.campaign.id and not quiet
              and (res.posted or bool(res.states)))           # a hit at 0 that set a state, both rulesets
    await _post(db_path, interaction, res, ctx.lang, public=public, actor=keeper, said=said, assessed=news)


async def _say(interaction: discord.Interaction, text: str) -> None:
    if interaction.response.is_done():
        await interaction.followup.send(text, ephemeral=True)
    else:
        await interaction.response.send_message(text, ephemeral=True)


def _without_san(raw, with_san: bool):
    """Fix run FX14L, FL-4: the values typed, without the Sanity loss on "Still in the bout" (None: nothing else)."""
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
    """Fix run FX14X, X-1: what follows from a typed Sanity loss (the day's total, an insanity it sets) is worked out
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
                    private_hit=False, short=0, reason=None) -> None:
    """Batch 14 S-2: the Sanity loss form's bout question (sanity_loss_views.BoutQuestionView), asked before the typed
    change is written; "The bout is over" writes it as typed (every field). Fix run FX14L: "Still in the bout: no
    loss" writes the other fields typed (FL-4), the question is pinned to this investigator and player (FL-2), and
    every value typed is read as a number before the question is asked (FL-4: nothing is asked of an entry that would
    be refused anyway)."""
    from apps.discord_bot.sanity_loss_views import TypedLoss, ask_typed_bout
    from cocbot.ui.keeper_text import parse_adjust, resource_name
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
            from apps.discord_bot.zero_hit import typed_hits
            pending = inv and (any(_resistible_hits(conn, campaign_id, inv, given, short)) or
                               typed_hits(conn, campaign_id, inv, given, short))
    except CharacterError as e:
        await reply_error(interaction, e, ctx)
        return
    typed = ", ".join(f"{resource_name(f, lang)} {v}" for f, v in given.items())

    def validate(target, over):
        check_resources(target, {k: v for k, v in seen.items() if over or k != "san"})

    def checked_write(tx, over):
        svc = CampaignService(tx)
        validate(svc._view(svc._participant(campaign_id, investigator_id)), over)
        return write(tx, over)

    entry = TypedLoss(db_path, lang, name, checked_write, post, campaign_id=campaign_id, investigator_id=investigator_id,
                      player_id=player_id, san=f"{resource_name('san', lang)} {str(raw.get('san') or '').strip()}",
                      ready=ready, expected_bout=found[0])
    rest = ", ".join(f"{resource_name(f, lang)} {v}" for f, v in given.items() if f != "san")
    if pending:
        # The Keeper's answer selects the fields. Save the answer and those fields together on the hit press.
        from apps.discord_bot.sanity_loss_views import BoutQuestionView
        from cocbot.campaigns.sanity_bouts import end_bout
        from cocbot.characters.service import InvalidState
        from cocbot.i18n import Msg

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
                with get_conn(db_path) as db:
                    entry.recheck(db, actor)
                    target = CampaignService(db).entry(actor, campaign_id, investigator_id).investigator
                    validate(target, over)
                    offer = hit_choice(db, ctx, interaction, campaign_id, target, _without_san(raw, over),
                                       enter, announce, private=private_hit, short=short, reason=reason, bout=found)
                    if not offer:
                        raise InvalidState(Msg("pulp_changed"))
            except CharacterError as e:
                await reply_error(it, e, ctx)
                return
            view, text = offer
            await question._close(it, "fx18p_pending_all" if over else "fx18p_pending_rest")
            await it.followup.send(text, view=view, ephemeral=private_hit)

        question = BoutQuestionView(entry, campaign_id, found[0], name, answer=answer)
        question.asked = interaction
        text = render("fx18f3_bout", lang, name=name, bout=found[1], typed=typed, rest=rest)
        await interaction.response.send_message((text + details)[:2000], view=question, ephemeral=not public)
        return
    await ask_typed_bout(interaction, entry, campaign_id, found, typed, public=public, rest=rest)


async def _post(db_path: str, interaction: discord.Interaction, res, lang: str, public: bool,
                actor: Optional[object] = None, said: Optional[str] = None, followed=None,
                tough: bool = True, console: bool = False, assessed=None) -> None:
    """The result. Lane S1: a public post that marks a hero dying carries that player's buttons. Lane S2: what a Sanity
    loss brings (the day's total, insanity, Roll INT on a public post). One change that does both carries both
    (pulp_next.join_views). Batch 14 S-2: after the bout question, said (the Keeper's answer) comes first and the post
    goes out as a follow-up; actor is who typed the change. Batch 15, lane T: a public hit-point loss to a hero with Tough
    Guy carries its buttons (pulp_tough_guy.typed_view; tough False: the hit taken again, whose first post keeps them)."""
    from apps.discord_bot.pulp_next import con_view, dying_view, join_views
    from apps.discord_bot.sanity_day_views import follow, send_parts, send_post, with_lines
    actor = interaction.user.id if actor is None else actor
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
    dying = dying_view(db_path, states, lang, str(interaction.id)) if public else None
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
    con = con_view(db_path, res.campaign.id, res.investigator.id, hit, lang, str(interaction.id)) \
        if public else None                 # a big hit above 0: the player's Roll CON (as /pulp wound's)
    text = with_lines(result_text(res, lang, insanity_line=news is None, final=marks), lines, res.reason)
    if any(c.field == "hp" and c.loss for c in res.changes):     # lane CB: armour on the sheet, said (not taken off)
        from apps.discord_bot.combat_views import armour_note
        with get_conn(db_path) as conn:
            note = armour_note(conn, res.investigator.id, res.investigator.name, lang)
        if note:
            text += "\n" + note
    tg = None
    if public and tough:
        from apps.discord_bot.pulp_tough_guy import typed_view
        tg = typed_view(db_path, res.prior_hp or res, lang)
    try:
        joined = join_views(dying, con, view, tg)
    except ValueError:                      # no room left: the post keeps its other buttons
        joined = join_views(dying, con, view)
    if console:
        from apps.discord_bot.keeper_views import announce
        if not interaction.response.is_done():
            await _say(interaction, render("kp_applied", lang))
        await announce(interaction, db_path, res.campaign.id, "\n".join(filter(None, (said, text))), lang, joined)
        return
    if said is not None and not interaction.response.is_done():      # batch 15, lane T: a press's own answer
        text, said = f"{said}\n{text}", None
    if said is not None or interaction.response.is_done():
        text = text if said is None else f"{said}\n{text}"
        await send_parts(interaction.followup.send, interaction.followup.send, text, joined, ephemeral=not public)
        return
    await send_post(interaction, text, joined, ephemeral=not public)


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
