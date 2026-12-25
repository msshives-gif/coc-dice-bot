"""Translate an admitted, open sheet.step question into a fresh copy of its original decision."""

from apps.discord_bot.creation.creation_views import attach, draw_step
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.posts.questions import restoring_question
from cocbot.db import repo_investigators as repo
from cocbot.occupations.creation_steps import decision_available
from engine.discord import step_layout
from engine.storage.connection import using_connection
from engine.text.i18n import render


def present(conn, path, q, lang, hint):
    snapshot = q["snapshot"]
    data = snapshot["data"]
    iid = q["investigator_id"]
    inv = repo.get(conn, iid)
    step, state = data["step"], data["state"]
    if not inv:
        return None, hint
    if inv.rev != data["rev"]:
        hint = render("steps_stale" if step == "review" else "screen_picks_expired", lang) + "\n" + hint
        if step != "review":
            return None, hint
    if step == "allocation" and state.get("screen") == "package":
        title = "xp_btn"
    elif step in ("age", "archetype", "review"):
        title = "u1_step_" + step
    else:
        return None, hint

    ctx = Ctx(path, int(q["user_id"]), data.get("guild"), lang, int(q["channel_id"]) if q["channel_id"] else None)
    # Keep the split, rejected entries, names and other terms verbatim. Review always quotes current totals.
    with using_connection(path, conn):
        embed, view = draw_step(ctx, iid, step, **state)
        if view.drawn[0] != step:
            return None, hint
        view.card = embed
        view.question_kind = q["kind"]
        waiting = view.asks is not None and decision_available(conn, inv, step)
        token = restoring_question.set(q)
        try:
            attach(view)
        finally:
            restoring_question.reset(token)
    terms = view.current_totals() if step == "review" else ""
    if not waiting:
        # The current card explains why the original choice is no longer offered.
        return view, "\n".join(filter(None, (render("action_gone", lang), hint, terms)))
    if step == "archetype":  # Roll already carries the pending decision on the card.
        return view, hint
    return step_layout.pending(view, render(title, lang), lang, prompt=snapshot.get("prompt"), hint=hint, terms=terms)
