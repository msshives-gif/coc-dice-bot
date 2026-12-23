"""Draw an insane talent once per insanity and reopen the player's Add button."""
from __future__ import annotations

from apps.discord_bot.play.sanity.table_targets import Target, require_insane_offer
from apps.discord_bot.play.sanity.table_views import TableResultView
from apps.discord_bot.posts.questions import Decision

from cocbot import event_kinds as ek
from cocbot.campaigns import questions, sanity_day
from cocbot.campaigns.concealed import concealed_campaign
from cocbot.campaigns.service import CampaignService
from engine.errors import InvalidState
from cocbot.db import repo_investigators as repo
from engine.storage.connection import get_conn
from engine.text.i18n import Msg, render
from cocbot.pulp import rules as R
from engine.storage.one_tx import one_tx
from cocbot.ui.table_text import table_text


def current_insanity(conn, target, channel):
    """A named table roll goes with the latest active onset that offered a talent here."""
    row = conn.execute(
        "SELECT e.event_id FROM campaign_events e JOIN campaign_conditions c "
        "ON e.old_value=CAST(c.condition_id AS TEXT) JOIN questions q ON q.event_id=e.event_id "
        "WHERE e.kind=? AND e.field IN (?,?) AND e.campaign_id=? AND e.investigator_id=? "
        "AND c.removed_at IS NULL AND q.kind IN ('mythos','san.talent') AND q.channel_id=? "
        "ORDER BY e.event_id DESC LIMIT 1",
        (ek.SANITY_INSANITY, sanity_day.TEMPORARY, sanity_day.INDEFINITE, target.campaign_id,
         target.inv.id, str(channel))).fetchone()
    return row[0] if row else None


def onset_roll(conn, event):
    """Find the same INT roll the button would carry, including a successful push."""
    row = conn.execute(
        "SELECT coalesce(a.new_value,r.new_value) FROM campaign_events e JOIN campaign_events r "
        "ON r.ref_id=e.ref_id AND r.kind=? LEFT JOIN campaign_events a ON a.ref_id=r.event_id AND a.kind=? "
        "WHERE e.event_id=? AND e.field=?", (ek.SANITY_INT, ek.SANITY_INT_AFTER,
                                             event, sanity_day.TEMPORARY)).fetchone()
    return int(row[0].split()[0][1:]) if row else None


def talent_receipt(conn, event):
    # Restoring a withdrawn onset gives it a new ID. Temporary and indefinite insanity
    # from the same loss still have separate draws, including a draw whose Add was never used.
    row = conn.execute(
        "SELECT q.question_id FROM campaign_events e JOIN campaign_events prior "
        "ON prior.kind=e.kind AND prior.campaign_id=e.campaign_id AND prior.investigator_id=e.investigator_id "
        "AND prior.field=e.field AND (prior.event_id=e.event_id OR prior.ref_id=e.ref_id) "
        "JOIN questions q ON q.event_id=prior.event_id AND q.kind='san.add' "
        "WHERE e.event_id=? ORDER BY q.question_id LIMIT 1", (event,)).fetchone()
    return questions.get(conn, row[0]) if row else None


def legacy_award(conn, event):
    """Before san.add, the only receipt for a completed Add was the hero's campaign history."""
    rows = conn.execute(
        "SELECT a.new_value, a.investigator_id FROM campaign_events e JOIN campaign_events a ON a.campaign_id=e.campaign_id "
        "AND a.investigator_id=e.investigator_id WHERE e.event_id=? AND a.event_id>e.event_id "
        f"AND a.kind='{ek.PULP_TALENT_ADD}' AND a.reverted_by_event_id IS NULL "
        "AND NOT EXISTS (SELECT 1 FROM questions q WHERE q.kind='san.add' AND q.investigator_id=e.investigator_id "
        "AND q.event_id>e.event_id AND q.event_id<a.event_id AND q.status='answered') ORDER BY a.event_id", (event,))
    keys = {entry.name: key for key, entry in R.insane_talents().items()}
    for name, iid in rows:
        if name in keys and conn.execute("SELECT 1 FROM investigator_talents WHERE investigator_id=? AND talent_key=?",
                                         (iid, keys[name])).fetchone():
            return name
    return None


