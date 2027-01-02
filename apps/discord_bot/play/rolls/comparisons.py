"""The decisions, notices and combat handoffs a contest can show after its answer."""
from dataclasses import replace
from functools import partial

import discord

from apps.discord_bot.posts import waiting as notices

from engine.discord import announcer, sheet_receipts, contests, delivery, replies, roll_address
from engine.discord.decision_types import Choice
from engine.discord.post_views import JoinedView, current_view, hold
from engine.errors import InvalidState
from engine.storage.connection import get_conn
from engine.table import results
from engine.text import limits
from engine.text.i18n import Msg, label, render
from engine.text.post_text import split_message
from cocbot.combat_luck import special_refusal
from cocbot.rolls import opposed
from cocbot.rolls.outcome import outcome
from cocbot.rolls.service import RollService
from apps.discord_bot.posts.questions import Decision, offers
from apps.discord_bot.play.combat.damage_views import opposed_damage
from apps.discord_bot.play.rolls.roll_actions import remove_spent, sent_roll

WINDOW = opposed.OPPOSED_WINDOW_SECONDS
RULINGS = ("tie", "defence", "swap")


def guard(tx, roll):
    """Bind a write to the roll's original table, including a previously unlinked channel."""
    from engine.storage.channel_links import linked_channel
    link = linked_channel(tx, roll.channel_id)
    if (link[0] if link else None) != roll.campaign_id:
        raise InvalidState(Msg("opposed_moved"))
    sheet_receipts.guard_link(tx, roll.channel_id)


def validate_question(tx, question, *, writing=True):
    """Copies of a comparison question share its revision, even when one side hasn't changed."""
    roll = RollService(tx)._get(question["roll_id"])
    if not roll or not roll.opposed_of:
        return
    first = RollService(tx)._get(roll.opposed_of)
    if writing:
        guard(tx, first)
    if not first.opposed_by:
        return
    context = results.post_context(tx, first.opposed_by, first.channel_id)
    if "questions" in context:
        if question["question_id"] not in context["questions"] or not current_revision(tx, first, context):
            raise InvalidState(Msg("opposed_closed"))
    elif question.get("message_id"):
        post = results.post_id(tx, first.opposed_by, first.channel_id)
        if post and str(question["message_id"]) != post:
            raise InvalidState(Msg("opposed_closed"))


def current_revision(tx, first, context):
    if context.get("retired"):
        return False
    if "revision" not in context:
        return True
    out = contests.position(tx, first.id).comparison.detail
    return out is not None and list(_signature(out)) == context["revision"]


def current_control(tx, first, message, *, damage=False):
    """An old public address never reopens an action on a newer comparison."""
    if not first.opposed_by or not message or getattr(getattr(message, "flags", None), "ephemeral", False):
        return True
    channel = first.channel_id
    post = results.post_id(tx, first.opposed_by, channel)
    context = results.post_context(tx, first.opposed_by, channel)
    # Older posts stored only the main address even with separate damage controls.
    expected = context.get("lower", post) if damage else post
    return current_revision(tx, first, context) and (
        not post or "swap" not in context or str(getattr(message, "id", None)) == expected)


def stored_ruling(tx, path, question, lang):
    """A menu in history or a press on the table carries the original decision, never a new price."""
    from apps.discord_bot.play.rolls.contest import Contest
    svc = RollService(tx)
    first = svc._get(question["roll_id"])
    if not first or first.private:
        return None
    out = contests.position(tx, first.id).comparison.detail
    if not out:
        return None
    kind = question["kind"]
    context = results.post_context(tx, out.second.id, first.channel_id)
    if not current_revision(tx, first, context) or kind in context and context[kind] != question["question_id"]:
        raise InvalidState(Msg("opposed_closed"))
    offer = opposed.tie_luck(svc, out) if kind == "tie" else None
    parent = Contest(path, first, first.investigator_name or "?", lang, recovery=True)
    return ruling(parent, out, kind, offer, existing=question)


def judge_button(key, lang, campaign):
    if not campaign:
        return label(key, lang, limits.BUTTON_LABEL)
    return label("tr1_keeper_button", lang, limits.BUTTON_LABEL, action={l: render(key, l) for l in ("en", "zh")})


