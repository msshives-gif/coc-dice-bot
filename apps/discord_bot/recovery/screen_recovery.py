"""Navigation after a restart. A screen id is a hint, never a saved answer."""
from __future__ import annotations

import re

from apps.discord_bot.creation import places
from apps.discord_bot.creation.places import STEPS
from apps.discord_bot.keeper.history_posts import render_history
from apps.discord_bot.keeper.roster_views import console
from apps.discord_bot.posts.panels import Ctx, service
from apps.discord_bot.sheet import editor
from engine.discord import form_drafts, replies, screen_tags
from cocbot.characters.models import STATUS_DRAFT
from engine.errors import CharacterError
from engine.table import audience
from engine.text import refusals
from engine.text.i18n import label, localize, render
from cocbot.mechanics.derived import CHARACTERISTICS


def _step(ctx, iid, at, screen, detail, form, *, preview=False, retry="", post=None, captions=()):
    """Old hints and shared places use one current draw. Never replay a choice or a form."""
    from apps.discord_bot.creation.creation_views import attach, draw_step
    from cocbot.occupations.creation_steps import draft_direction, recoverable

    lang = ctx.lang
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, iid)
        direction = draft_direction(svc.conn, inv)
        if not at and screen == "occupation" and detail and not detail.isdecimal() and not inv.is_archived:
            # Older command cards carried the typed reference. An ambiguous or retired name returns to browse.
            from cocbot.occupations import catalogue
            try:
                card = catalogue.for_investigator(svc.conn, inv, ctx.channel_id, detail)
            except (CharacterError, ValueError, OverflowError):
                card = None
            detail = str(card.id) if card else ""
    if inv.is_archived:
        return render("screen_restore", lang, id=iid), {}
    hint = "screen_resume_creation" if inv.status == STATUS_DRAFT else "screen_resume_edit"
    notices = [] if form else [render("screen_picks_expired", lang)]
    try:
        at = at or places.legacy(iid, screen, detail)
        step, state = places.destination(at)
        if step == "archetype" and not state.get("preview"):
            old = state.pop("previous_core", None)
            state.pop("reroll", None)
            core = inv.core_characteristic
            if at.revision == inv.rev and inv.core_pending and core:
                # Older addresses omitted this detail. Only a matching button on the
                # original edition can describe its offer. Never execute it here.
                if not old and captions:
                    old = next((k for k in CHARACTERISTICS for loc in ("en", "zh", "both")
                                if label("pc_btn_reroll_core_old", loc, 80, core=core, old=k) in captions), None)
                if old and old != core and inv.characteristics.get(old) is not None:
                    state.update(previous_core=old, reroll=(core, old))
        # A preview opened from a Review Fix is still a preview: only its way back (fix) is set; it stays for the draw.
        if preview and step == "talents":
            notices = [render("old_screen", lang), render("pc_tal_expired", lang)]
        if preview and step == "allocation" and not {k: v for k, v in state.items() if k != "fix"}:
            notices = [render("preview_lost", lang)]
        if not recoverable(inv, step, state):
            raise ValueError("Step unavailable")
        if post and state.get("screen") == "package":
            # Direct Mythos opened a form without replacing the issuing menu's plain step address.
            from apps.discord_bot.creation import package_decisions
            from cocbot.campaigns import questions
            with service(ctx) as svc:
                row = svc.conn.execute(
                    "SELECT question_id FROM questions WHERE kind='sheet.package' AND status='open' "
                    "AND investigator_id=? AND message_id=? AND channel_id=? AND user_id=? "
                    "AND json_extract(snapshot,'$.data.rev')=? AND json_extract(snapshot,'$.data.state.target')='mythos'",
                    (iid, post, ctx.channel_id, ctx.owner_id, at.revision)).fetchone()
                if row and questions.allowed(svc.conn, q := questions.get(svc.conn, row[0]), ctx.owner_id, ctx.channel_id):
                    view, text = package_decisions.resume(svc.conn, ctx.db_path, q, lang, "")
                    return notices[0] + "\n" + text, {"view": view, "embed": view.card} if view else {}
        if form and at.revision == inv.rev:
            kind, _, choice = retry.partition(":")
            page = choice.partition(":")[0]
            if kind == "one" and step == "allocation" and page.isdecimal() and len(page) <= 4:
                state["page"] = int(page)
            if kind == "name" and choice and (step == "choices" and "group" in state or
                                               step == "allocation" and "screen" in state):
                from cocbot import specializations
                if specializations.is_family(choice):
                    state["naming"] = choice
        group_form = form and "group" in state
        if group_form:
            # Older unmarked forms could be either Search or a name. Give only the shared advice.
            suffix = " · " + render("spec_modal_label", lang) if retry.startswith("name:") else ""
            notices.append("☑️ " + render("u1_step_choices", lang) + suffix)
        if "group" in state and at.revision not in (-1, inv.rev):
            notices.append(render("steps_stale", lang))
            state = {k: v for k, v in state.items() if k == "fix"}  # An old group position can now mean another choice.
        embed, view = draw_step(ctx, iid, step, **state)
        if (view.drawn[0] != step or "group" in state and getattr(view, "group", None) != state["group"]
                or state.get("category") and getattr(getattr(view, "picker", None), "category", None) != state["category"]):
            notices.append(render("action_gone", lang))
        if group_form:
            hint = "screen_creation"
    except (CharacterError, KeyError, ValueError, IndexError, OverflowError):
        notices.append(render("action_gone", lang))
        embed, view = editor.render_panel(ctx, iid)
    else:
        attach(view)
    notices.append(render(hint, lang, id=iid, control=direction))
    return "\n".join(notices), {"view": view, "embed": embed}


