"""Adapt old roll addresses and host the controls on the viewer's private result."""
from __future__ import annotations

import re
import discord

from engine.table import audience, shown_ids
from engine.discord import action_groups, announcer, decisions, replies
from engine.table.confirmation import OfferButton
from engine.table.records import About, Outcome, Version
from engine.text import limits
from engine.text.i18n import label
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import render
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.campaigns.sanity_loss import can_enter, is_sanity_roll
from cocbot.campaigns.standing import may_roll_damage
from cocbot.rolls import history
from cocbot.rolls.outcome import outcome
from cocbot.rolls.service import RollService
from apps.discord_bot.play.rolls.roll_actions import roll_number as _roll_number


def project(bot, interaction, number, lang):
    path, user = bot.db_path, interaction.user.id
    channel = getattr(interaction, "channel_id", None)
    if number is None:
        return history.recent(path, user, lang, channel), None, None
    view, line = recover_roll_controls(bot, user, number, channel, interaction.user.display_name, lang)
    display, line, damage = history.projection(path, user, channel, number, lang, controls=view is not None,
                                              line=line, show_luck=bool(getattr(view, "luck_button", None)))
    if damage:
        from apps.discord_bot.play.combat.damage_text import damage_text
        line = damage_text(damage, lang, luck=False, db_path=path)
    return display, line, view


def roll_hint(db_path, interaction, custom, question):
    """(the roll number to give the presser, whether a roll is behind the control). The number comes from the post's
    roll footer, a roll: id or the stored question, and is given only for the presser's own roll made in this
    channel: anyone else gets no number (it is only a hint, never authority, and not theirs to see)."""
    footer = _roll_number(interaction.message)
    with get_conn(db_path) as conn:
        number = shown_ids.resolve(conn, footer) if footer else None
        if not footer and len(custom) == 3 and custom[0] == "roll" and custom[1].isdecimal():
            number = custom[1]
        return history.hint(conn, interaction.user.id, interaction.channel_id, str(number) if number else None, question)


def _join(offers, lang):
    from apps.discord_bot.recovery.question_recovery import Offers
    return Offers(offers)


def recover_roll_controls(bot, user_id: object, roll_id: int, channel_id: object, display_name: str, lang: str):
    """Bind the final private screen, whether stored, rebuilt or joined, to its viewer."""
    from engine.discord.post_views import JoinedView
    view, line = _controls(bot, user_id, roll_id, channel_id, display_name, lang)
    if isinstance(view, JoinedView):
        view.bind_pages(user_id, f"rollpage:{roll_id}:{user_id}")
    return view, line


