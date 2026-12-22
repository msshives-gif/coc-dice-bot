"""Shared lifetime for a Discord question. Persist data only, never Python callbacks."""
from __future__ import annotations

from contextlib import contextmanager, nullcontext
from contextvars import ContextVar

from apps.discord_bot.posts import announcer, replies
import discord

from cocbot.campaigns import questions as store
from engine.storage.connection import get_conn, using_connection
from engine.storage.requests import current

restoring_question = ContextVar("restoring_question", default=None)
_parent = ContextVar("parent_question", default=None)


def restoring(kind):
    row = restoring_question.get()
    return row if row and row["kind"] == kind else None


class Question:
    """A single decision can have several controls and any number of copies."""

    @contextmanager
    def forwarding(self, interaction, *kinds):
        """Claim a submitted form only if the presenter actually asks its next question."""
        token = _parent.set((self, interaction, kinds))
        try:
            yield
        finally:
            _parent.reset(token)

    def ask(self, db_path, kind, audience, *, data=None, prompt=None, premises=None,
            sets=None, amounts=None, typed=None, tx=None, existing=None, **ids):
        self.question_db = db_path
        replay = existing or restoring_question.get()
        self.roll_subject = None
        if kind.startswith("con.") or kind == "int":
            if ids.get("campaign") and ids.get("investigator"):
                self.roll_subject = (ids["campaign"], ids["investigator"])
        self.question_data = replay["snapshot"]["data"] if replay and replay["kind"] == kind else data
        if kind in ("con.dying", "con.standard") and not data.get("dead"):
            self.dying_condition = ids.get("condition")
        if replay is None:
            parent = _parent.get()
            forward = parent and kind in parent[2]
            writing = nullcontext(tx) if tx is not None else get_conn(db_path)
            if forward:
                writing = parent[0].answering(parent[1], "forward")
            with writing as conn:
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
                if forward:
                    conn.receipt = f"next:{self.question_id}"
                elif tx is None:
                    conn.commit()
        elif replay["kind"] == kind:
            self.question_id = replay["question_id"]
        else:
            return self  # a parent built only to provide context for a child
        self.tag()
        return self

    async def present(self, interaction, text, *, edit=False, followup=False, **options):
        """Keep the exact question, including the channel of a private or edited reply."""
        if edit:
            sent = await interaction.response.edit_message(content=text, view=self, **options)
        elif options.get("ephemeral"):
            options.pop("ephemeral")
            sent = await replies.private(interaction, text, self, **options)
            if sent is None:
                return
        else:
            send = interaction.followup.send if followup else interaction.response.send_message
            sent = await send(text, view=self, **options)
        msg = getattr(sent, "resource", sent)
        channel = getattr(interaction, "channel_id", None)
        with get_conn(self.question_db) as conn:
            conn.execute("UPDATE questions SET snapshot=json_set(snapshot,'$.prompt',?), "
                         "channel_id=coalesce(?,channel_id), message_id=coalesce(?,message_id) "
                         "WHERE question_id=? AND status='open'",
                         (text, channel, getattr(msg, "id", None), self.question_id))
            conn.commit()

    def tag(self):
        for item in ([self] if isinstance(self, discord.ui.Modal) else self.children):
            item.question = self
            if getattr(item, "custom_id", None):
                item.custom_id = f"question:{self.question_id}:{item.custom_id.split(':')[-1]}"
        return self

    @contextmanager
    def answering(self, interaction, answer, *, withdrawn=False, validate=None, selected=None):
        with get_conn(self.question_db) as conn:
            channel = getattr(interaction, "channel_id", getattr(getattr(self, "ctx", None), "channel_id", None))
            if not hasattr(interaction, "channel_id") and channel is None:
                channel = store.get(conn, self.question_id)["channel_id"]
            def verify(tx, q):
                callback = validate or getattr(self, "validate_press", None)
                if callback:
                    with using_connection(self.question_db, tx):
                        callback(tx, q)

            with store.answering(conn, self.question_id, interaction.user.id, channel,
                                 answer, withdrawn=withdrawn, validate=verify,
                                 selected=selected) as tx:
                tx.presser = interaction.user.id
                with using_connection(self.question_db, tx):
                    yield tx
                if answer == "roll" and getattr(self, "dying_condition", None):
                    original = self.question_data.get("round_question", self.question_id)
                    tx.execute("UPDATE questions SET status='answered', answer='roll', answered_by=?, "
                               "ended_at=strftime('%Y-%m-%dT%H:%M:%fZ','now') WHERE condition_id=? "
                               "AND status='open' AND question_id<>? AND "
                               "(question_id=? OR json_extract(snapshot,'$.data.round_question')=?)",
                               (str(interaction.user.id), self.dying_condition, self.question_id, original, original))


class Decision(Question):
    """A decision on a post with several independent questions."""

    def __init__(self, *items):
        self.children = items


def _offers(view):
    offers = {getattr(item, "question", None) for item in view.children} - {None}
    offers.update(getattr(view, "shared_questions", ()))
    return offers


def keeps_controls(items):
    """Some recoverable actions have a receipt only after they are used."""
    return any((keep := getattr(item, "keep_on_timeout", None)) and not item.disabled and keep()
               for item in items)


def has_open_question(view):
    if keeps_controls(view.children):
        return True
    for offer in _offers(view):
        with get_conn(offer.question_db) as conn:
            row = store.get(conn, offer.question_id)
            if row and row["status"] == "open":
                return True
    return False


def posted(view, msg):
    if not getattr(msg, "id", None) or not getattr(view, "children", None):
        return
    for key in _offers(view):
        with get_conn(key.question_db) as conn:
            conn.execute("UPDATE questions SET message_id=?, channel_id=coalesce(?, channel_id) "
                         "WHERE question_id=? AND message_id IS NULL",
                         (str(msg.id), getattr(getattr(msg, "channel", None), "id", None), key.question_id))
            conn.commit()


class QuestionView(Question, announcer.View):
    pass


class QuestionModal(Question, announcer.Modal):
    pass
