"""One-press answers on private cards, after recovery has admitted the stored question."""
from engine.discord import replies
from engine.discord.controls import bare
from engine.text.i18n import label, render
from apps.discord_bot.campaigns.join_views import JoinOfferView
from apps.discord_bot.posts.panels import Ctx
from apps.discord_bot.recovery.question_recovery import recover


def cancelling(item):
    return getattr(item, "label", None) in {label(key, lang, 80) for lang in ("en", "zh", "both")
                                           for key in ("kp_btn_cancel", "action_cancel")}


async def resume(it, question, view, line, items, pressed, lang):
    kind = question["kind"]
    if kind == "join.offer":
        if isinstance(view, JoinOfferView):
            await view.join_button.callback(it)
            return True
        if line != render("fxcc_ended", lang):
            return False
        # Only the ended destination goes away. Keep other offers for this same investigator.
        path = it.client.db_path
        iid = question["investigator_id"]
        ctx = Ctx(path, it.user.id, it.guild_id, lang, it.channel_id)
        offers = []
        for item in items:
            other = bare(getattr(item, "custom_id", None) or "")
            if item is not pressed and other.startswith("question:"):
                sibling, _ = recover(path, it.user.id, it.channel_id, lang, custom=other)
                if isinstance(sibling, JoinOfferView) and sibling.investigator_id == iid:
                    offers.append(sibling)
        await JoinOfferView(ctx, iid, []).reopen(it, offers, notice="")
        await replies.private(it, line)
        return True

    # A posted caption may only identify an exit. Never authorize Confirm or an edit by caption.
    if not view or not cancelling(pressed) or question["status"] != "open":
        return False
    if kind in ("sheet.age", "sheet.step", "sheet.finish", "sheet.ruleset", "heal.again", "therapy.month"):
        for item in view.children:
            if cancelling(item) and not item.disabled:
                await item.callback(it)
                return True
    if kind == "console":
        from apps.discord_bot.recovery.console_recovery import cancel
        await cancel(it, question, view, lang)
        return True
    if kind in ("personal.luck", "campaign.luck", "spend", "reduce"):
        with view.answering(it, "cancel", withdrawn=True):
            pass
        await it.response.edit_message(content=render("kp_cancelled", lang), embed=None, view=None)
        return True
    return False