def ruling(p, out, kind, offer=None, *, existing=None):
    """The same choices and the same stored terms on the table and in a private copy."""
    first, lang = out.first, p.lang
    cid, rid = first.campaign_id, first.id
    if kind == "tie" and not offer:
        return None
    rule, judges, terms = opposed.judge_terms(out, kind, offer)
    if existing:
        if kind == "tie" and terms["data"] != existing["snapshot"]["data"]:
            return None
        terms["existing"] = existing
    if kind == "tie":
        choices = [Choice(kind, label("sw_d_btn_tie", lang, limits.BUTTON_LABEL, cost=offer.cost), "success", "🍀")]
    elif kind == "swap":
        choices = [Choice(kind, judge_button("fx12b_btn_swap", lang, cid), emoji="🔁")]
    else:
        choices = opposed.defence_offers(out, lambda key: judge_button(key, lang, cid))
        if not choices:
            return None

    def store(*buttons):
        decision = Decision(*buttons)
        if kind == "tie":
            return decision.ask(p.db_path, "tie", rule, **terms)
        if kind == "swap":
            return decision.ask(p.db_path, "swap", rule, **terms)
        return decision.ask(p.db_path, "defence", rule, **terms)

    def judge(tx, it, key):
        context = results.post_context(tx, out.second.id, first.channel_id)
        guard(tx, first)
        if (not current_revision(tx, first, context) or getattr(group, "joined", group).is_finished()
                or kind in context and context[kind] != group.question_id):
            raise InvalidState(Msg("opposed_closed"))
        return opposed.adjudicate(tx, rid, it.user.id, key, it.id)

    async def publish(it, group, result):
        new, already = result
        getattr(group, "joined", group).answered = True
        if already:
            loc = replies.language(p.db_path, it)
            return await replies.private(it, render(already, loc) + "\n" + p.text(new, loc),
                                         allowed_mentions=discord.AllowedMentions.none())

        show = post_outcome(p, it, new, it.response.send_message, decision=(kind, group))
        await replies.committed(it, show, number=new.second.id, path=p.db_path)

    group = contests.ruling(p.db_path, WINDOW, choices, store, judge, publish, number=rid, lang=lang, admit=judges)
    group.ruling_kind = kind
    if kind == "tie":
        group.luck_button = group.children[0]
    if kind == "swap":
        group.swap_button = group.children[0]
    return group


def side_luck(tx, parent, roll, *, private=False):
    item = contests.side(tx, roll.id, roll.user_id, roll.investigator_id, roll.channel_id, "luck", parent.lang,
                         private=private, address=lambda b: f"opposed_luck:{roll.id}:{b.digest}")
    if item:
        item.host = parent
    return item


def _extras(view, p, out):
    from apps.discord_bot.play.combat.combat_luck_views import fumble_button, _fumble_text
    from apps.discord_bot.play.combat.fumbles import offer_fumble
    from apps.discord_bot.play.combat.talent_run_controls import controls
    group = announcer.View(timeout=WINDOW)
    sides = out.first, out.second
    with get_conn(p.db_path) as tx:
        if out.by != "firearm":
            for roll in sides:
                item = side_luck(tx, p, roll)
                if item:
                    group.add_item(item)
                    view.__dict__.setdefault("side_luck_buttons", []).append(item)
            for roll in sides:
                if offer_fumble(tx, roll) and special_refusal(tx, roll) is None:
                    fumble_button(group, p.db_path, roll, _fumble_text(roll, p.lang), p.lang,
                                  partial(remove_spent, view, p.db_path, roll.id))
        if out.by != "ask":
            for roll in sides:
                draw = controls(tx, roll, p.db_path, p.lang, p)
                if draw:
                    draw(group)
    if group.children:
        view.include(group)