def _sheet(ctx, screen, iid, detail):
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, iid)
    if inv.is_archived:
        return None, None
    if screen == "options":
        from apps.discord_bot.creation.pulp_options import render_options
        return render_options(ctx, iid)
    if inv.status == STATUS_DRAFT:
        if screen == "campaign":
            from apps.discord_bot.creation.campaign_choice_views import render_campaign_choice
            return render_campaign_choice(ctx, iid)
        if screen == "arrange" and detail != "leave":
            from apps.discord_bot.creation.arrange_views import render_arrange
            rev, _, values = detail.partition(".")
            if rev == str(inv.rev) and len(values) == 2 * len(CHARACTERISTICS) and values.isdecimal():
                pending = {key: int(values[i:i+2]) for i, key in zip(range(0, len(values), 2), CHARACTERISTICS)}
                return render_arrange(ctx, iid, pending, inv.rev)
            return render_arrange(ctx, iid)
    return editor.render_panel(ctx, iid)


def recover(db, interaction, parts, lang, *, at=None, form=False):
    user = interaction.user.id
    channel = getattr(interaction, "channel_id", None)
    ctx = Ctx(db, user, getattr(interaction, "guild_id", None), lang, channel)
    if len(parts) != 6 or not parts[3].isdecimal() or len(parts[3]) > (19 if at or parts[1] in ("console", "history") else 18):
        return render("screen_gone", lang), {}
    _, screen, here, number, detail, _ = parts
    iid = int(number)
    if screen in ("console", "history"):
        if not detail.isdecimal() or not 0 < int(detail) < 2**63 or iid >= 2**63:
            return refusals.text("gone", lang), {}
        about = audience.About(channel=here, campaign=int(detail), private=True)
        why = audience.refusal(db, audience.GM, about, user, channel=channel if here != "0" else audience.ANYWHERE)
        if why:
            return refusals.text(why, lang, audience.GM, private=True), {}
    elif here != "0" and here != str(channel):
        return render("screen_channel", lang), {}
    if screen == "party" and re.fullmatch(r"(picked|all|group)\.[0-9]{1,20}", detail):
        from apps.discord_bot.keeper import party_repeat
        control, prompt = detail.split(".")
        try:
            if prior := party_repeat.previous(ctx, prompt, control):
                return party_repeat.describe_sent(ctx, prior) + "\n" + render("screen_party", lang), {}
        except CharacterError:
            return render("screen_party", lang), {}
    if screen == "party" and re.fullmatch(r"hidden\.[0-9]{1,20}", detail):
        from cocbot.campaigns.concealed import hidden_results
        # The readout can have several results. The last selection was local.
        with service(ctx) as svc:
            try:
                rolls = hidden_results(svc.conn, detail[7:], user, channel)
            except CharacterError as exc:
                if exc.args and getattr(exc.args[0], "code", None) == "party_seat_changed":
                    return render("party_seat_changed", lang), {}
                rolls = None
        if rolls:
            return "⚠️ " + localize(rolls, lang), {}
    if screen in ("create", "party", "prompt"):
        return render("screen_" + screen, lang), {}
    try:
        if screen == "jstep" and not at:
            return render("screen_gone", lang), {}
        if at or screen in STEPS:
            if not at and not re.fullmatch(r"[a-f0-9]+", parts[5]):
                return render("screen_gone", lang), {}
            retry = form_drafts.retry_key(interaction) if form else ""
            if form and not retry and screen == "jstep" and screen_tags.marked(":".join(parts), "f"):
                # Older group forms identify a name entry but do not carry the family.
                retry = "name:"
            captions = ()
            if at and at.code == STEPS.index("archetype") and not at.window and not form:
                from engine.discord.controls import on_message
                if on_message(interaction):
                    captions = [getattr(item, "label", None) for row in interaction.message.components
                                for item in row.children]
            return _step(ctx, iid, at, screen, detail, form, retry=retry, captions=captions,
                         post=getattr(getattr(interaction, "message", None), "id", None) if not form and at else None,
                         preview=bool(at and (not form or screen == "jstep" and at.code == places.STEPS.index("talents"))
                                      and places.lost_preview(":".join(parts))))
        if screen == "award":
            from apps.discord_bot.creation.pulp_talent_choice import restore_award
            return restore_award(ctx, iid, detail, interaction if form else None)
        if screen in ("console", "history"):
            cid = int(detail)
            if screen == "history":
                embed, view = render_history(ctx, cid, iid or None)
            else:
                # Older range buttons have the host's random suffix, with no range. Reopen its first page.
                embed, view = console(ctx, cid, iid)
            code = "screen_console"
        elif screen in ("catalogue", "weapons"):
            # The weapons list drawn before the shared picker (plan 2.2, exception 1): the picker at its start.
            from apps.discord_bot.sheet.weapon_list_views import legacy
            with service(ctx) as svc:
                if svc.get(ctx.owner_id, iid).is_archived:
                    return render("screen_restore", lang, id=iid), {}
            if screen == "weapons":
                # Old buttons, menu and forms reopen the saved selection. Never repeat a write.
                from engine.discord import sheets, sheet_viewer
                if detail and (not detail.isdecimal() or len(detail) > 19 or int(detail) >= 2**63):
                    return render("screen_gone", lang), {}
                place = sheet_viewer.Place("story", "weapons", row=int(detail or 0))
                text, view = sheets.draw(interaction, iid, "rows", place=place)
                if not view:
                    return text, {}
                return render("screen_edit", lang, id=iid), {"view": view, "embed": view.card}
            text, view = legacy(interaction, iid)
            return (render("screen_edit", lang, id=iid) + "\n" + text, {"view": view}) if view else (text, {})
        else:
            embed, view = _sheet(ctx, screen, iid, detail)
            if view is None:
                return render("screen_restore", lang, id=iid), {}
            code = "screen_edit"
            if screen == "arrange":
                restored = detail and detail == getattr(view, "detail", None)
                code = "screen_arrange" if restored else "screen_picks_expired"
        line = render(code, lang, id=iid)
        return line, {"view": view, "embed": embed}
    except (CharacterError, KeyError, ValueError, OverflowError):
        # A stale step can be gone even while the sheet still exists.
        if screen in ("arrange", "campaign", "options"):
            try:
                embed, view = editor.render_panel(ctx, iid)
                code = "screen_picks_expired" if screen == "arrange" else "screen_edit"
                return render(code, lang, id=iid), {"view": view, "embed": embed}
            except CharacterError:
                pass
        return render("screen_gone", lang), {}


