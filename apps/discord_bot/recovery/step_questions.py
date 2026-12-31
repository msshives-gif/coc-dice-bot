"""Translate an admitted, open creation decision into a fresh copy of it, through the shared pending presenter.

sheet.step rows (each draw of Age, the package, the archetype and Review asked one before update 29) and the
Age and package kinds (sheet.age and sheet.package) reopen the saved step. Review also reopens sheet.finish with step
review. The Bio form uses sheet.undo_age to reopen its confirmation.
The fresh copy answers the original row, once."""

from apps.discord_bot.creation.creation_views import attach, declare, draw_step
from apps.discord_bot.creation import package_decisions
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.posts.questions import restoring_question
from cocbot.characters import age as age_rules
from cocbot.characters.characteristics import parse_int
from cocbot.characters.draft_rules import AGE_MAX, AGE_MIN
from cocbot.db import repo_investigators as repo
from cocbot.occupations.creation_steps import decision_available
from engine.discord import step_layout
from engine.errors import CharacterError
from engine.storage.connection import using_connection
from engine.text.i18n import localize, render

KINDS = ("sheet.step", "sheet.age", "sheet.package")
OWN = ("u1_step_age",)      # the steps whose screens ask only while terms are pending


def _ctx(path, q, data, lang):
    return Ctx(path, int(q["user_id"]), data.get("guild"), lang, int(q["channel_id"]) if q["channel_id"] else None)


def present(conn, path, q, lang, hint):
    snapshot = q["snapshot"]
    data = snapshot["data"]
    iid = q["investigator_id"]
    inv = repo.get(conn, iid)
    step, state = data["step"], data["state"]
    if step == "review":
        state = dict(state, quoted=data.get("digest"))
    if not inv:
        return None, hint
    from cocbot.occupations.creation_steps import switch_notice
    if switch_notice(inv, step):
        with using_connection(path, conn):
            embed, view = draw_step(_ctx(path, q, data, lang), iid, step)
            view.card = embed
            attach(view)
        return view, hint
    if step == "allocation" and (q["kind"] == "sheet.package" or state.get("screen") == "package"):
        return package_decisions.resume(conn, path, q, lang, hint)
    if inv.rev != data["rev"]:
        hint = render("steps_stale" if step == "review" else "screen_picks_expired", lang) + "\n" + hint
        if step != "review":
            return None, hint
    if step in ("age", "archetype", "characteristics", "review"):
        title = "u1_step_" + step
    else:
        return None, hint

    ctx = _ctx(path, q, data, lang)
    # Keep the split, rejected entries, names and other terms verbatim. Review always quotes current totals.
    with using_connection(path, conn):
        token = restoring_question.set(q)
        try:
            embed, view = draw_step(ctx, iid, step, **state)
            if view.drawn[0] != step:
                return None, hint
            if title in OWN and (view.asks is None or view.asks.declared[1] != q["kind"]):
                # Age no longer asks on every draw (or asks under its own kind): the fresh screen still answers this row.
                view.waiting = view
                declare(view, iid, step, state, q["kind"])
            view.card = embed
            view.question_kind = q["kind"]
            waiting = view.asks is not None and decision_available(conn, inv, step)
            attach(view)
        finally:
            restoring_question.reset(token)
    if step == "review" and view.overflow:
        return step_layout.pending(view, render(title, lang), lang, prompt=render("finish_show_again", lang), hint=hint)
    terms = "" if step != "review" or waiting or view.lead else view.current_totals()
    if not waiting:
        # The current card explains why the original choice is no longer offered.
        return view, "\n".join(filter(None, (render("action_gone", lang), hint, terms)))
    if step in ("archetype", "characteristics"):  # Roll already carries the pending decision on the card.
        return view, hint
    return step_layout.pending(view, render(title, lang), lang, prompt=snapshot.get("prompt"), hint=hint, terms=terms)


def age_change(conn, path, q, lang, hint):
    """The Bio form's question before an age change undoes the applied band: the same confirmation, under the
    same row. Keep returns to the editor."""
    from apps.discord_bot.creation.age_views import AgeChangeView
    from apps.discord_bot.sheet import editor
    data = q["snapshot"]["data"]
    iid = q["investigator_id"]
    inv = repo.get(conn, iid)
    if not inv or inv.rev != data["rev"]:
        return None, hint
    try:
        ask = age_rules.change_question(inv, parse_int(data["bio"].get("age"), "Age", AGE_MIN, AGE_MAX))
    except CharacterError:
        ask = None
    if ask is None:
        return None, render("action_gone", lang) + "\n" + hint
    ctx = _ctx(path, q, data, lang)
    token = restoring_question.set(q)
    try:
        view = AgeChangeView(ctx, iid, inv.rev, data["bio"], lambda: editor.render_panel(ctx, iid)).attach()
    finally:
        restoring_question.reset(token)
    view.question_kind = q["kind"]
    return step_layout.pending(view, render("u1_step_age", lang), lang, prompt=localize(ask, lang), hint=hint)