def _body(p, out, view):
    lines = [view.lead, p.text(out, p.lang), *view.tail]
    if getattr(view, "buttons", None):
        from cocbot.ui.roll_text import tick_instructions
        with get_conn(p.db_path) as tx:
            for roll in (out.first, out.second):
                if roll.id in view.buttons:
                    lines.extend(tick_instructions(tx, roll, p.lang))
    if getattr(view, "side_luck_buttons", None):
        lines.append(render("tr1_luck_damage" if out.by == "ask" or out.combat else "tr1_luck", p.lang))
    return "\n".join(filter(None, lines))


class Comparison(JoinedView):
    async def interaction_check(self, interaction):
        p = self.comparison_parent
        with get_conn(p.db_path) as tx:
            out = contests.position(tx, p.roll_id).comparison.detail
        if (self.is_finished() or getattr(self, "_superseded", False)
                or not out or self.signature != _signature(out)):
            code = "nb_used" if getattr(self, "answered", False) else "opposed_closed"
            await replies.reply_error(interaction, InvalidState(Msg(code)), p.db_path)
            return False
        return True


async def _draw(p, interaction, out, send, lead, *, fresh=False):
    from apps.discord_bot.play.rolls.improvement_views import opposed_tick_view, withdrawn_line
    with get_conn(p.db_path) as tx:
        current = contests.position(tx, p.roll_id).comparison.detail
    out = replace(current, ticks_back=out.ticks_back, hh_back=out.hh_back)
    view = Comparison([], compact=True)
    view.comparison_parent, view.lead = p, lead
    view.tail = [withdrawn_line(p.db_path, key, p.lang) for key in out.ticks_back]
    for b in out.hh_back:
        view.tail.append(render("fx13y_hh_back_failed" if b.get("failed") else "fx13y_hh_back", p.lang, **b))
    damage = extra = None
    view.below = None
    if out.by == "ask":
        view.include(ruling(p, out, "defence"))
    else:
        with get_conn(p.db_path) as tx:
            extra, damage = opposed_damage(tx, p.db_path, out, p.lang)
        tick = opposed_tick_view(p.db_path, out, p.lang)
        if tick:
            view.include(tick)
            view.buttons = tick.buttons
            view.below = damage
        elif damage:
            view.include(damage)
            view.damage_buttons = damage.damage_buttons
            view.roll_id = damage.roll_id
        if extra and not view.below:
            view.tail.append(extra)
    if out.assumed == "started" and out.by == "ask":
        _swap(view, p, out)
    _extras(view, p, out)
    if out.assumed == "started" and out.by != "ask":
        _swap(view, p, out)
    view.signature = _signature(out)
    text = _body(p, out, view)
    sent = await contests.parts(interaction, send, text, view if view.children else None, path=p.db_path, fresh=fresh)
    p.comparison = view
    view.tie = None
    context = dict.fromkeys(RULINGS)
    context.update(revision=view.signature, questions=sorted(q.question_id for q in offers(view)))
    for group in view.parts:
        if hasattr(group, "ruling_kind"):
            context[group.ruling_kind] = group.question_id
    try:
        # A visible button can be pressed before a later part returns.
        if view.below:
            await sent_roll(interaction, p.db_path, out.second, None, sent, context=context)
        await _consequences(p, interaction, out, view, extra)
    finally:
        if view.tie:
            context["tie"] = view.tie.question_id
        for name, part in (("lower", view.below), ("prompt", view.tie)):
            address = roll_address.public_address(out.first.channel_id, getattr(part, "message", None))
            if address:
                context[name] = address[1]
        await sent_roll(interaction, p.db_path, out.second, None, sent, context=context)


async def _consequences(p, interaction, out, view, extra):
    if view.below:
        await contests.parts(interaction, None, extra, view.below, path=p.db_path)
    with get_conn(p.db_path) as tx:
        offer = opposed.tie_luck(RollService(tx), out)
    if offer:
        view.tie = ruling(p, out, "tie", offer)
        text = render("sw_d_tie_offer", p.lang, name=offer.roll.investigator_name or "?", cost=offer.cost,
                      natural=f"{offer.roll.natural:02d}", luck=offer.luck)
        contests.check_destination(p.db_path, out.first.channel_id)
        tie = await interaction.followup.send(content=limits.fit(text, limits.MESSAGE), view=view.tie, wait=True,
                                             allowed_mentions=discord.AllowedMentions.none())
        hold(view.tie, tie)
        contests.watch(interaction, view.tie)


