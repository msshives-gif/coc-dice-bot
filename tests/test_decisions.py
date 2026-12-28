"""The shared decision post (engine/discord/decisions.py) with a made-up kind: several decisions on one post, one
attached to a host post, a choice that opens a form, and the same answers after a restart."""
import asyncio
import json
import os
import tempfile
from types import SimpleNamespace
from unittest import mock

import discord
from discord.components import ActionRow

from engine.discord import decisions, decision_types, waiting
from engine.table.console_text import Waiting
from engine.discord.controls import bare
from engine.errors import InvalidState
from engine.storage import questions
from engine.storage.connection import get_conn
from engine.storage.one_tx import one_tx
from tests.fakes import FakeFollowup, FakeResponse
from tests.helpers import fresh_db

ASKER, OTHER, CHANNEL = 501, 502, 601


def _draw(ask, viewer, lang):
    why = decision_types.Form("Why", (decision_types.Field("reason", "Reason"),))
    return decision_types.Drawn(ask.snapshot["text"], (decision_types.Choice("yes", "Yes", "success"),
                                                  decision_types.Choice("why", "Why", form=why),
                                                  decision_types.Choice("no", "No", withdraws=True)))


def _still(tx, ask, presser):
    if ask.snapshot.get("gone"):
        raise InvalidState("It is gone.")
    return None


def _answer(call):
    return decision_types.Outcome(f"{call.choice}:{call.typed.get('reason', '')}")


VOTE = decision_types.Kind(name="test.vote", audience="actor", draw=_draw, still=_still, answer=_answer,
                      waiting_label=lambda ask, viewer, lang: f"vote {viewer}")


_client = SimpleNamespace(db_path=None)


def it(who, message=None, custom=None, modal=None):
    return SimpleNamespace(id=next(_ids), user=SimpleNamespace(id=who), guild_id=None, channel_id=CHANNEL, locale=None,
                           client=_client,
                           response=FakeResponse(), followup=FakeFollowup(), message=message,
                           type=discord.InteractionType.modal_submit if modal is not None else discord.InteractionType.component,
                           data=dict(custom_id=custom, components=modal) if modal is not None else dict(custom_id=custom,
                                                                                         component_type=2))


_ids = iter(range(7000, 8000))


def said(press):
    return [(kind, (args[0] if args else kw.get("content"))) for kind, args, kw in press.response.calls] + [
        ("followup", (args[0] if args else kw.get("content"))) for args, kw in getattr(press.followup, "calls", ())]


class DecisionPost:
    def __init__(self):
        folder = tempfile.mkdtemp()
        self.path = os.path.join(folder, "db.sqlite3")
        fresh_db(self.path).close()

    def ask(self, **snapshot):
        with get_conn(self.path) as conn, one_tx(conn) as tx:
            key = questions.ask(tx, "test.vote", json.dumps(snapshot), "actor", user=str(ASKER), channel=str(CHANNEL))
        return decisions.read(self.path, key)

    def status(self, ask):
        return decisions.read(self.path, ask.key).status