def _controls(bot, user_id, roll_id, channel_id, display_name, lang):
    """Add the roller's live options alongside any saved questions or unrolled damage."""
    db_path = bot.db_path
    from apps.discord_bot.play.rolls.roll_views import RollActionsView
    with get_conn(db_path) as conn:
        # Keep only questions from the concealed post itself (e.g. a run).
        if concealed_campaign(conn, roll_id) is not None:
            from apps.discord_bot.recovery.question_recovery import recover
            from apps.discord_bot.keeper.sheet_and_check import recover_post
            post = recover_post(conn, db_path, user_id, channel_id, roll_id, display_name, lang)
            view, line = recover(db_path, user_id, channel_id, lang, roll=roll_id)
            if not post or not view:
                return post or view, line
            offers = [(post, None), (view, line)]
            return _join(offers, lang), line
    view, line = _stored_controls(db_path, user_id, roll_id, channel_id, display_name, lang)
    with get_conn(db_path) as conn:
        svc = RollService(conn)
        roll = svc._get(roll_id)
        if roll and roll.opposed_of:
            from apps.discord_bot.play.rolls.contest import recover_control
            from apps.discord_bot.play.rolls.luck_offers import LuckMenu
            # An open menu already offers the exact prices. Keep it alongside any Tick.
            if any(isinstance(getattr(item, "question", None), LuckMenu)
                   for item in getattr(view, "children", ())):
                return view, line
            choices = recover_control(conn, db_path, roll, user_id, channel_id, lang, bot=bot)
            if not choices or not view:
                return choices or view, line
            offers = [(view, line), (choices, None)]
            return _join(offers, lang), line
        from apps.discord_bot.play.wounds.heal_views import HealPickView
        from apps.discord_bot.play.sanity.psychoanalysis_views import PatientPickView
        menus = [getattr(item, "question", None) for item in getattr(view, "children", ())]
        picks = [m for m in menus if isinstance(m, HealPickView)]
        listed = {iid for m in picks for iid in m.people} if picks else None
        options = history.options(conn, roll, user_id, channel_id, listed)
        if options.get("push") or options.get("luck"):
            from apps.discord_bot.play.rolls.offer_posts import choices as quoted
            available = quoted(conn, roll, detail=True)
            for key in ("push", "luck"):
                if options.get(key):
                    options[key] = available.get(key)
    if getattr(view, "push_button", None):
        options["push"] = False
    if getattr(view, "luck_button", None):
        options["luck"] = False
    if any(isinstance(m, PatientPickView) and m.what == "treat" for m in menus):
        options["treat"] = False
    if not any(options.values()):
        return view, line
    choices = RollActionsView(db_path, roll, display_name, lang, recovery=True, **options)
    if view is None:
        return choices, line
    return _join([(view, line), (choices, None)], lang), line


def loss_control(conn, db_path, roll, user, channel, lang):
    from apps.discord_bot.play.rolls.roll_views import RollActionsView
    if is_sanity_roll(roll) and roll.channel_id == str(channel) and can_enter(conn, user, roll.id):
        view = RollActionsView(db_path, roll, roll.investigator_name, lang, luck=False, sanity=True)
        view.recovery = True
        return view


def _stored_controls(db_path, user_id, roll_id, channel_id, display_name, lang):
    """Recover unrolled damage and outstanding rulings in the original channel.
    Only the roller or a campaign Keeper may retrieve the controls."""
    from apps.discord_bot.play.combat.damage_views import opposed_damage
    from apps.discord_bot.play.rolls.roll_views import RollActionsView
    from apps.discord_bot.recovery.question_recovery import recover
    view, prompt = recover(db_path, user_id, channel_id, lang, roll=roll_id)
    if view:
        return view, prompt
    with get_conn(db_path) as conn:
        roll = RollService(conn)._get(int(roll_id))
        if is_sanity_roll(roll):
            return loss_control(conn, db_path, roll, user_id, channel_id, lang), None
        # whoever may press Roll damage on the roll's own post (its roller, a Keeper who rolled
        # it for an absent player: cocbot.campaigns.standing.may_roll_damage), and the winning side of an opposed roll
        if roll is None or not may_roll_damage(conn, roll, user_id):
            return None, None
        if history.campaign_post(conn, roll, channel_id):
            from apps.discord_bot.play.rolls.roll_views import roll_view
            recovered = roll_view(db_path, roll, roll.investigator_name, lang, recovery=True)
            if recovered:
                return recovered, render("fx17b2_wait", lang, id=roll.shown) if outcome(roll).waiting else None
        try:
            damage, out, line = history.pending_damage(conn, roll, channel_id, lang)
        except CharacterError as error:
            return None, replies.error_text(error, lang, db_path)
        if out:
            line, view = opposed_damage(conn, db_path, out, lang)
            return view, line
    if damage:
        return RollActionsView(db_path, roll, display_name, lang, luck=False, damage=damage), None
    return None, line


def resume_push(path, question, data):
    async def resume(it):
        await _press(path, it, question["roll_id"], "push", replies.language(path, it),
                     line=data["line"], encoded=data.get("offer"), request_id=data["request"],
                     private_origin=data.get("private_origin", False))
    return resume


