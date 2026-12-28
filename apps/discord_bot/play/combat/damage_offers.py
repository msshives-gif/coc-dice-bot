"""The two Keeper offers on a damage result, including earlier posts and private copies."""
import re

import discord

from apps.discord_bot.posts.questions import old_key, owns_decision
from apps.discord_bot.play.combat.damage_text import damage_text
from cocbot import damage_offers as rules
from cocbot.campaigns import questions
from cocbot.db import question_records
from engine.discord import sheet_receipts, controls, decisions, decision_types, replies
from engine.errors import CharacterError, InvalidState
from engine.storage.connection import get_conn
from engine.table import audience
from engine.text import limits
from engine.text.i18n import Msg, label, render


def _draw(ask, viewer, lang):
    if ask.kind == "damage.post":
        return decision_types.Drawn("", (
            decision_types.Choice("armour", label("cb_btn_armour", lang, limits.BUTTON_LABEL), emoji="🛡️"),
            decision_types.Choice("apply", label("cb_btn_apply", lang, limits.BUTTON_LABEL), "danger", "🩸",
                             settled_label=label("damage_applied", lang, limits.BUTTON_LABEL)),
        ))
    current = ask.snapshot["data"]["armour"]
    field = decision_types.Field("points", label("cb_armour_field", lang, limits.FORM_LABEL), required=False,
                            max_length=2, default="" if current is None else str(current),
                            placeholder=label("cb_armour_ph", lang, limits.FORM_HINT),
                            description=label("hint_damage_armour", lang, limits.FORM_HINT))
    missing = render("b16b_dead_form", lang) + "\n" + render("wl_dead", lang).replace("\n", " / ")
    form = decision_types.Form(label("cb_armour_title", lang, limits.FORM_TITLE), (field,), timeout=None, missing=missing)
    return decision_types.Drawn("", (decision_types.Choice("armour", render("con1c_form", lang), form=form),))


def bind(tx, campaign, channel):
    try:
        sheet_receipts.guard_link(tx, channel, campaign=campaign, require_link=True)
    except sheet_receipts.DestinationChanged:
        raise InvalidState(Msg("channel_not_linked")) from None


def check(path, campaign, channel):
    with get_conn(path) as tx:
        sheet_receipts.guard_link(tx, channel, campaign=campaign, require_link=True)


def _validate(tx, ask, channel):
    bind(tx, ask.campaign, channel)
    rules.active(tx, ask.key)


def _still(tx, ask, actor):
    if ask.kind == "damage.armour":
        rules.check_armour(tx, questions.get(tx, ask.key))


def _answer(call):
    ask, tx = call.ask, call.tx
    if ask.kind == "damage.armour":
        n = rules.save_armour(tx, ask.subject, call.typed["points"], call.presser)
        return decision_types.Outcome(_saved(n, call.lang), stored=str(n))
    q = questions.get(tx, ask.key)
    if not rules.available(tx, q):
        return decision_types.Outcome("", pending=True)
    if call.choice == "armour":
        key = rules.open_armour(tx, q)
        result = decision_types.read_in(tx, key)
    else:
        result = rules.targets(tx, ask.subject, call.presser)
    return decision_types.Outcome("", result=result, pending=True)


def _saved(n, lang):
    return render("cb_armour_set", lang, armour="—" if n is None or n == "None" else n)


async def _receipt(it, path, ask, host):
    lang = replies.language(path, it)
    if ask.kind == "damage.armour":
        text = _saved(ask.answer, lang)
    else:
        with get_conn(path) as tx:
            d = rules.subject(tx, questions.get(tx, ask.key))
        text = damage_text(d, lang, luck=False, db_path=path)
    return await replies.private(it, text, allowed_mentions=discord.AllowedMentions.none())


def _revisited(tx, ask):
    try:
        return rules.available(tx, questions.get(tx, ask.key))
    except CharacterError:
        return False


def _parent(tx, path, ask, lang):
    from apps.discord_bot.play.combat.combat_views import DamageView, damage_message_id
    parent = DamageView(path, ask.subject, lang, keeper=False)
    parent.original_id = damage_message_id(tx, ask.subject, ask.channel)
    return parent


async def _complete(it, path, ask, lang, done, host):
    from apps.discord_bot.play.combat.apply_views import ApplyPickView
    from apps.discord_bot.play.combat.combat_views import DamageView
    with get_conn(path) as tx:
        parent = host if isinstance(host, DamageView) else _parent(tx, path, ask, lang)
    if ask.kind == "damage.armour":
        async def show():
            await replies.private(it, done.lines)
            await parent.refresh_distribution(it)
        return await replies.committed(it, show(), number=ask.test, path=path, stage="update")
    if done.result is None:
        return await _receipt(it, path, ask, host)
    if isinstance(done.result, decision_types.Ask):
        return await it.response.send_modal(decisions.form(path, done.result, "armour", lang, parent))
    return await replies.private(it, render("cb_apply_pick", lang), ApplyPickView(parent, done.result, lang))


def recovered(tx, path, q, lang):
    """Private offer list on /rolls. Button presses themselves never use rebuild."""
    if not rules.available(tx, q):
        return None
    ask = decision_types.read_in(tx, q["question_id"])
    if ask.kind == "damage.armour":
        return decisions.View(path, [ask], lang, timeout=900)
    parent = _parent(tx, path, ask, lang)
    return decisions.attach(parent, path, ask, lang, row=0)


def _old_choice(custom, message, ask, *, redraw=False):
    if not re.fullmatch(r"question:[1-9]\d*:[0-9a-f]{32}", custom):
        return None
    matches = [item for row in getattr(message, "components", ()) for item in row.children
               if controls.bare(getattr(item, "custom_id", "") or "") == custom]
    if len(matches) != 1 or not isinstance(matches[0], discord.Button) or (matches[0].disabled and not redraw):
        return None
    button = matches[0]
    for lang in ("en", "zh", "both"):
        for choice in _draw(ask, None, lang).choices:
            if ((button.label == choice.label or redraw and choice.settled_label == button.label)
                    and button.style.name == choice.style
                    and str(button.emoji or "") == (choice.emoji or "")):
                return choice.key


async def old_form(it, path, custom, q):
    """The old form had one randomly named input. A missing input is not a blank."""
    typed = decisions.form_values(it.data)
    if (not re.fullmatch(r"question:[1-9]\d*:[0-9a-f]{32}", custom) or len(typed) > 1
            or any(not re.fullmatch("[0-9a-f]{32}", key) for key in typed)):
        return await replies.refuse(it, "gone", path)
    fields = {"points": next(iter(typed.values()))} if typed else {}
    return await decisions.press(it, path, q["question_id"], "armour", typed=fields, legacy_id=custom)


def decision_kinds():
    old = decision_types.Legacy("question:", owns_decision, old_key, _old_choice,
                           identify=lambda *args: _old_choice(*args, redraw=True))
    return tuple(decision_types.Kind(name, audience.GM, _draw, _still, _answer,
                                lambda ask, viewer, lang: render("wl_damage_post", lang),
                                accepts=lambda ask: bool(ask.subject and ask.campaign and ask.audience == "keeper"
                                                         and ask.snapshot),
                                ended=lambda ask, lang: render("fxcc_ended", lang) if ask.answer == "campaign.end" else None,
                                old=old, complete=_complete, validate=_validate, replay=_receipt,
                                expired=lambda tx, ask: question_records.expired(tx, ask.key),
                                revisited=_revisited if name == "damage.post" else None,
                                action=(lambda ask: {}) if name == "damage.armour" else None)
                 for name in ("damage.post", "damage.armour"))
