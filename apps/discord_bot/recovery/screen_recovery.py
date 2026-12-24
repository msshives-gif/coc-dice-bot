"""Navigation after a restart. A screen id is a hint, never a saved answer."""
from __future__ import annotations

from apps.discord_bot.keeper.history_posts import render_history
from apps.discord_bot.keeper.roster_views import console
from apps.discord_bot.posts.panels import Ctx, service
from apps.discord_bot.sheet import editor
from engine.errors import CharacterError
from engine.table import audience
from engine.text import refusals
from engine.text.i18n import render
from cocbot.mechanics.derived import CHARACTERISTICS


STEPS = ("age", "occupation", "choices", "allocation", "review", "archetype", "talents")


def _sheet(ctx, screen, iid, detail):
    with service(ctx) as svc:
        inv = svc.get(ctx.owner_id, iid)
    if inv.is_archived:
        return None, None
    if screen == "options":
        from apps.discord_bot.creation.pulp_options import render_options
        return render_options(ctx, iid)
    if inv.status == "draft":
        if screen == "campaign":
            from apps.discord_bot.creation.campaign_choice_views import render_campaign_choice
            return render_campaign_choice(ctx, iid)
        if screen == "arrange" and detail not in ("leave", "undo"):
            from apps.discord_bot.creation.arrange_views import render_arrange
            rev, _, values = detail.partition(".")
            if rev == str(inv.rev) and len(values) == 2 * len(CHARACTERISTICS) and values.isdecimal():
                pending = {key: int(values[i:i+2]) for i, key in zip(range(0, len(values), 2), CHARACTERISTICS)}
                return render_arrange(ctx, iid, pending, inv.rev)
            return render_arrange(ctx, iid)
        if screen in STEPS:
            from apps.discord_bot.creation.creation_views import render_step
            state = {}
            if screen == "choices" and detail:
                group, _, category = detail.partition(".")
                if group.isdecimal():
                    state.update(group=int(group), category=category or None)
            elif screen == "occupation" and detail.isdecimal():
                state["card"] = int(detail)
            elif screen == "archetype" and detail:
                state["preview"] = detail
            elif screen == "allocation" and detail in ("interest", "archetype", "package"):
                state["screen"] = detail
            return render_step(ctx, iid, screen, **state)
    return editor.render_panel(ctx, iid)


def recover(db, interaction, parts, lang):
    user = interaction.user.id
    channel = getattr(interaction, "channel_id", None)
    ctx = Ctx(db, user, getattr(interaction, "guild_id", None), lang, channel)
    if len(parts) != 6 or not parts[3].isdecimal() or len(parts[3]) > (19 if parts[1] in ("console", "history") else 18):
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
    if screen in ("create", "party", "prompt"):
        return render("screen_" + screen, lang), {}
    try:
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
                from engine.discord import sheets
                if detail and (not detail.isdecimal() or len(detail) > 19 or int(detail) >= 2**63):
                    return render("screen_gone", lang), {}
                place = sheets.Place("story", "weapons", row=int(detail or 0))
                text, view = sheets._draw(interaction, iid, "rows", place=place)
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
            if screen in STEPS and getattr(view, "drawn", None):
                code = "screen_edit" if view.resume_in_editor else "screen_creation"
            if screen == "arrange":
                restored = detail and detail == getattr(view, "detail", None)
                code = "screen_arrange" if restored else "screen_picks_expired"
        line = render(code, lang, id=iid)
        if screen == "archetype":
            line = render("screen_picks_expired", lang) + "\n" + line
        return line, {"view": view, "embed": embed}
    except (CharacterError, KeyError, ValueError, OverflowError):
        # A stale step can be gone even while the sheet still exists.
        if screen in STEPS or screen in ("arrange", "campaign", "options"):
            try:
                embed, view = editor.render_panel(ctx, iid)
                code = "screen_picks_expired" if screen == "arrange" else "screen_edit"
                return render(code, lang, id=iid), {"view": view, "embed": embed}
            except CharacterError:
                pass
        return render("screen_gone", lang), {}