def _price(it, question, item, roll):
    """Match the original quote, even when it has since become unaffordable."""
    from engine.discord.controls import bare
    from engine.text.i18n import localize, utc_epoch
    from cocbot.rolls.offers import luck_price
    from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
    from cocbot.ui.roll_text import difficulty_name
    prefix = f"question:{question['question_id']}:"
    custom = bare(item.custom_id)
    if not custom.startswith(prefix):
        return None
    suffix = custom[len(prefix):]
    data = question["snapshot"]["data"]
    options = data["options"]
    if roll.opposed_of:
        if suffix == "cancel":
            return suffix
        return next((key for key, _ in options if suffix == "buy_" + key), None)
    about = About("test", roll.id)
    reads = (Version("test", roll.id, data["version"] + 1),)
    until = int(utc_epoch(roll.created_at)) + LUCK_WINDOW_SECONDS
    quoted = [luck_price(key, cost, until, reads) for key, cost in options]
    if len(suffix) == 16:
        keys = [key for (key, _), offer in zip(options, quoted)
                if OfferButton.shown(about, offer).digest == suffix]
        return keys[0] if len(keys) == 1 else None

    # A legacy random ID carries no terms. Require the button's position
    # within this question's complete menu AND the corresponding price.
    if not re.fullmatch("[0-9a-f]{32}", suffix):
        return None
    group = [bare(b.custom_id) for row in getattr(it.message, "components", ()) for b in row.children
             if bare(getattr(b, "custom_id", None) or "").startswith(prefix)]
    if len(group) != len(options) + 1 or len(set(group)) != len(group) or custom not in group:
        return None
    pos = group.index(custom)
    languages = ("en", "zh", "both")
    if pos == len(options):
        if any(item.label == label("kp_btn_cancel", lang, limits.BUTTON_LABEL) for lang in languages):
            return "cancel"
        return None
    matches = set()
    for lang in languages:
        labels = limits.distinct([localize(o.label, lang) for o in quoted], limits.BUTTON_LABEL, separators=())
        for n, (key, cost) in enumerate(options):
            old = render("luck_option_short", lang, difficulty=difficulty_name(key, lang), cost=cost)
            if item.label in (old[:limits.BUTTON_LABEL], labels[n]):
                matches.add(n)
    return options[pos][0] if matches == {pos} else None


async def restore_price(path, it, question, item, lang):
    from types import SimpleNamespace
    from apps.discord_bot.play.rolls.luck_offers import restore
    from apps.discord_bot.play.rolls.offer_posts import CheckPost
    from engine.table import audience, results
    number = question["roll_id"]
    data = question["snapshot"]["data"]
    with get_conn(path) as tx:
        subject, _ = results.test_subject(tx, number)
    if not await replies.admit(it, audience.ACTOR, subject, path, channel=True):
        return
    with get_conn(path) as tx:
        roll = RollService(tx)._get(number)
        key = _price(it, question, item, roll) if item else None
        if not key or not replies.on_private_control(it):
            menu = None
        else:
            menu = restore(tx, path, question, lang, roll)
    if not menu:
        return await replies.private(it, render("tr3_dead_roll", lang, id=roll.shown if roll else "?"))
    if key == "cancel":
        return await menu.cancel_button.callback(it)
    if key in menu.options and question["status"] == "open" and data["version"] == roll.state_version:
        return await menu.options[key].callback(it)
    host = CheckPost(menu, SimpleNamespace(key="luck_" + key), roll, lang)
    why = "already_answered" if question["status"] != "open" else "out_of_date"
    await host.refused(it, Outcome("refused", why=why))


