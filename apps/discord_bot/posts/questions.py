"""Shared lifetime for a Discord question. Persist data only, never Python callbacks."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar

import re

import discord

from cocbot.db import question_records
from engine.storage import builds
from engine.storage.one_tx import one_tx
from cocbot.campaigns import questions as store
from cocbot.campaigns.waiting import PUBLIC_SOURCES
from engine.discord import announcer, decisions, post_views, replies
from engine.discord.screen_tags import StoredQuestion
from engine.storage.connection import get_conn, using_connection
from engine.storage.requests import current

restoring_question = ContextVar("restoring_question", default=None)
_parent = ContextVar("parent_question", default=None)


_OLD = re.compile(r"question:([1-9]\d{0,18}):([^:]{1,80})")


KEEPER_REQUESTS = ("fatal.rule", "talent", "typed.zero", "damage.zero", "table.hit", "run.verdict")


def old_key(custom):
    match = _OLD.fullmatch(custom)
    return int(match[1]) if match and int(match[1]) < 2**63 else None


def owns_decision(bot, custom):
    key = old_key(custom)
    if not key:
        return False
    kind = decisions.kind_for(decisions.read(bot.db_path, key))
    return kind is not None and kind.old and kind.old.key is old_key


def restoring(kind):
    row = restoring_question.get()
    return row if row and row["kind"] == kind else None


class Question(StoredQuestion):
    """A single decision can have several controls and any number of copies."""

    @contextmanager
    def forwarding(self, interaction, *kinds, withdrawn=False):
        """Claim a submitted form only if the presenter actually asks its next question."""
        token = _parent.set((self, interaction, kinds, withdrawn))
        try:
            yield
        finally:
            _parent.reset(token)

    def declare(self, db_path, kind, audience, **options):
        """The question this screen asks (ask's arguments), kept until attach asks it: building what a screen
        shows writes nothing."""
        self.declared = (db_path, kind, audience, options)
        return self

    def attach(self):
        """Ask the declared question once (ask: its row, none while a restart restores it, and its controls'
        addresses); without one, nothing. If the ask fails, this screen is unusable: it is never asked again
        (its row may already be saved) and attaching it again raises, so the screen must be drawn anew."""
        if getattr(self, "unusable", False):
            raise RuntimeError("this screen's question could not be asked; draw the screen again")
        declared = getattr(self, "declared", None)
        if declared is not None:
            self.declared = None
            db_path, kind, audience, options = declared
            try:
                self.ask(db_path, kind, audience, **options)
            except BaseException:
                self.unusable = True
                raise
        return self

    def ask(self, db_path, kind, audience, *, data=None, prompt=None, premises=None,
            sets=None, amounts=None, typed=None, tx=None, existing=None, **ids):
        self.question_db = db_path
        self.public_cost = kind == "psychic.pay"
        self.notify = ()
        replay = existing or restoring_question.get()
        self.roll_subject = None
        if kind.startswith("con.") or kind == "int":
            if ids.get("campaign") and ids.get("investigator"):
                self.roll_subject = (ids["campaign"], ids["investigator"])
        self.question_data = replay["snapshot"]["data"] if replay and replay["kind"] == kind else data
        if kind in ("con.dying", "con.standard") and not data.get("dead"):
            self.dying_condition = ids.get("condition")
        self.waiting_kind = kind if audience in store.KEEPER_AUDIENCES else None
        if replay is None:
            parent = _parent.get()
            forward = parent and kind in parent[2]
            writing = nullcontext(tx) if tx is not None else get_conn(db_path)
            if forward:
                writing = parent[0].answering(parent[1], "forward", withdrawn=parent[3])
            with writing as conn, one_tx(conn):
                request = current.get()
                if ids.get("channel") is None and request is not None:
                    ids["channel"] = request.channel
                if getattr(self, "dying_condition", None) and str(data["key"]).startswith("rv:"):
                    # A private reversal must leave the patient's own post usable.
                    prior = conn.execute("SELECT question_id FROM questions WHERE condition_id=? "
                                         "AND kind IN ('con.dying','con.standard') "
                                         "AND status='open' ORDER BY question_id DESC LIMIT 1",
                                         (ids["condition"],)).fetchone()
                    if prior:
                        original = store.get(conn, prior[0])
                        saved = original["snapshot"]["data"]
                        channel = str(ids["channel"]) if ids.get("channel") is not None else None
                        if original["kind"] == kind and original["channel_id"] == channel:
                            self.question_id = prior[0]
                            self.question_data = saved
                            return self.tag()
                        # Another channel or ruleset needs its own controls for the same round.
                        data["round_question"] = saved.get("round_question", prior[0])
                if typed:
                    raw, shown = typed
                    sets = store.absolute_values(raw, shown)
                    amounts = {k: v for k, v in shown.items() if k not in sets}
                snapshot = dict(data=data, prompt=prompt, premises=premises, sets=sets, amounts=amounts)
                self.question_id = store.ask(conn, kind, snapshot, audience, **ids)
                if request:
                    from engine.table import pings
                    # A general damage prompt must not disclose who qualifies for a talent.
                    self.notify_request = request.key if kind != "tough" else None
                    player = ids.get("user") if audience in ("either", "owner", "opener") else None
                    # A request for a ruling, unlike an optional Keeper control, needs an answer.
                    ruling = kind in KEEPER_REQUESTS and (kind != "table.hit" or audience == "keeper")
                    if kind == "run.verdict":
                        # Redrawing a comparison can create another copy of the same ruling.
                        ruling = not conn.execute(
                            "SELECT 1 FROM questions WHERE kind=? AND roll_id=? AND question_id<? LIMIT 1",
                            (kind, ids["roll"], self.question_id)).fetchone()
                    self.notify = pings.recipients(request.actor, tx=conn, waiting=(player,),
                                                   request=ids.get("campaign") if ruling else None,
                                                   visible=not request.quiet)
                if forward:
                    conn.receipt = f"next:{self.question_id}"
        elif replay["kind"] == kind:
            self.question_id = replay["question_id"]
        else:
            return self  # a parent built only to provide context for a child
        self.tag()
        return self

    def current_player(self, original):
        """A live CON or INT button can outlast the player named when it was drawn."""
        with get_conn(self.question_db) as conn:
            row = store.get(conn, self.question_id)
        return row["user_id"] if row and row["status"] == "open" and row["user_id"] else str(original)

    async def present(self, interaction, text, *, edit=False, followup=False, check=None, **options):
        """Keep the exact question, including the channel of a private or edited reply."""
        private = options.get("ephemeral") or edit and replies.on_private_control(interaction)
        notify = fresh_recipients(self) if not (private or edit) else ()
        if check:
            check()
            sent = await announcer.announce(interaction, str(interaction.channel_id), text, view=self,
                                             check=check, wait=True, notify=notify, **options)
        elif edit:
            sent = await interaction.response.edit_message(content=text, view=self, **options)
        elif options.get("ephemeral"):
            options.pop("ephemeral")
            sent = await replies.private(interaction, text, self, **options)
            if sent is None:
                return
        else:
            sent = await replies.send_parts(interaction.followup.send if followup else None, None,
                                            text, self, track=False, ping_it=interaction, notify=notify, **options)
        msg = getattr(sent, "resource", sent)
        channel = getattr(interaction, "channel_id", None)
        with get_conn(self.question_db) as conn, one_tx(conn):
            message, delivery = _address(self, msg, private=bool(private), actor=interaction.user.id)
            question_records.present(conn, self.question_id, text, channel, message, delivery=delivery)

    @contextmanager
    def answering(self, interaction, answer, *, withdrawn=False, validate=None, selected=None):
        with get_conn(self.question_db) as conn:
            channel = getattr(interaction, "channel_id", getattr(getattr(self, "ctx", None), "channel_id", None))
            if not hasattr(interaction, "channel_id") and channel is None:
                channel = store.get(conn, self.question_id)["channel_id"]
            def verify(tx, q):
                if press := builds.current.get():
                    if q["message_id"] is not None and str(q["message_id"]) != press.build.message:
                        raise builds.Expired
                callback = validate or getattr(self, "validate_press", None)
                if callback:
                    with using_connection(self.question_db, tx):
                        callback(tx, q)

            # a refusal names the hero only on a post everyone sees (replies.on_private_control: a form or a
            # private message is not one)
            public = False if isinstance(self, discord.ui.Modal) else None if getattr(
                interaction, "message", None) is None else not replies.on_private_control(interaction)
            with store.answering(conn, self.question_id, interaction.user.id, channel,
                                 answer, withdrawn=withdrawn, validate=verify,
                                 selected=selected, public=public) as tx:
                tx.presser = interaction.user.id
                with using_connection(self.question_db, tx):
                    yield tx
                if answer == "roll" and getattr(self, "dying_condition", None):
                    original = self.question_data.get("round_question", self.question_id)
                    question_records.answer_round(tx, interaction.user.id, self.dying_condition,
                                                  self.question_id, original)


class Decision(Question):
    """A decision on a post with several independent questions."""

    def __init__(self, *items):
        self.children = items


def offers(view):
    controls = getattr(view, "all_controls", view.children)
    offers = {getattr(item, "question", None) for item in controls} - {None}
    offers.update(getattr(view, "shared_questions", ()))
    for part in getattr(view, "parts", ()):
        offers.update(getattr(part, "shared_questions", ()))
    return offers


def fresh_recipients(view, *, kind=None):
    """Only questions just created for this action, including combined controls."""
    req = current.get()
    if not req or not hasattr(view, "children"):
        return ()
    questions = (q for q in offers(view) if getattr(q, "notify_request", None) == req.key
                 and (kind is None or getattr(q, "waiting_kind", None) == kind))
    return tuple(dict.fromkeys(u for q in sorted(questions, key=lambda q: q.question_id) for u in q.notify))


def has_open_question(view):
    if post_views.keeps_controls(getattr(view, "all_controls", view.children)):
        return True
    for offer in offers(view):
        with get_conn(offer.question_db) as conn:
            row = store.get(conn, offer.question_id)
            if row and row["status"] == "open":
                return True
    return False


def delivery_of(msg, *, private=False, actor=None):
    """A returned message can be private even after an attempted public send."""
    ephemeral = getattr(getattr(msg, "flags", None), "ephemeral", None)
    if ephemeral or private:
        request = current.get()
        recipient = actor or (request.actor if request else None)
        return "private", str(recipient) if recipient else None
    if ephemeral is False and getattr(msg, "id", None):
        return "public", None
    return None


def _address(offer, msg, *, private=False, actor=None):
    message = getattr(msg, "id", None)
    if getattr(offer, "public_cost", False) and getattr(getattr(msg, "flags", None), "ephemeral", False):
        return None, None
    kind = getattr(offer, "waiting_kind", None)
    if not kind and not getattr(offer, "track_delivery", False):
        return message, None
    delivery = delivery_of(msg, private=private, actor=actor)
    # Retain explicitly private ids for recovery. A fallback cannot claim the public pointer.
    if not private and kind in PUBLIC_SOURCES and delivery and delivery[0] == "private":
        message = None
    return message, delivery


def posted(view, msg):
    if not getattr(msg, "id", None) or not getattr(view, "children", None):
        return
    channel = getattr(getattr(msg, "channel", None), "id", None)
    for key in offers(view):
        message, delivery = _address(key, msg)
        with get_conn(key.question_db) as conn, one_tx(conn):
            question_records.posted(conn, key.question_id, message, channel, delivery=delivery)


class Receipt(str):
    """A line that says what a press already did, or which command does it now: an answer, not a refusal. An old
    control's reply (apps/discord_bot/recovery/dead_buttons.py) marks every refusal and none of these."""


class QuestionView(Question, announcer.View):
    pass


class QuestionModal(Question, announcer.Modal):
    pass
