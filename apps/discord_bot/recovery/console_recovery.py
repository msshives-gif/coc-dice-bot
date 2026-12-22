"""Rebuild pending Keeper Console confirmations and Sanity bouts after a restart."""
from __future__ import annotations

import re

from apps.discord_bot.keeper.console_history import HistoryView
from apps.discord_bot.keeper.keeper_views import AdjustModal, DetailView, ask_confirmation, render_detail
from apps.discord_bot.keeper.roster_views import RequestView
from apps.discord_bot.keeper.console_panels import panel_text
from cocbot.campaigns.service import CampaignService
from engine.storage.connection import get_conn
from engine.text.i18n import timestamp


def restore_console(conn, ctx, q):
    from apps.discord_bot.recovery.question_recovery import resume
    from apps.discord_bot.play.sanity.bout_gate import TypedLoss, BoutQuestionView
    data = q["snapshot"]["data"]
    cid, iid, db = q["campaign_id"], q["investigator_id"], ctx.db_path
    if "event" in data:
        # Old confirmations saved a UTC minute in the prompt. Update only the displayed
        # event stamp in the loaded copy, leaving the reason and the stored question alone.
        prompt = q["snapshot"]["prompt"]
        if prompt:
            prefix = f"#{data['event']} · "
            q["snapshot"]["prompt"] = re.sub(
                r"(?m)^([^#\n]*" + re.escape(prefix) + r")(\d{4}-\d\d-\d\d \d\d:\d\d)(?= · <@)",
                lambda match: match[1] + timestamp(match[2]), prompt)
        names = {int(k): v for k, v in data["names"].items()}
        history = HistoryView(ctx, cid, iid, [], names, start=data["start"], prev=data["prev"])
        return resume(db, q, ctx.lang, lambda it: history._confirm_revert(it, data["event"],
                                                                          prompt=q["snapshot"]["prompt"]))
    if "deny" in data:
        request = RequestView(ctx, cid, data["deny"], iid)
        return resume(db, q, ctx.lang, request._deny)
    entry = CampaignService(conn).entry(ctx.owner_id, cid, iid)
    if "condition" in data:
        detail = DetailView(ctx, cid, entry)
        return resume(db, q, ctx.lang, lambda it: detail._confirm_remove(it, data["condition"]))
    modal = AdjustModal(ctx, cid, entry)
    expected = data.get("seen") or {**q["snapshot"]["amounts"], **q["snapshot"]["sets"]}
    def write(tx, over=True):
        fields = {f: v for f, v in expected.items() if over or f != "san"}
        if fields:
            return modal._write(tx, {f: data["raw"][f] for f in fields}, data["reason"], fields)
    if q["kind"] == "bout":
        async def announce_loss(it, out, said):
            await modal.post_bout(it, out, said, data["request"])
        typed = TypedLoss(db, ctx.lang, data["name"], write, announce_loss, campaign_id=cid, investigator_id=iid,
                          player_id=data["player"], san=data["san"], expected_bout=q["bout_id"],
                          details=data)
        return BoutQuestionView(typed, cid, q["bout_id"], data["name"])

    async def ask(it):
        def action():
            with get_conn(db) as tx:
                return panel_text(ctx, "kp_applied"), write(tx)
        await ask_confirmation(it, ctx, q["snapshot"]["prompt"], action, lambda: render_detail(ctx, cid, iid),
                               campaign=cid, investigator=iid, resources=expected, data=data)
    return resume(db, q, ctx.lang, ask)