async def old_offer(path, it, raw, item, question, lang):
    """Pre-group check controls. Neither the caption nor the address grants authority."""
    modal = it.type is discord.InteractionType.modal_submit
    if not modal and (it.data or {}).get("component_type") != 2:
        return False
    if question and question["kind"] == "roll.casting" and not modal:
        from apps.discord_bot.play.rolls.failed_casting import casting_button
        with get_conn(path) as tx:
            roll = RollService(tx)._get(question["roll_id"])
        if not item or not roll:
            await replies.refuse(it, "gone", path)
        else:
            await announcer.run(it, casting_button(path, roll, lang, prior=question).callback, it, control=True)
        return True
    page = re.fullmatch(r"rollpage:(0|[1-9][0-9]{0,17}):(?:([0-9]{1,20}):)?([0-9]{1,6}):(?:-?1|0)", raw)
    if page and not modal:
        from engine.discord import rolls
        from engine.discord.post_views import JoinedView
        if replies.on_private_control(it):
            owner = page[2]
            if not owner:
                with get_conn(path) as tx:
                    roll = RollService(tx)._get(int(page[1]))
                    owner = roll.user_id if roll else None
            if not await replies.admit(it, *audience.private_copy(owner), path):
                return True
        if not item or page[1] == "0":
            await replies.private(it, render("roll_pages_expired", lang))
            return True

        def turn(bot, interaction, number, language):
            display, line, view = project(bot, interaction, number, language)
            if isinstance(view, JoinedView) and view.paged:
                view.open_page(int(page[3]))
            elif display is not None or view is not None:
                # A composite may now project to just one roll or a different list of
                # decisions. Don't return a bare card or silently reset to the first prompt.
                return None, render("roll_pages_expired", language), None
            return display, line, view

        # Recover only the controls this viewer may see, in a private copy.
        await rolls.history(it, int(page[1]), bot=it.client, project=turn)
        return True
    if question and not modal and question["kind"] == "psychic.hit":
        from apps.discord_bot.play.rolls.push_delivery import settled_hit
        return await settled_hit(path, it, question["question_id"])
    if question and question["kind"] == "luck" and not modal and (item or getattr(it.message, "components", None)):
        from cocbot.combat_luck import on_a_post
        with get_conn(path) as tx:
            roll = RollService(tx)._get(question["roll_id"])
            if not roll or on_a_post(tx, roll) and not (
                    roll.opposed_of and raw.split(":")[-1].startswith(("buy_", "cancel"))):
                return False
        await announcer.run(it, restore_price, path, it, question, item, lang, control=True)
        return True
    if question and question["kind"] in ("push", "tick"):
        key, number = question["kind"], question["roll_id"]
        with get_conn(path) as tx:
            roll = RollService(tx)._get(number)
        if not roll or roll.opposed_of or key == "tick" and modal:
            return False
        if question["status"] != "open" or question["snapshot"]["data"]["version"] != roll.state_version:
            from cocbot.campaigns import questions
            from engine.errors import InvalidState
            from engine.text.i18n import Msg
            try:
                with get_conn(path) as tx, questions.answering(
                        tx, question["question_id"], it.user.id, it.channel_id, key,
                        public=not (modal or replies.on_private_control(it))):
                    raise InvalidState(Msg("roll_changed"))
            except CharacterError as error:
                await replies.reply_error(it, error, path)
            return True
        line = None
        if modal:
            values = list(decisions.form_values(it.data).values())
            if len(values) != 1 or values[0] is None:
                await replies.private(it, render("action_again", lang))
                return True
            line = values[0]
        await announcer.run(it, _press, path, it, number, key, lang, line=line, question=question, control=True)
        return True
    if modal or not item or not re.fullmatch(r"(?:roll:[0-9]{1,18}:)?[0-9a-f]{32}", raw):
        return False
    labels = {label(code, language, limits.BUTTON_LABEL): key
              for key, codes in (("push", ("push_button",)),
                                 ("luck", ("luck_button", "tr1_luck_heal", "sfb_luck_hit", "sfb_luck_retry")))
              for code in codes for language in ("en", "zh", "both")}
    key = labels.get(getattr(item, "label", None))
    if not key:
        return False
    footer = _roll_number(it.message)
    if not footer and raw.startswith("roll:"):
        number = raw.split(":")[1]
    else:
        if not footer:
            for embed in it.message.embeds:
                match = re.match(r"🎲 (?:Roll|检定) #([0-9a-fA-F]{1,18}) — ", embed.title or "")
                if match:
                    footer = match[1]
                    break
        with get_conn(path) as tx:
            number = shown_ids.resolve(tx, footer) if footer else None
    if not number or len(str(number)) > 18:
        return False
    await announcer.run(it, _press, path, it, int(number), key, lang, control=True)
    return True


