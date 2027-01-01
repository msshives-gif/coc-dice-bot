"""A menu pick that opened a form draws the menu again (engine/discord/menu_reset.py).

Discord's client keeps a closed form's entry shown in the menu and sends nothing when that entry is picked again
(the package menu's Mythos entry, found on real Discord). Pressed through discord.py's own dispatch, as
test_unanswered does. The fake response fails on a second response to one interaction.
"""
import asyncio
import os
import tempfile
import unittest
from types import SimpleNamespace

import discord

from tests.fakes import FakeFollowup, fake_interaction

OWNER, MESSAGE = 7001, 5150


class EditingFollowup(FakeFollowup):
    def __init__(self):
        super().__init__()
        self.edits = []

    async def edit_message(self, message_id, **kw):
        self.edits.append((message_id, kw))
        return SimpleNamespace(id=message_id, flags=SimpleNamespace(ephemeral=True))


async def form(view, it):
    from engine.discord import announcer
    modal = announcer.Modal(title="Mythos experience")
    modal.add_text("Cthulhu Mythos")
    await it.response.send_modal(modal)


class Pressing(unittest.TestCase):
    """A fresh database, a menu view and a pick on it through discord.py's own dispatch."""
    def setUp(self):
        from tests.helpers import fresh_db
        handle, self.path = tempfile.mkstemp(suffix=".sqlite3")
        os.close(handle)
        self.addCleanup(os.remove, self.path)
        fresh_db(self.path).close()

    @staticmethod
    def view(answer):
        """Two packages, the stored one marked as chosen; ``answer(view, it)`` is what a pick does."""
        from engine.discord import announcer, controls

        class Packages(announcer.View):
            def __init__(self):
                super().__init__()
                self.pick = discord.ui.Select(options=[discord.SelectOption(label="Police", value="police", default=True),
                                                       discord.SelectOption(label="Mythos", value="mythos")])
                self.pick.callback = self.picked
                self.add_item(self.pick)

            async def picked(self, it):
                await answer(self, it)
        view = Packages()
        controls.prepare(view)
        return view

    def press(self, view, *, private=True, store=None, values=("mythos",), custom=None, edit=None):
        """A pick of `values` on `view`'s menu, with the ID the message shows (`custom`, else the menu's own); `edit`
        stands in for the response's edit of the pressed message."""
        it = fake_interaction(OWNER)
        if edit is not None:
            it.response.edit_message = edit
        it.followup = EditingFollowup()
        if store is None:
            store = SimpleNamespace(_synced_message_views={MESSAGE: view})
        it.client = SimpleNamespace(db_path=self.path, _connection=SimpleNamespace(_view_store=store))
        it.locale, it.channel_id, it.channel, it.id = None, None, None, 41
        it.type = discord.InteractionType.component
        it.message = SimpleNamespace(id=MESSAGE, flags=SimpleNamespace(ephemeral=private), edits=[])

        async def edit(**kw):
            it.message.edits.append(kw)
        it.message.edit = edit
        it.data = dict(custom_id=custom or view.pick.custom_id, component_type=3, values=list(values))
        asyncio.run(view._scheduled_task(view.pick, it))
        return it


