"""Private History reminders read answers and current questions without drawing their controls."""
from __future__ import annotations

from apps.discord_bot.play.sanity.insane_talent_draw import current_insanity
from apps.discord_bot.play.sanity.table_targets import Target
from cocbot.campaigns import questions, sanity_day, waiting
from cocbot.campaigns.insanity_offers import draw_open
from cocbot.campaigns.service import CampaignService
from cocbot.db import question_records, repo_investigators
from cocbot.pulp.states import avoid_offered
from cocbot.pulp.states_std import major_con_owed
from cocbot.ui import sheet_changes
from engine.discord import decisions
from engine.errors import CharacterError
from engine.storage.connection import get_conn
from engine.table import audience
from engine.text.i18n import render


def signed(ask, lang):
    line = render("con1d_revert", lang, event=ask.event)
    if lang == "both":
        return f"{line} · <@{ask.user}>"
    return render("history_signed", lang, line=line, actor=ask.user)


def _line(tx, ask, lang):
    """The same sheet line when still retained. A reversal outlives its sheet outbox rows."""
    rows = tx.execute(
        "SELECT s.* FROM sheet_outbox s JOIN receipts r ON r.request=s.interaction_id "
        "WHERE s.actor_id=? AND json_extract(r.outcome,'$.campaign')=? "
        "AND json_extract(r.outcome,'$.question')=? ORDER BY s.id",
        (ask.user, ask.campaign, ask.key)).fetchall()
    body = "\n".join(line for line, _ in sheet_changes.lines(tx, rows, standalone=True) if line)
    return body if f"<@{ask.user}>" in body else signed(ask, lang)


def latest(path, place, lang):
    with get_conn(path) as tx:
        row = tx.execute(
            "SELECT q.question_id FROM questions q JOIN event_reversals r ON r.event_id=q.event_id "
            "WHERE q.kind='console' AND q.status='answered' AND q.answer='confirm' AND q.campaign_id=? "
            "AND q.investigator_id IS ? AND q.user_id=? AND q.channel_id IS ? "
            "AND json_extract(q.snapshot,'$.data.start')=? ORDER BY r.reversed_by DESC LIMIT 1",
            (place.campaign, place.character, str(place.viewer), str(place.channel) if place.channel else None,
             place.start)).fetchone()
        if row:
            return summary(tx, decisions.read(path, row[0]), lang)


def summary(tx, ask, lang):
    if not audience.is_gm(tx, ask.campaign, ask.user):
        return None
    quiet = CampaignService(tx).quiet_revert(ask.campaign, ask.event)
    lines = [signed(ask, lang) if quiet else _line(tx, ask, lang),
             render("history_quiet" if quiet else "history_uncertain", lang)]
    data = ask.snapshot["data"]
    keys = data.get("reopened", ())
    if keys:
        items = {item.question_id: item for item in waiting.keeper_waiting(tx, ask.campaign, keeper=ask.user)}
        open_lines = []
        for key in keys:
            q = questions.get(tx, key)
            if not q or q["campaign_id"] != ask.campaign or question_records.expired(tx, key):
                continue
            try:
                questions.check_subject(tx, q)
                routes = _routes(tx, q, items.get(key), lang, data.get("talent"))
            except CharacterError:
                continue  # A later change can supersede just one of the reopened questions.
            if routes:
                name = data["names"].get(str(q["investigator_id"]), "?")
                number = render("history_question", lang, number=key)
                open_lines.append(f"• {number} · {name} · " + " · ".join(routes))
        if open_lines:
            lines.extend([render("history_open", lang), *open_lines])
    return "\n".join(lines)


def _routes(tx, q, item, lang, talent):
    """A waiting entry is a reminder. Only a verified public post can give it a link."""
    kind = q["kind"]
    cid, iid, event = q["campaign_id"], q["investigator_id"], q["event_id"]
    routes = []
    # A talent draw can share the Mythos question's number but has an independent answer.
    if (kind == "san.talent" or kind == "mythos" and talent) and draw_open(tx, event):
        target = Target(repo_investigators.get(tx, iid), cid)
        if target.inv and current_insanity(tx, target, q["channel_id"]) == event:
            routes.append(render("history_talent", lang))
        elif q["status"] == "open":
            routes.extend([render("b16s_btn_talent", lang), render("history_manual", lang)])
    if q["status"] != "open" or kind == "san.talent":
        return routes
    if kind == "conscious":
        return [render("history_awake", lang)]
    if kind == "con.dying" and q["snapshot"]["data"].get("dead"):
        return [render("history_avoid", lang)] if avoid_offered(tx, cid, iid) else []
    if kind == "con.major" and major_con_owed(tx, cid, iid) is None:
        return []
    if kind == "int" and sanity_day.int_rolled(tx, cid, iid, event):
        return []
    if not item and kind in ("mythos", "san.bout", "roll.bout"):
        return routes
    label = {
        "table": "history_battered", "apply.injury": "wl_apply_injury", "fatal.rule": "wl_fatal_rule",
        "con.standard": "wl_con_standard", "con.dying": "wl_con_dying", "con.hourly": "wl_con_hourly",
        "con.major": "wl_con_major", "int": "wl_int", "san.bout": "wl_san_bout", "mythos": "wl_mythos",
        "belief.first": "wl_belief_first", "roll.bout": "wl_roll_bout",
    }.get(kind, "history_roll_action")
    routes.insert(0, render(label, lang))
    if item and (not item.player_roll or item.message_id):
        routes.append(render("history_list" if item.message_id else "wl_dead", lang))
    if kind in ("con.dying", "con.standard", "con.hourly"):
        routes.append(render("history_con", lang))
        if kind == "con.dying" and avoid_offered(tx, cid, iid):
            routes.append(render("history_avoid", lang))
    elif kind == "int" and sanity_day.int_due(tx, cid, iid) == event:
        routes.append(render("history_int", lang))
    elif kind == "san.bout":
        routes.append(render("history_bout", lang))
    elif q["roll_id"] and (not item or item.can_reopen):
        if item and item.roll_id == q["roll_id"]:
            routes.append(render("history_roll", lang, number=q["roll_id"]))
        else:
            # A Keeper can undo a roll's consequence in another channel of the same campaign.
            routes.append(f"<#{q['channel_id']}> " + render("wl_roll", lang, n=q["roll_id"]))
    else:
        routes.append(render("history_manual", lang))
    return routes