def draw_insane_talent(db_path, lang, target, actor, channel, rng, roll=None):
    """Claim the draw and its Add together. A free table roll has no onset to claim."""
    from apps.discord_bot.recovery.question_recovery import recover
    cid, iid = target.campaign_id, target.inv.id
    with get_conn(db_path) as db, one_tx(db) as conn:
        event = target.insanity_event or current_insanity(conn, target, channel)
        if event is None:
            return None
        require_insane_offer(conn, cid, iid, channel, event)
        svc = CampaignService(conn)
        inv = svc._view(svc._participant(cid, iid))
        receipt = talent_receipt(conn, event)
        if not receipt:
            if target.insanity_event is None and (held := legacy_award(conn, event)):
                raise InvalidState(Msg("talent_already_held", key=held))
            tr = R.roll_table("insane_talents", rng)
            view = insane_talent_view(conn, db_path, lang, Target(inv, cid, event), tr.entry, tr.roll,
                                      roll or onset_roll(conn, event), channel, actor)
            for row in conn.execute("SELECT question_id FROM questions WHERE event_id=? AND kind='san.talent' "
                                    "AND status='open'", (event,)).fetchall():
                questions.finish(conn, row[0], "answered", actor, "draw")
            text = table_text(tr, lang, campaign=True, about=inv.name)
            if not view:
                text += "\n" + render("talent_already_held", lang, key=tr.entry.name)
            return text, view
    key = receipt["snapshot"]["data"]["key"]
    if key in inv.talents:
        raise InvalidState(Msg("talent_already_held", key=R.insane_talents()[key].name))
    if target.insanity_event is None and receipt["status"] == "open" and str(actor) == receipt["user_id"]:
        view, _ = recover(db_path, actor, channel, lang, custom=f"question:{receipt['question_id']}:add")
        if view:
            return render("sanity_talent_drawn", lang, talent=R.insane_talents()[key].name), view
    raise InvalidState(Msg("nb_used"))


def insane_talent_view(conn, db_path, lang, target, entry, result, roll, channel, actor=None, *, message=None):
    """The saved Add decision doubles as the receipt for the Keeper's one draw per insanity."""
    if roll and concealed_campaign(conn, roll) is not None:
        roll = None
    key = R.insane_talent_key(entry.name)
    view = TableResultView(db_path, lang, target, entry, talents=[(key, "insane")])
    offer = Decision(*view.talent_buttons).ask(
        db_path, "san.add", "opener", user=target.inv.owner_user_id, campaign=target.campaign_id,
        investigator=target.inv.id, event=target.insanity_event, roll=roll, channel=channel,
        data=dict(key=key, result=result), tx=conn, message=message)
    if not view.talent_buttons:
        if actor is not None:
            questions.finish(conn, offer.question_id, "withdrawn", actor, "held")
        return None
    return view


def restore_insane_talent(conn, db_path, lang, q):
    saved = q["snapshot"]["data"]
    entry = R.insane_talents().get(saved["key"])
    inv = repo.get(conn, q["investigator_id"])
    if not entry or not inv or str(inv.owner_user_id) != q["user_id"]:
        return None
    if saved["key"] in inv.talents:
        raise InvalidState(Msg("talent_already_held", key=entry.name))
    require_insane_offer(conn, q["campaign_id"], inv.id, q["channel_id"], q["event_id"])
    target = Target(inv, q["campaign_id"], q["event_id"])
    view = insane_talent_view(conn, db_path, lang, target, entry, saved["result"], q["roll_id"], q["channel_id"])
    if view:
        view.sanity_post_id = q["message_id"]
    return view