def _previous(p, it, tx, out, fallback):
    channel = out.first.channel_id
    mid = results.post_id(tx, out.second.id, channel)
    context = results.post_context(tx, out.second.id, channel)
    old = contests.live(getattr(it, "client", None), mid) or getattr(p, "comparison", None)
    if mid and old and str(getattr(old.message, "id", None)) != mid:
        old = None
    return (contests.Previous.find(it, channel, old, mid, fallback),
            contests.Previous.find(it, channel, getattr(old, "below", None), context.get("lower")),
            contests.Previous.find(it, channel, getattr(old, "tie", None), context.get("prompt")))


async def post_outcome(p, interaction, out, send, lead="", *, decision=None):
    async with contests.publication(interaction, p.db_path, p.roll_id) as queued:
        if queued or decision and interaction.response.is_done():
            send = None
        await _publish(p, interaction, out, send, lead, decision=decision)


async def _publish(p, it, out, send, lead, *, decision=None, source=None, recovered=False):
    """Close only the superseded controls. A failed cleanup cannot cancel the new judgement."""
    kind, group = decision or (None, None)
    pressed = getattr(it, "message", None)
    private = getattr(getattr(pressed, "flags", None), "ephemeral", False)
    with get_conn(p.db_path) as tx:
        prior, lower, prompt = _previous(p, it, tx, out, source)
        # Under the publication lock, before _draw asks either alternative. Even
        # an in-place correction on the same post replaces the decision IDs.
        opposed.supersede_rulings(tx, out.first.id)
    close_first = decision and (kind != "tie" or private) and pressed is not None
    missing = False
    if close_first:
        extra = (dict(content=render("fx12b_swap_old", p.lang), allowed_mentions=discord.AllowedMentions.none())
                 if private and kind == "swap" else notices.retired_comparison(pressed))
        missing = not await contests.retire(it, p.db_path, pressed, pressed=True,
                                            view=getattr(group, "joined", group), **extra)
        if not it.response.is_done():
            await it.response.defer()
        send = None
    cleared = close_first and not private and (not prior.address or str(getattr(pressed, "id", None)) == prior.address)
    if cleared and prior.message is None:
        prior.message = pressed
    if cleared and kind == "swap":
        missing |= not await lower.close(it, p.db_path)

    target = prior.message
    editing = recovered and target is not None
    previous = getattr(p, "comparison", None)
    try:
        if editing:
            async def correct(**kw):
                try:
                    sent = await target.edit(**{"view": None, **kw})
                except discord.NotFound as error:
                    if error.code != 10008 and not (not error.code and error.response.reason == "Unknown Message"):
                        raise
                    contests.check_destination(p.db_path, out.first.channel_id)
                    return await it.followup.send(wait=True, **kw)
                delivery.shown(it)
                return sent
            async with delivery.edit_lock(p.db_path, out.first.channel_id, getattr(target, "id", None)):
                await _draw(p, it, out, correct, lead)
        else:
            await _draw(p, it, out, send, lead, fresh=not recovered)
    finally:
        if not (cleared and kind == "swap"):
            missing |= not await lower.close(it, p.db_path)
        if kind == "tie" and not private:
            missing |= not await contests.retire(it, p.db_path, pressed, view=group)
        else:
            missing |= not await prompt.close(it, p.db_path)
        if getattr(p, "comparison", None) is previous and (prior.address or prior.message):
            # The main send failed. Invalidate all old questions even if the
            # cleanup edit itself is refused. Never retry a comparison here.
            if prior.address:
                results.note_post(p.db_path, out.first.id, out.second.id, out.first.channel_id, prior.address,
                                  context=dict(dict.fromkeys(RULINGS), retired=True, questions=[]))
            text = render("opposed_saved", p.lang, first=out.first.shown, second=out.second.shown)
            # A pressed card we cleared ourselves is no longer held by its old view.
            await contests.retire(it, p.db_path, prior.message, view=None if cleared else prior.view,
                                  embed=discord.Embed(description=text), cleanup=notices.retired_comparison)
        elif editing:
            if prior.view:
                prior.view.stop()
        elif prior.message is not None:
            # Comparisons are text posts. An embed leaves the original verdict and
            # any receipt intact even on a full-length or partial Discord message.
            key = "opposed_judged"
            note = render(key, p.lang, first=out.first.shown, second=out.second.shown)
            missing |= not await contests.retire(it, p.db_path, prior.message, view=None if cleared else prior.view,
                                                 embed=discord.Embed(description=note),
                                                 cleanup=notices.retired_comparison)
        elif not cleared:
            missing |= not await prior.close(it, p.db_path)
    if missing:
        await replies.delivery_problem(it, out.second.id, path=p.db_path, partial=True, stage="lookup")