async def _press(path, it, number, key, lang, *, line=None, question=None, encoded=None, request_id=None, private_origin=False):
    from apps.discord_bot.play.rolls.offer_posts import choices
    from apps.discord_bot.play.rolls.roll_views import RollActionsView
    from apps.discord_bot.posts.questions import Decision
    with get_conn(path) as tx:
        roll = RollService(tx)._get(number)
        offer = choices(tx, roll).get(key) if roll else None
    if not roll:
        return await replies.refuse(it, "gone", path)
    if not offer:
        # A withdrawn offer can explain the old press, never grant it.
        from apps.discord_bot.play.rolls.offer_posts import CheckPost
        from types import SimpleNamespace
        from engine.table import results
        with get_conn(path) as tx:
            subject, _ = results.test_subject(tx, number)
        host = CheckPost(SimpleNamespace(db_path=path, display_name=it.user.display_name), SimpleNamespace(key=key), roll, lang)
        if await host.admit(it, subject, line is not None):
            await host.refused(it, Outcome("refused", why="out_of_date"))
        return
    parent = RollActionsView(path, roll, it.user.display_name, lang, luck=False)
    parent.private_origin = private_origin
    parent.recovery = key == "luck" and replies.on_private_control(it)
    if question:
        prior = parent.prior = Decision()
        prior.question_db, prior.question_id = path, question["question_id"]
    shown = encoded or OfferButton.shown(About("test", number), offer).encode()
    custom = action_groups.PREFIX + ("p:" if roll.private else "c:") + shown
    return await action_groups.press(it, custom, parent=parent, line=line, request_id=request_id)


def expired_action(path, it, pressed, items, lang):
    """Recognise an expired confirmation or re-offer one action from its current roll.

    Older public shot and comparison posts had no roll in the button ID. Their
    printed numbers identify candidates only. Require one matching live offer,
    the right actor, channel and current terms. Never run an action on this press.
    """
    from engine.discord.controls import bare
    caption = getattr(pressed, "label", None)
    if not caption:
        return
    body = getattr(it.message, "content", "") or ""
    languages = ("en", "zh", "both")
    for loc in languages:
        if caption == label("fx18w_use", loc, 80):
            return render("restart_understanding", lang), None
        if replies.on_private_control(it):
            if any(getattr(b, "label", None) == label("s3_btn_rec_again", loc, 80) for b in items):
                return render("s3_rec_expired", lang), None
            warning = render("b15r_confirm_down", loc, people="{}").split("{}")[-1]
            if body.endswith(warning):
                return render("restart_party_prompt", lang), None
    raw = bare(pressed.custom_id)
    footer = _roll_number(it.message)
    if not footer and not raw.startswith("roll:") and str(getattr(pressed, "emoji", "")) not in ("🍀", "🎯"):
        return
    with get_conn(path) as tx:
        if raw.startswith("roll:"):
            candidates = [int(raw.split(":")[1])]
        else:
            ids = [footer] if footer else set(re.findall(r"#([0-9a-fA-F]{1,18})\b", body))
            candidates = [shown_ids.resolve(tx, token) for token in ids]
        matches = []
        for number in candidates:
            roll = RollService(tx)._get(number) if number else None
            if (not roll or roll.replaced_by or str(roll.channel_id) != str(it.channel_id)
                    or concealed_campaign(tx, roll.id) is not None):
                continue
            result = _action(tx, path, it, roll, caption, lang, languages)
            if result:
                matches.append(result)
        if len(matches) == 1:
            return matches[0]