async def return_entries(it, line, controls, *, caption=""):
    """Return only the submitter's own text and still offered choices. Never apply it."""
    view = controls.get("view")
    offered = {value: name for part in getattr(view, "texts", {}).values()
               for name, value in part.get("options", ())}
    values, labels = [], []
    for item in form_drafts.components(it):
        if item.get("type") == 4 and isinstance(item.get("value"), str):
            values.append(item["value"])
            labels.append(form_drafts.field_label(item))
        else:
            selected = item.get("values") or (item.get("value"),)
            if isinstance(selected, str):
                selected = (selected,)
            for key in selected:
                if key in offered:
                    values.append(offered[key])
                    labels.append(form_drafts.field_label(item))
    lang = replies.presser_language(None, it)
    key = form_drafts.retry_key(it)
    if labels == [""] and caption:
        labels = [caption]
    route = _opener(view, key, lang)
    if route and not getattr(view, "question_kind", None) and not hasattr(view, "expect_note"):
        # The player is already here. Don't send them to a different step via a slash command.
        line = render("pc_tal_expired", lang) if key.startswith("talent:") and hasattr(view, "take_button") else ""
    line = (line or "").removeprefix(render("old_screen", lang)).lstrip()
    return await form_drafts.give_back(it, values, header=route, screen=line or "", reopen=False,
                                       recovery=True, lang=lang, labels=labels, **controls)