def test_decision_post():
    run = asyncio.run
    post = DecisionPost()
    with mock.patch.dict(decisions.kinds(), {"test.vote": VOTE}), mock.patch.object(_client, "db_path", post.path):
        # Two decisions on one post: answering one greys its own choices and keeps the other's.
        first, second = post.ask(text="Lamp?"), post.ask(text="Door?")
        view = decisions.View(post.path, [first, second], "en")
        assert [(bare(b.custom_id), b.row) for b in view.children][:4] == [
            (f"jd:{first.key}:yes", 0), (f"jd:{first.key}:why", 0), (f"jd:{first.key}:no", 0),
            (f"jd:{second.key}:yes", 1)]
        stranger = it(OTHER)
        run(view.children[0].callback(stranger))
        assert said(stranger)[0][0] == "send_message" and post.status(first) == "open"
        press = it(ASKER)
        run(view.children[0].callback(press))
        assert post.status(first) == "answered" and post.status(second) == "open"
        assert [b.disabled for b in view.children] == [True, True, True, False, False, False]
        assert said(press) == [("edit_message", None), ("followup", "yes:")]

        # After a restart the message carries both decisions' buttons: the answer is private, the post stays.
        message = SimpleNamespace(id=9, components=[ActionRow(row) for row in view.to_components()])
        restart = it(ASKER, message, f"jd:{second.key}:yes")
        run(decisions.restore(restart, restart.data["custom_id"]))
        assert said(restart) == [("edit_message", None), ("followup", "yes:")] and post.status(second) == "answered"
        again = it(ASKER, message, f"jd:{first.key}:no")
        run(decisions.restore(again, again.data["custom_id"]))
        assert said(again) == [("send_message", "This was already saved.")]

        # Attached to a host post: a Cancel greys its own choices; the host's control stays.
        host = decisions.attach(_Host(), post.path, third := post.ask(text="Stay?"), "en", row=1)
        cancel = it(ASKER)
        run(host.no_button.callback(cancel))
        assert post.status(third) == "withdrawn" and not host.children[0].disabled and host.yes_button.disabled
        late = it(ASKER, None, f"jd:{third.key}:yes")
        run(decisions.restore(late, late.data["custom_id"]))
        assert said(late) == [("send_message", "This was already cancelled.")]

        # A choice that opens a form, submitted after a restart: what was typed is the answer.
        fourth = post.ask(text="Why?")
        opener = it(ASKER, None, f"jd:{fourth.key}:why")
        run(decisions.restore(opener, opener.data["custom_id"]))
        kind, (form,), _ = opener.response.calls[0]
        assert kind == "send_modal" and bare(form.custom_id) == f"jd:{fourth.key}:why"
        typed = [dict(type=1, components=[dict(type=4, custom_id="reason", value="drafty")])]
        submit = it(ASKER, SimpleNamespace(flags=SimpleNamespace(ephemeral=True)), f"jd:{fourth.key}:why", modal=typed)
        run(decisions.restore(submit, submit.data["custom_id"]))
        assert said(submit) == [("edit_message", "why:drafty")] and post.status(fourth) == "answered"

        # It can no longer be answered: why, in its place, and closed for good.
        gone = post.ask(text="Gone?", gone=True)
        press = it(ASKER, SimpleNamespace(flags=SimpleNamespace(ephemeral=True)), f"jd:{gone.key}:yes")
        run(decisions.restore(press, press.data["custom_id"]))
        assert said(press) == [("edit_message", "It is gone.")]
        late = it(ASKER, None, press.data["custom_id"])
        run(decisions.restore(late, late.data["custom_id"]))
        assert post.status(gone) == "stale" and said(late) == [("send_message", "It is gone.")]
        fifth = post.ask(text="Bell")
        with get_conn(post.path) as tx:
            for ask in (first, second, fourth):
                assert decisions.waiting(tx, ask.key, ASKER, "en", campaign=None) is None
            item = Waiting("test.vote", "missing", decision=fifth.key)
            feed = lambda *_: [item]
            assert list(waiting.rows(tx, feed, None, None, ASKER, "en")) == [(item, f"vote {ASKER}")]
            assert not list(waiting.rows(tx, feed, None, None, OTHER, "en"))
            assert not list(waiting.rows(tx, feed, 1, None, ASKER, "en"))


class _Host(decisions.announcer.View):
    def __init__(self):
        super().__init__(timeout=None)
        own = discord.ui.Button(label="Host", custom_id="host:1")

        async def nothing(interaction):
            return None
        own.callback = nothing
        self.add_item(own)


def test_an_empty_form_cannot_answer_a_required_field_or_press_a_button():
    post = DecisionPost()
    with mock.patch.dict(decisions.kinds(), {"test.vote": VOTE}), mock.patch.object(_client, "db_path", post.path):
        ask = post.ask(text="Vote")
        for choice in ("why", "yes", "no"):
            empty = it(ASKER, None, f"jd:{ask.key}:{choice}", modal=[])
            asyncio.run(decisions.restore(empty, empty.data["custom_id"]))
            assert post.status(ask) == "open" and empty.response.calls[0][2]["ephemeral"]


def test_public_form_answer_never_replaces_the_host():
    post = DecisionPost()
    with mock.patch.dict(decisions.kinds(), {"test.vote": VOTE}), mock.patch.object(_client, "db_path", post.path):
        ask = post.ask(text="Vote")
        host = decisions.View(post.path, [ask], "en")
        message = SimpleNamespace(id=9, flags=SimpleNamespace(ephemeral=False), content="Public",
                                  components=[ActionRow(row) for row in host.to_components()])
        custom = f"jd:{ask.key}:why"
        typed = [dict(type=18, component=dict(type=4, custom_id="reason", value="secret"))]
        submit = it(ASKER, message, custom, typed)
        asyncio.run(decisions.restore(submit, custom))
        kind, args, data = submit.response.calls[0]
        assert kind == "edit_message" and not args and data.keys() == {"view"}
        assert all(b.disabled for b in data["view"].children)
        assert submit.followup.calls[0][1]["ephemeral"] and said(submit)[-1] == ("followup", "why:secret")
