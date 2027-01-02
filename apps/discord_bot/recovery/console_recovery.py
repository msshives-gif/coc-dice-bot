"""Rebuild pending Keeper Console confirmations and Sanity bouts after a restart."""
from __future__ import annotations

from apps.discord_bot.keeper.keeper_views import AdjustModal, DetailView, ask_confirmation, render_detail
from engine.discord.campaign_requests import restore_request
from apps.discord_bot.keeper.console_panels import panel_text
from cocbot.campaigns.service import CampaignService
from engine.storage.connection import get_conn


async def cancel(it, question, view, lang):
    from apps.discord_bot.posts.panels import ctx_for
    from apps.discord_bot.keeper.keeper_views import show
    ctx = ctx_for(it.client.db_path, it, lang)
    cid, iid = question["campaign_id"], question["investigator_id"]
    data = question["snapshot"]["data"]
    if "deny" in data:
        return await restore_request(ctx, cid, iid, question["question_id"], data)._cancel(it)
    with view.answering(it, "cancel", withdrawn=True):
        pass
    await show(it, ctx, lambda: render_detail(ctx, cid, iid), content=panel_text(ctx, "kp_cancelled"))


def restore_console(conn, ctx, q):
    from apps.discord_bot.recovery.question_recovery import resume
    from apps.discord_bot.play.sanity.bout_gate import TypedLoss, BoutQuestionView
    data = q["snapshot"]["data"]
    cid, iid, db = q["campaign_id"], q["investigator_id"], ctx.db_path
    if "deny" in data:
        denial = restore_request(ctx, cid, iid, q["question_id"], data)
        return resume(db, q, ctx.lang, denial.present)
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