def _opener(view, key, lang):
    """Use the current, localized label. A field hint cannot name a control that's no longer here."""
    if not view:
        return ""
    kind, _, detail = key.partition(":")
    def button(code):
        return next((b for b in view.children if getattr(b, "label", None) == label(code, lang, 80)), None)

    item = None
    if kind in ("age", "split"):
        buttons = getattr(view, "age_buttons", {})
        item = buttons.get("ag_btn_" + kind) or buttons.get("ag_btn_resplit")
    elif kind == "choices":
        buttons = getattr(view, "form_buttons", ())
        if detail.isdecimal() and len(detail) == 1 and int(detail) < len(buttons):
            item = buttons[int(detail)]
    elif kind == "one":
        item = getattr(view, "edit_select", None)
        skill = detail.partition(":")[2]
        if choice := next((o for o in getattr(item, "options", ()) if o.value == skill), None):
            return form_drafts.direction(lang, item, choice.label)
    elif kind == "pool":
        item = getattr(view, "box_buttons", {}).get(detail) or getattr(view, "box_button", None)
    elif kind == "mythos":
        item = button("xp_edit_mythos") or getattr(view, "pick", None)
        if choice := next((o for o in getattr(item, "options", ()) if o.value == "mythos"), None):
            return form_drafts.direction(lang, item, choice.label)
    elif kind == "search":
        item = getattr(view, "search_button", None) or button("btn_search")
    elif kind == "custom":
        item = getattr(view, "custom_button", None)
    elif kind == "name":
        item = getattr(view, "type_button", None) or getattr(view, "skill_select", None)
        if not item and (buttons := getattr(view, "add_buttons", ())):
            item = buttons[0] if len(buttons) == 1 else None
    elif kind == "talent":
        item = button("hc_btn_type") or getattr(view, "choices_button", None)
        for menu in getattr(view, "table_selects", {}).values():
            if choice := next((o for o in menu.options if o.value.removeprefix("e:") == detail), None):
                return form_drafts.direction(lang, menu, choice.label + " → " + view.take_button.label)
    elif kind == "create":
        item = view.children[0]
    return form_drafts.direction(lang, item)
