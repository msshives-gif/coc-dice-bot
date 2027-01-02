"""Receipts for old non-roll questions, after checking their audience."""
from apps.discord_bot.posts.panels import ctx_for
from apps.discord_bot.posts.questions import Receipt
from cocbot.campaigns.service import CampaignService
from engine.discord.campaign_screen import screen, text
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.text.i18n import render


def closed(path, it, q, lang):
    kind = q["kind"]
    if kind not in ("magic", "join.offer", "draft.pick"):
        return None  # let the caller keep its ordinary closed-decision handling
    data = q["snapshot"]["data"]
    if q["status"] != "answered":
        return None, render("action_gone", lang)
    if kind == "magic":
        key = "fx17c3_pay" if q["answer"] == "pay" else "fx17c3_stop"
        choice = render(key, lang, short=data["args"]["short"])
        return None, Receipt(render("magic_chosen", lang, choice=choice))
    with get_conn(path) as tx:
        if kind == "draft.pick":
            # Never reopen a spent roll or write. Only View can be repeated safely.
            if data["command"] == "view":
                from apps.discord_bot.play.draft_pick import restore
                try:
                    view = restore(tx, ctx_for(path, it, lang), data)
                except CharacterError:
                    return None, render("draft_expired", lang)
                return view, view.prompt()
            if data["command"] in ("roll", "check", "against"):
                return None, Receipt(render("roll_pages_expired", lang) + " " + render("nb_used", lang))
            return None, render("nb_used", lang)
        svc = CampaignService(tx)
        cid, iid = data["campaign"], q["investigator_id"]
        camp = svc.campaign(cid)
        member = svc.member(cid, it.user.id)
        if camp and camp.status == "active" and member:
            try:
                inv = svc.investigators.get(it.user.id, iid, include_archived=False)
            except CharacterError:
                return None, render("screen_gone", lang)
            if member.status == "requested" and member.pending_character_id == iid:
                return None, Receipt(render("join_waiting", lang, campaign=screen().display_name(camp.name, markdown=False)))
            if member.status == "active" and (seat := svc.participant(cid, iid)) and seat.status == "active":
                return None, Receipt(text("joined", lang, name=inv.name, campaign=camp.name))
        return None, render("action_gone", lang)