def continuation(it, roll, lang):
    line = render("restart_roll_action", lang, id=roll.shown)
    channel = getattr(it.message, "channel", None) or getattr(it, "channel", None)
    if (str(roll.user_id) == str(it.user.id) and not replies.on_private_control(it)
            and getattr(channel, "type", None) != discord.ChannelType.private):
        line += " " + render("restart_roll_post", lang)
    return line


def _action(tx, path, it, roll, caption, lang, languages):
    from functools import partial
    from apps.discord_bot.play.combat import combat_luck_views as combat
    from apps.discord_bot.play.combat.fumbles import fumble_cost, offer_fumble
    from apps.discord_bot.play.rolls.roll_actions import remove_spent
    from apps.discord_bot.play.rolls.roll_views import RollActionsView, roll_view
    from cocbot.combat_luck import set_of, special_refusal
    from cocbot.pulp.runs import set_stray
    user = it.user.id
    def matches(code, **params):
        return any(caption == label(code, loc, 80, **params) for loc in languages)

    live = continuation(it, roll, lang)
    if any(matches(key) for key in ("am_btn_psy_fumble", "fx17w_month", "sw_w_btn_fatal", "fx17c2_name_patient")):
        if (history.campaign_post(tx, roll, it.channel_id) and audience.is_gm(tx, roll.campaign_id, user)):
            view = roll_view(path, roll, roll.investigator_name, lang, recovery=True)
            if view:
                return live, view
            return render("action_gone", lang), None
        return
    roller = str(roll.user_id) == str(user)
    if any(caption.startswith(label("cb_btn_damage", loc, 80, weapon="{}").split("{}")[0]) for loc in languages):
        # expired_action already checked channel and concealment. Only a public receipt can cross users.
        if not roller and (roll.private or roll.opposed_of is not None or replies.on_private_control(it)):
            return
        if not may_roll_damage(tx, roll, user):
            return
        from apps.discord_bot.play.combat.damage_views import damage_receipt
        if receipt := damage_receipt(tx, path, roll, lang):
            return receipt, None
        if not roller:
            return
        try:
            damage, _, _ = history.pending_damage(tx, roll, it.channel_id, lang)
        except CharacterError as exc:
            return replies.error_text(exc, lang, path), None
        if damage:
            view = RollActionsView(path, roll, it.user.display_name, lang, luck=False, damage=damage)
            return live, view
        return render("action_gone", lang), None
    if not roller:
        return
    grouped = set_of(tx, roll.id)
    if grouped and set_stray(tx, grouped[0]) == roll.id:
        from apps.discord_bot.play.combat.damage_views import add_stray_button, weapon_label
        if any(caption == label("b16t_btn_stray", loc, 80, weapon=weapon_label(grouped[0].weapon_name, loc)[:60])
               for loc in languages):
            from cocbot.combat import damage_rolled
            if damage_rolled(tx, roll.id):
                return render("action_gone", lang), None
            view = announcer.View()
            add_stray_button(view, path, roll.id, grouped[0].weapon_name, lang)
            return live, view
    if not offer_fumble(tx, roll):
        return
    if grouped or roll.opposed_of or roll.opposed_by:
        args = (grouped[1]["n"], bool(grouped[0].detail.get("auto"))) if grouped else ()
        if not any(caption == combat._fumble_text(roll, loc, *args) for loc in languages):
            return
        if reason := special_refusal(tx, roll):
            return render(reason, lang), None
        if grouped:
            view = combat.recover_set_luck(tx, path, user, it.channel_id, lang, roll.id, it.message, fumble=True)
            if not view:
                return render("action_gone", lang), None
        else:
            view = announcer.View()
            combat.fumble_button(view, path, roll, combat._fumble_text(roll, lang, *args), lang,
                                 partial(remove_spent, view, path, roll.id), source=it.message)
    elif matches("nb_btn_fumble", cost=fumble_cost(roll)):
        view = RollActionsView(path, roll, it.user.display_name, lang, luck=False, fumble=fumble_cost(roll))
        view.recovery = True
    else:
        return
    view.spent_fumble = render("restart_roll_paid", lang, id=roll.shown)
    return live, view