def _swap(view, p, out):
    group = ruling(p, out, "swap")
    view.include(group)
    view.swap_button = group.swap_button


def _signature(out):
    return (out.first.state_version, out.second.state_version, out.by, out.assumed,
            out.winner.id if out.winner else None)


async def refresh_tick(group, interaction, roll, edit):
    view = group.joined
    p = view.comparison_parent
    message = getattr(interaction, "message", None)
    with get_conn(p.db_path) as tx:
        out = contests.position(tx, roll.opposed_of).comparison.detail
        target = results.post_id(tx, out.second.id, roll.channel_id)
    if (not current_view(view, message) or (target and str(getattr(message, "id", None)) != target)
            or view.signature != _signature(out)):
        return await replies.private(interaction, render("b3_ticked_line", p.lang, skill=roll.subject_label))
    text = "\n".join(filter(None, (view.receipt, _body(p, out, view))))
    changes = sheet_receipts.Receipt(message=message)
    parts = split_message("\n".join(filter(None, (split_message(text)[-1], changes.text))))
    with view.without(group.buttons[roll.id]):
        contests.check_destination(p.db_path, roll.channel_id)
        await edit(content=parts[0], view=view if view.children else None)
    for part in parts[1:]:
        contests.check_destination(p.db_path, roll.channel_id)
        await interaction.followup.send(part, allowed_mentions=discord.AllowedMentions.none())
    changes.claim()


async def _starter(p, it, roll, target):
    if target is None:
        return await replies.delivery_problem(it, roll.id, path=p.db_path)
    async with delivery.edit_lock(p.db_path, roll.channel_id, target.id):
        post = await roll_address.read_for_edit(target, roll.channel_id)
        with get_conn(p.db_path) as tx:
            first = RollService(tx)._get(p.roll_id)
        fresh = type(p)(p.db_path, first, p.names[first.id], p.lang)
        shown = None if first.opposed_by else fresh
        contests.check_destination(p.db_path, roll.channel_id)
        cleared = notices.finished_roll(post, "notice_opposed") if first.opposed_by else {}
        await target.edit(embed=fresh.embed(first, started=bool(shown)), view=shown,
                          allowed_mentions=discord.AllowedMentions.none(), **cleared)
        delivery.shown(it)
        hold(shown, target)
        contests.watch(it, shown)
    await announcer.deliver(p.db_path, it=it)


def after_luck(p, message, *, recovered=False, invitation=False):
    async def after(it, roll, follow):
        async with contests.publication(it, p.db_path, p.roll_id):
            with get_conn(p.db_path) as tx:
                current = contests.position(tx, p.roll_id).comparison.detail
                if not current:
                    target = roll_address.original(it, tx, p.roll_id) if recovered else message
            if not current:
                return await _starter(p, it, roll, target or message)
            changes = (follow or {}).get("opposed") or {}
            out = replace(current, ticks_back=tuple(changes.get("ticks_back") or ()),
                          hh_back=tuple(changes.get("hh_back") or ()))
            lead = render("b15l_opp_luck", p.lang, name=roll.investigator_name or "?", id=roll.shown,
                          cost=roll.luck_spent, natural=f"{roll.natural:02d}", effective=f"{roll.effective:02d}",
                          level=render(f"lvl_{outcome(roll).rolled.name}", p.lang))
            await _publish(p, it, out, None, lead,
                           source=None if invitation else message, recovered=recovered)
    return after