class Menu(Pressing):
    def test_failed_host_refresh_still_resets_the_delivered_forms_menu(self):
        import sqlite3

        async def locked(view, it):
            it.message.embeds = [object()]
            await form(view, it)

        def refresh(message):
            raise sqlite3.OperationalError("database is locked")

        view = self.view(locked)
        view.form_fields = refresh
        old = view.pick.custom_id
        with self.assertLogs("engine.discord.menu_reset", "ERROR"):
            it = self.press(view, private=True)
        self.assertEqual([c[0] for c in it.response.calls], ["send_modal"])
        self.assertEqual(it.followup.edits, [(MESSAGE, {"view": view})])
        self.assertNotEqual(view.pick.custom_id, old)

    def test_a_form_closed_unsent_leaves_the_menu_drawn_again_with_the_stored_choice(self):
        for private in (True, False):
            with self.subTest(private=private):
                view = self.view(form)
                it = self.press(view, private=private)
                self.assertEqual([c[0] for c in it.response.calls], ["send_modal"])     # the one response
                edits = [kw for _, kw in it.followup.edits] if private else it.message.edits
                self.assertEqual(edits, [{"view": view}])                                # only the controls
                self.assertEqual([o.value for o in view.pick.options if o.default], ["police"])   # as stored
                self.assertEqual(it.followup.calls, [])                                  # no note, no reply

    def test_a_private_refusal_leaves_the_menu_alone(self):
        async def refuse(view, it):
            from engine.discord import replies
            await replies.refuse(it, "gone", self.path)

        it = self.press(self.view(refuse))
        self.assertEqual([c[0] for c in it.response.calls], ["send_message"])
        self.assertEqual(it.followup.edits, [])

    def test_left_alone_when_drawn_by_the_press_kept_as_a_selection_or_replaced_by_a_newer_screen(self):
        from engine.discord import delivery

        async def update(view, it):
            await it.response.edit_message(view=view)

        async def remember(view, it):
            await it.response.defer()
            delivery.selection_only(it)

        for name, answer in (("drawn", update), ("kept", remember)):
            with self.subTest(name):
                it = self.press(self.view(answer))
                self.assertEqual((it.followup.edits, it.message.edits), ([], []))
        with self.subTest("newer screen"):
            view, newer = self.view(form), self.view(form)
            with self.assertLogs("engine.discord.menu_reset", "INFO") as logs:
                it = self.press(view, store=SimpleNamespace(_synced_message_views={MESSAGE: newer}, _views={}))
            self.assertEqual(len(logs.records), 1)
            self.assertRegex(logs.output[0], "INFO:.*Interaction 41.*not the owner")
            self.assertEqual([c[0] for c in it.response.calls], ["send_modal"])
            self.assertEqual(it.followup.edits, [])
        with self.subTest("a menu outside the dispatcher fails every test and proof that draws it"):
            from tests.fakes import check_controls
            view = self.view(form)
            view.pick.callback = form                         # set after the view wrapped it
            with self.assertRaisesRegex(AssertionError, "announcer.py::run"):
                check_controls(view)

    def test_a_deferred_clear_retires_the_menu_even_when_dispatch_entries_survive(self):
        from discord.ui.view import ViewStore
        from engine.discord import delivery, replies
        store = ViewStore(None)
        other = fake_interaction(OWNER)

        async def clear(view, it):
            store.add_view(view, MESSAGE)
            await form(view, it)
            other.client, other.message, other.type = it.client, it.message, it.type
            other.client._connection.prevent_view_updates_for = store.remove_message_tracking
            delivery.watch(other, control=True)
            await other.response.defer()
            await replies.update(other, view=None)

        with self.assertLogs("engine.discord.menu_reset", "INFO") as logs:
            it = self.press(self.view(clear), store=store)
        self.assertEqual(len(logs.records), 1)
        self.assertRegex(logs.output[0], "INFO:.*Interaction 41.*no tracked view")
        self.assertEqual(other.edited, [{"view": None}])
        self.assertEqual([c[0] for c in it.response.calls], ["send_modal"])
        self.assertEqual(it.followup.edits, [])

    def test_missing_menu_warns_once_with_both_sides_of_the_lookup(self):
        async def replace(view, it):
            await form(view, it)
            view.pick.custom_id = "replacement"

        view = self.view(replace)
        picked = view.pick.custom_id
        with self.assertLogs("engine.discord.menu_reset", "INFO") as logs:
            it = self.press(view)
        self.assertEqual(len(logs.records), 1)
        self.assertRegex(logs.output[0], f"WARNING:.*Interaction 41.*{picked}.*replacement")
        self.assertFalse(it.followup.edits)

    def test_bad_suffix_warning_identifies_the_pick_without_its_stamp(self):
        from engine.discord import controls
        view = self.view(form)
        view.pick.custom_id = controls.stamped("screen:unexpected")
        with self.assertLogs("engine.discord.menu_reset", "INFO") as logs:
            it = self.press(view)
        self.assertEqual(len(logs.records), 1)
        self.assertRegex(logs.output[0], "WARNING:.*Interaction 41.*random hex suffix.*screen:unexpected")
        self.assertNotIn(view.pick.custom_id, logs.output[0])
        self.assertFalse(it.followup.edits)


class TalentMenu(Pressing):
    """Pulp Talent choices (apps/discord_bot/creation/pulp_talent_choice.py ChooseTalentView): a skill talent's prompt
    is a new message, so the menu's own message is drawn again with a new ID first, or the client keeps the pick and
    sends nothing when that talent is picked again to change its choice."""

    def talents(self):
        """Fast Load (a skill: a prompt) and Gadget (a free text: a form). The prompt and form are stand-ins: what
        they hold is not under test here."""
        from unittest.mock import patch
        from engine.discord import announcer, controls
        from apps.discord_bot.creation import pulp_talent_choice as choice

        def modal(parent):
            form = announcer.Modal(title="Gadget")
            form.add_text("Gadget")
            return form
        for name, stand_in in (("TalentChoiceView", lambda *a: announcer.View()), ("TalentChoiceModal", modal)):
            patcher = patch.object(choice, name, stand_in)
            patcher.start()
            self.addCleanup(patcher.stop)
        view = choice.ChooseTalentView(self.path, "en", OWNER, 1, ["fast_load", "gadget"], public=True)
        controls.prepare(view)
        return view

    def test_a_skill_talent_picked_draws_the_menu_again_with_a_new_id_before_its_prompt(self):
        view = self.talents()
        old = view.pick.custom_id
        it = self.press(view, values=("fast_load",))
        (kind, _, fields), = it.response.calls
        self.assertEqual((kind, fields["view"]), ("edit_message", view))           # the menu's own message
        self.assertNotEqual(view.pick.custom_id, old)
        self.assertEqual((len(view.pick.custom_id), view.pick.custom_id[:3]), (len(old), old[:3]))   # same stamp
        (text,), _ = it.followup.calls[0]
        self.assertIn("Fast Load", text)                                         # the prompt, a new message

    def test_a_failed_redraw_keeps_the_ids_the_message_shows_so_a_later_form_still_resets_the_menu(self):
        """The review's sequence: Fast Load picked and the redraw refused (the prompt still goes, the menu keeps the
        ID the message and discord.py's store hold); then Gadget picked on that ID, its form closed: the menu is
        found and drawn again."""
        async def refused(*a, **k):
            raise discord.HTTPException(SimpleNamespace(status=500, reason="Server Error"), "busy")

        view = self.talents()
        old = view.pick.custom_id
        with self.assertLogs("apps.discord_bot.creation.pulp_talent_choice", "WARNING"):
            it = self.press(view, values=("fast_load",), edit=refused)
        self.assertEqual(view.pick.custom_id, old)
        (kind, args, _), = it.response.calls
        self.assertEqual(kind, "send_message")
        self.assertIn("Fast Load", args[0])
        it = self.press(view, values=("gadget",), custom=old)
        self.assertEqual([c[0] for c in it.response.calls], ["send_modal"])
        self.assertEqual([kw for _, kw in it.followup.edits], [{"view": view}])
        self.assertNotEqual(view.pick.custom_id, old)


class Handoff(unittest.TestCase):
    def test_a_press_queued_behind_a_woken_waiter_acknowledges_before_it_waits(self):
        """Three presses on one panel: A holds the edit lock (a reset's edit in flight), B queues and defers, and C
        reaches the lock in the very turn A releases it. locked() is False then, but C still queues behind B; it
        must defer first, or a slow edit of B's outlives C's token (review of the fix run, finding 1)."""
        from engine.discord import delivery

        class Response:
            def __init__(self):
                self.done, self.calls = False, []

            def is_done(self):
                return self.done

            async def defer(self):
                self.calls.append("defer")
                self.done = True

        def press(n):
            return SimpleNamespace(id=n, message=SimpleNamespace(id=6262), response=Response(),
                                   edit_original_response=None)

        async def run():
            lock = delivery.edit_lock(None, None, 6262)
            b, c, ready = press(2), press(3), asyncio.Event()
            seen = {}

            async def edit(it, hold, gate=None):
                if gate:
                    await gate.wait()
                async with delivery.card_edit(it, None, None):
                    seen.setdefault("order", []).append(it.id)
                    seen[it.id] = list(it.response.calls)      # what it had answered when it got the lock
                    await asyncio.sleep(hold)

            await lock.acquire()                               # A
            tb = asyncio.create_task(edit(b, 0.05))
            tc = asyncio.create_task(edit(c, 0, ready))
            await asyncio.sleep(0)
            ready.set()                                        # C's own work ends ...
            lock.release()                                     # ... in the turn A lets go
            await asyncio.gather(tb, tc)
            return seen

        seen = asyncio.run(run())
        self.assertEqual(seen["order"], [2, 3])                # C really waited behind B
        self.assertEqual((seen[2], seen[3]), (["defer"], ["defer"]))
