"""Lane Tk: the Keeper picks the effect of Scary, Shadow and Handy before the roll (docs/PULP.md "Talents in play").

Expected values are authored here from the lane brief (the owner: "Those three should be before the roll"; "player
selects use talent -> keeper picks effect with a button -> player confirms or declines use -> roll happens"), never
computed by the code under test: the census of parts with two effects, the one-effect buttons as they were at e2236ea
(a bonus die below five net dice, a dropped penalty die below zero, one step easier above Regular), the settling table
of K3, and the dice of each roll (units first, then the tens dice). Mocked interactions, a real temporary database.
Lane Tk2 (the z-tests): a request pinned to its campaign and investigator, one press at a time, its window counted from
the posting, names that ping nobody, the messages' wording and the bilingual rules summary, authored from that brief.
Lane Tk3 (the y-tests): a roll press that fails closes its request, every press acknowledged before it waits its turn,
the window counted from the sending, a pick that did not land, a pick in a channel that left the campaign, and the two
tests review B showed missing, authored from that brief.
Lane Tk4 (the q-tests): fakes that hold every waiting point of a press, the schedule matrix (every ordered pair of press
kinds, every waiting point of the first held, equal to the same presses one after the other), the census of waiting
points read from the source, and a failure planted at each of them, authored from that brief.
Lane Tk5 (the x-tests): the request fails closed, authored from that brief. Its invariants, which the tests state:
I1. A roll is made only by a roll press on an open request, and "Roll with it" rolls only the effect its button carried
    when that equals the installed pick (so: an effect whose display was confirmed).
I2. Once a request is closed, no press on it rolls, cancels or edits its message.
I3. After any failed edit of the request's message, the request is closed.
The fault model. In scope, and the invariants hold under every one: F1 any interleaving of presses on one request (any
number, any people); F2 any awaited call to Discord (acknowledgement, edit, follow-up) raising, both when Discord did
not apply it and when it did; F3 any exception from planning, the roll service or the database, at any point of a roll
press; F4 a press's task cancelled at any waiting point. Out of scope, known limits: the process dying or restarting;
Discord delivering presses in a different order than they were made; what a real client displays. (A failure inside
synchronous library or runtime code while a redraw builds its buttons is covered too: any failure of a redraw closes.)
"""
import ast
import asyncio
import json
import os
import re
import sys
import unittest

from cocbot.i18n import CATALOG, render
from cocbot.pulp import rules as R
from tests import test_pulp_discord_play as play
from tests.test_discord_layer import HAVE_DISCORD, FakeFollowup, FakeResponse
from tests.test_pulp_talent_parts import ALL_TALENTS

ALICE, BOB, KEEPER, TABLE, LOUNGE, GUILD = play.ALICE, play.BOB, play.KEEPER, play.TABLE, play.LOUNGE, play.GUILD
CAROL = 444444444444444444          # an assistant Keeper of the campaign
DAVE = 555555555555555555           # the Keeper of ANOTHER campaign
ELSEWHERE = 700000000000000077      # that campaign's channel
CJK = re.compile(r"[一-鿿]")
NOT_USED = "The effect named in \x60declare:\x60 is not used"
# lane Kv: a participant's /check hidden:true in the campaign's channel
KV_REFUSED = ("⚠️ Rolls in **Masks**'s channels are open to the Keeper, so nothing was rolled. Roll again without "
              "`hidden`; for a roll the table should not see, use your private channel with the Keeper.")

# --- authored tables ------------------------------------------------------------------------------------------------
# K1: the parts whose data gives two effects (B5), and the subject each is rolled on here
TWO_EFFECTS = {("scary", "intimidate"): "intimidate", ("shadow", "stealth"): "stealth",
               ("handy", "repair"): "mechanical_repair"}
# K1: every part with ONE effect applied after the roll, its effect and a subject it acts on (as at e2236ea)
ONE_EFFECT = {("night_vision", "spot"): ("easier", "spot_hidden"), ("night_vision", "shoot"): ("drop_penalty", "handgun"),
              ("power_lifter", "lift"): ("bonus_die", "STR"), ("arcane_insight", "cast"): ("bonus_die", "POW"),
              ("fast_load", "load"): ("drop_penalty", "handgun"), ("beady_eye", "small"): ("drop_penalty", "handgun"),
              ("beady_eye", "melee"): ("drop_penalty", "handgun"), ("rapid_fire", "shots"): ("drop_penalty", "handgun")}


def _one_button(effect, difficulty, net):
    """The button rule at e2236ea for a part with one effect, written out."""
    return {"bonus_die": net < 5, "drop_penalty": net < 0, "easier": difficulty != "regular"}[effect]


SKILLS = {"Intimidate": 50, "Stealth": 50, "Mechanical Repair": 50, "Spot Hidden": 50, "Handgun": 50}
# K3: the effects possible by (difficulty, net dice as asked): "both", the one, or None
POSSIBLE = {("regular", 0): "bonus_die", ("regular", 5): None, ("hard", 0): "both", ("hard", 5): "easier",
            ("extreme", 0): "both", ("extreme", 5): "easier"}
# K3: who settles a part with both effects possible, by (roller, hidden). Lane Kv: a participant's hidden roll is refused
# ("refused"; a plan built by hand with hidden is settled as without it: hidden plays no part)
BOTH_SETTLED_BY = {("participant, keeper rule", False): "keeper", ("participant, keeper rule", True): "refused",
                   ("participant, player rule", False): "player", ("participant, player rule", True): "refused",
                   ("outside a campaign", False): "player", ("outside a campaign", True): "player",
                   ("the Keeper in their own channel", False): "player",
                   ("the Keeper in their own channel", True): "player"}


_RV = os.path.join("apps", "discord_bot", "roll_views.py")
# lane Tk4, Q3(d): the one waiting point where a failure is planted; lane Tk5, C1: "refused" (raised before the call
# took effect) or "applied" (a call to Discord that took effect, then raised: its response lost)
_PLANT = {"at": None, "mode": "refused", "hits": []}
LIMIT = 2.0             # lane Tk5, C4: the longest any test here waits for a press, so a leaked place fails, not hangs


class _Planted(Exception):
    """A failure planted at one waiting point (lane Tk4, Q3 d): the call did not take effect."""


class _Lost(_Planted):
    """Lane Tk5, C1: a call to Discord that took effect, then raised (its response lost on the way back)."""


async def _limited(aw):
    """Lane Tk5, C4: await with the time limit LIMIT."""
    return await asyncio.wait_for(aw, LIMIT)


async def _settle():
    """Let every task that can run go as far as it can."""
    for _ in range(30):
        await asyncio.sleep(0)


def _after_commit():
    """Lane Tk3, Y1's failure after the roll's commit: the roll is stored, then the database fails."""
    import sqlite3
    from unittest import mock
    from cocbot.pulp.roll_talents import RollTalentService
    real = RollTalentService.check

    def check(svc, *a, **k):
        real(svc, *a, **k)
        raise sqlite3.OperationalError("database is locked")
    return mock.patch.object(RollTalentService, "check", check)


def _site():
    """The place in roll_views.py the running call was made from: (qualified function name, line)."""
    f = sys._getframe(1)
    while f is not None and not f.f_code.co_filename.endswith(_RV):
        f = f.f_back
    return (f.f_code.co_qualname, f.f_lineno) if f is not None else None


def _planted_here(stage="refused"):
    """Raise the planted failure when the running call comes from the waiting point it is planted at, at the stage the
    plant's mode names: "refused" before the call takes effect, "applied" after it took effect (lane Tk5, C1)."""
    at, site = _PLANT["at"], _site()
    if at is not None and site is not None and site[0] == at[0] and at[1] <= site[1] <= at[2] \
            and stage == _PLANT["mode"]:
        _PLANT["hits"].append(site)
        raise (_Lost if stage == "applied" else _Planted)(site)


class _Ack(FakeResponse):
    """Lane Tk4, Q3(a): a press's response as Discord gives it. Its first response is awaited and can be held like
    an edit or a follow-up (the press's ``holds``); it is done only once it has completed; one first response per
    interaction (also while the first is still on its way)."""
    press = None

    def __init__(self):
        super().__init__()
        self.started = False

    async def _record(self, kind, *a, **k):
        assert not self.started, "interaction responded to twice"
        self.started = True
        if self.press is not None:
            await self.press.wait("ack")
        self._done = True
        self.calls.append((kind, a, k))
        if self.press is not None:
            self.press.applied("ack")


class _Followup(FakeFollowup):
    """Lane Tk4, Q3(a): a follow-up needs the press acknowledged (completed), and can be held or fail."""

    def __init__(self, press):
        super().__init__()
        self.press = press

    async def send(self, *a, **k):
        assert self.press.response.is_done(), "a follow-up sent before the press was acknowledged"
        await self.press.wait("followup")
        self.calls.append((a, k))
        self.press.applied("followup")


def _buttons(view):
    """What a message's buttons look like (None: no view)."""
    if view is None:
        return None
    return tuple((type(i).__name__, getattr(i, "label", None), str(getattr(i, "style", None)),
                  str(getattr(i, "emoji", None))) for i in view.children)


def _embed(e):
    if e is None:
        return None
    d = e.to_dict()
    d.pop("timestamp", None)
    return json.dumps(d, sort_keys=True, ensure_ascii=False)


def _message(k):
    """A message as the table sees it: content, embed, buttons."""
    return k.get("content"), _embed(k.get("embed")), _buttons(k.get("view"))


def _it(uid, channel, landed=None, gate=None, response=None, board=None):
    """Lane Tk3, Y2: play.it's interaction with what a press that was acknowledged answers through: Discord's edit of
    the original response (the request's message), recorded in ``edits``; it needs the press acknowledged first, and
    the response allows one first response. Lane Tk2, Z2: the edit lands only once ``gate`` is set (None: at once),
    noting the order in which edits land in ``landed`` as (user, keyword arguments).
    Lane Tk4, Q3(a): every waiting point of the press (its acknowledgement, its edit, its first follow-up) can be
    held: ``holds`` maps "ack", "edit" or "followup" to an event the first such call waits for, and ``reached`` notes
    each point reached while held; ``board`` (a list) gets the message as each edit lands, with its buttons.
    Lane Tk5, C1: ``fails`` maps a point to how its first call fails: "refused" (raises, nothing applied) or "applied"
    (the call takes effect, then raises: the board shows the edit, but the view is not registered for its buttons, as
    discord.py registers it only once the edit's call has returned); ``failed`` notes each failure. ``seen`` is each
    edit of the message as it landed, a snapshot (not the live view); ``held_at`` is where in roll_views.py each held
    point was reached (C2). A board entry is (presser, the message, its buttons as they landed, registered)."""
    p = play.it(uid, channel)
    p.response = response if response is not None else _Ack()
    p.response.press = p
    p.followup = _Followup(p)
    p.edits, p.holds, p.reached, p.points = [], {}, [], []
    p.fails, p.failed, p.seen, p.held_at = {}, [], [], []

    async def wait(point):
        p.points.append(point)
        _planted_here()
        hold = p.holds.pop(point, None)
        if hold is not None:
            p.reached.append(point)
            p.held_at.append(_site())
            await hold.wait()
        if p.fails.get(point) == "refused":
            del p.fails[point]
            p.failed.append((point, "refused"))
            raise _Planted(point)
    p.wait = wait

    def applied(point):
        """After a call took effect: it raises now when its failure is planted or set as "applied"."""
        _planted_here("applied")
        if p.fails.get(point) == "applied":
            del p.fails[point]
            p.failed.append((point, "applied"))
            raise _Lost(point)
    p.applied = applied

    async def edit_original_response(*a, **k):
        assert p.response.is_done(), "the original response edited before the press was acknowledged"
        if gate is not None:
            await gate.wait()
        await p.wait("edit")
        p.edits.append(("edit_original_response", a, k))
        p.seen.append(_message(k))
        if landed is not None:
            landed.append((uid, k))
        if board is not None:
            board.append((uid, _message(k), list(k["view"].children) if k.get("view") is not None else [], False))
            at = len(board) - 1
        p.applied("edit")
        if board is not None:                   # the call returned: discord.py registers the view for its buttons
            board[at] = board[at][:3] + (True,)
    p.edit_original_response = edit_original_response
    return p


class _Deadline(_Ack):
    """Lane Tk3, Y2: a response past Discord's deadline for a first response once ``expired`` is set: any first
    response then fails as Discord answers it (404, Unknown interaction)."""
    expired = False

    async def _record(self, kind, *a, **k):
        if self.expired:
            import discord
            from types import SimpleNamespace
            raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"),
                                   {"code": 10062, "message": "Unknown interaction"})
        await super()._record(kind, *a, **k)


class _Helpers(unittest.TestCase):
    pass


for _name in ("setUp", "tearDown", "arun", "conn", "inv", "set_res", "give", "pulp_cmd", "keeper_cmd", "campaign"):
    setattr(_Helpers, _name, getattr(play.PulpDiscordTests, _name))     # helpers only, no tests collected twice


class CensusDataTests(unittest.TestCase):
    def test_k1_exactly_three_parts_have_two_effects_and_the_one_effect_parts_are_as_before(self):
        two = {(k, p.id) for k in ALL_TALENTS for p in R.talent_parts(k) if R.keeper_choice(p.apply)}
        self.assertEqual(two, set(TWO_EFFECTS))
        one = {(k, p.id): p.apply[0] for k in ALL_TALENTS for p in R.talent_parts(k)
               if len(p.apply) == 1 and not p.declare}
        self.assertEqual(one, {k: v[0] for k, v in ONE_EFFECT.items()})
        walked = 0
        for difficulty in ("regular", "hard", "extreme"):
            for net in range(-5, 6):
                for apply in (("easier", "bonus_die"), ("bonus_die", "easier")):
                    self.assertIsNone(R.after_roll_effect(apply, net, difficulty))
                for effect in ("bonus_die", "drop_penalty", "easier"):
                    want = effect if _one_button(effect, difficulty, net) else None
                    self.assertEqual(R.after_roll_effect((effect,), net, difficulty), want, (effect, difficulty, net))
                walked += 1
        self.assertEqual(walked, 33)


@unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
class KeeperPickTests(_Helpers):
    # --- fixtures ---
    def skill(self, name, value, uid=ALICE, iid=None):
        from cocbot.characters.service import InvestigatorService
        with self.conn() as c:
            InvestigatorService(c).set_skill(uid, iid or self.ada_id, name, value)

    def table(self):
        """Campaign Masks at TABLE with Ada joined (Pulp), CAROL its assistant; DAVE keeps campaign Other elsewhere."""
        from cocbot.campaigns.service import CampaignService
        for name, value in SKILLS.items():
            self.skill(name, value)
        for key in ("scary", "shadow", "handy"):
            self.give(key)
        self.cid = self.campaign()
        with self.conn() as c:
            svc = CampaignService(c)
            svc.set_assistant(KEEPER, self.cid, CAROL, True)
            svc.create(DAVE, "Other", channel_id=ELSEWHERE, guild_id=GUILD)
        return self.cid

    def rule(self, **changes):
        """The campaign's rules changed through the service; lane Kv: roll_visibility "private" (refused there now) is
        stored by hand, as a rules row from before."""
        from cocbot.campaigns.service import CampaignService
        from tests.helpers import store_rules
        with self.conn() as c:
            if changes.get("roll_visibility") == "private":
                store_rules(c, self.cid, KEEPER, **changes)
            else:
                CampaignService(c).set_rules(KEEPER, self.cid, **changes)

    def keeper_hero(self, talents=("scary",)):
        """K's own finished Pulp hero (a Keeper's personal hero rolling in their channel: no campaign context)."""
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        with self.conn() as c:
            svc = InvestigatorService(c)
            h = svc.create(KEEPER, "Kit", ruleset="pulp")
            PulpService(c).set_archetype(KEEPER, h.id, "beefcake")
            svc.set_characteristics(KEEPER, h.id, play.FULL)
            hid = svc.finalize(KEEPER, h.id).id
            svc.select(KEEPER, hid, GUILD)
            for k in talents:
                PulpService(c).add_talent(KEEPER, hid, k, "pulp", "award")
            for name, value in SKILLS.items():
                svc.set_skill(KEEPER, hid, name, value)
        return hid

    def check(self, subject="intimidate", difficulty="hard", declare="scary", uid=ALICE, channel=TABLE, bp=0,
              hidden=False, dice=(5, 2, 7, 7, 7, 7, 7)):
        play.feed(*dice)
        i = play.it(uid, channel)
        self.arun(self.bot.tree.get_command("check").callback(
            i, subject, bp, play.choice(difficulty) if difficulty else None, True, hidden, declare))
        return i

    def request(self, **kw):
        from apps.discord_bot.roll_views import KeeperPickView
        i = self.check(**kw)
        kind, args, k = i.response.calls[0]
        self.assertEqual(kind, "send_message")
        self.assertIsInstance(k.get("view"), KeeperPickView, play.text_of(i.response.calls[0]))
        return i, args[0], k["view"]

    def press(self, button, uid, dice=(), channel=TABLE):
        if dice:
            play.feed(*dice)
        p = _it(uid, channel)
        self.arun(button.callback(p))
        return p

    # Lane Q2: the test's own reads go through one connection kept for the test (opened as get_conn opens one),
    # not a new connection per read. Each SELECT runs on its own, outside any transaction, so it reads what is
    # committed at that moment, as a new connection would (SQLite checks the file for changes at the start of
    # every read). Every read is fetched whole, so no read is left holding the file. It is dropped before the test
    # replaces the database file (_screen) and before the base tearDown removes it.
    def reader(self):
        if getattr(self, "_reader", None) is None:
            from cocbot.db.connection import connect
            self._reader = connect(self.db)
        return self._reader

    def drop_reader(self):
        if getattr(self, "_reader", None) is not None:
            self._reader.close()
            self._reader = None

    def tearDown(self):
        self.drop_reader()
        super().tearDown()

    def q(self, sql, *args):
        return [tuple(r) for r in self.reader().execute(sql, args).fetchall()]

    def state(self):
        """Every table a request could touch, and the investigator's own row."""
        counts = tuple(self.q(f"SELECT COUNT(*) FROM {t}")[0][0]
                       for t in ("rolls", "roll_talents", "campaign_events", "pulp_events"))
        return counts, self.q("SELECT * FROM investigators WHERE investigator_id=?", self.ada_id), \
            self.q("SELECT * FROM campaign_investigators ORDER BY 1, 2")

    def last(self):
        return self.q("SELECT roll_id, bonus_penalty, difficulty, natural, visibility FROM rolls "
                      "ORDER BY roll_id DESC")[0]

    def ephemeral(self, press):
        """The answer only the presser sees: a follow-up, the press having been acknowledged (lane Tk3, Y2)."""
        self.assertEqual(press.response.calls, [("defer", (), {})])
        args, k = press.followup.calls[0]
        self.assertTrue(k.get("ephemeral"))
        return args[0]

    def shown(self, press):
        """The one edit of the request's message a press made, through the original response (lane Tk3, Y2)."""
        self.assertEqual(press.response.calls, [("defer", (), {})])
        self.assertEqual(len(press.edits), 1, press.edits)
        return press.edits[0]

    # --- invariant 1: no button after the roll, in a campaign and outside; the service refuses ---------------------
    def test_i1_no_two_effect_part_ever_gets_a_button_and_one_effect_parts_keep_theirs(self):
        from cocbot.campaigns.checks import plan_check
        from cocbot.characters.service import CharacterError
        from cocbot.pulp.roll_talents import RollTalentService
        self.table()
        for key in ("night_vision", "power_lifter", "arcane_insight", "fast_load", "beady_eye", "rapid_fire"):
            self.give(key)
        subjects = sorted(set(TWO_EFFECTS.values()) | {s for _, s in ONE_EFFECT.values()})
        walked, refused = 0, 0
        with self.conn() as c:
            svc = RollTalentService(c)
            for channel in (TABLE, LOUNGE):
                for subject in subjects:
                    plan = plan_check(c, ALICE, GUILD, channel, subject)
                    for difficulty in ("regular", "hard", "extreme"):
                        for net in range(-5, 6):
                            roll = svc.check(plan, ALICE, guild_id=GUILD, channel_id=channel, bonus_penalty=net,
                                             difficulty=difficulty, talents_on=False).roll
                            got = {(b.talent_key, b.part_id): b.effect for b in svc.display(roll).buttons}
                            want = {part: effect for part, (effect, s) in ONE_EFFECT.items()
                                    if s == subject and _one_button(effect, difficulty, net)}
                            with self.subTest(channel=channel, subject=subject, difficulty=difficulty, net=net):
                                self.assertEqual(got, want)
                                walked += 1
                            for (key, pid), s in TWO_EFFECTS.items():
                                if s != subject:
                                    continue
                                for effect in ("easier", "bonus_die"):
                                    before = self.state()
                                    with self.assertRaises(CharacterError) as e:
                                        svc.apply(ALICE, roll.id, key, pid, effect, request_id=f"x{roll.id}{effect}")
                                    self.assertEqual(e.exception.args[0].code, "tk_apply_before_roll")
                                    self.assertEqual(self.state(), before)
                                    refused += 1
        self.assertEqual(walked, 2 * len(subjects) * 3 * 11)
        self.assertEqual(refused, 2 * 3 * 3 * 11 * 2)

    def test_i1_the_roll_message_tells_to_name_it_before_the_roll(self):
        from cocbot.preferences import set_language
        self.table()
        for lang in ("en", "zh", "both"):
            with self.conn() as c:
                set_language(c, ALICE, lang)
            i = self.check(declare=None, channel=LOUNGE)
            desc = i.response.calls[0][2]["embed"].description
            view = i.response.calls[0][2].get("view")
            with self.subTest(lang=lang):
                self.assertFalse([b for b in (view.apply_buttons if view else ()) if b.label.startswith("Scary")])
                # talent lines follow pulp_text.data_lang: Chinese in zh, English in en and bilingual
                self.assertIn(render("tk_part_declare_first", "zh" if lang == "zh" else "en"), desc)

    # --- invariant 2: the settling table ---------------------------------------------------------------------------
    def _plans(self):
        """(roller label, user, channel, rule) for the four rollers of the table."""
        return [("participant, keeper rule", ALICE, TABLE, "keeper"), ("participant, player rule", ALICE, TABLE, "player"),
                ("outside a campaign", ALICE, LOUNGE, "keeper"), ("the Keeper in their own channel", KEEPER, TABLE, "keeper")]

    def test_i2_the_settling_table(self):
        import dataclasses
        from cocbot.campaigns.checks import plan_check
        from cocbot.characters.service import InvalidState
        from cocbot.pulp.roll_talents import settle
        self.table()
        self.keeper_hero(("scary", "shadow", "handy"))
        walked = 0
        for who, uid, channel, rule in self._plans():
            self.rule(talent_pick=rule)
            for hidden in (False, True):
                for (key, pid), subject in TWO_EFFECTS.items():
                    part = next(p for p in R.talent_parts(key) if p.id == pid)
                    refused = BOTH_SETTLED_BY[(who, hidden)] == "refused"
                    with self.conn() as c:
                        if refused:                 # lane Kv: refused; then a plan built by hand, hidden
                            with self.assertRaises(InvalidState) as e:
                                plan_check(c, uid, GUILD, channel, subject, hidden=True)
                            self.assertEqual(e.exception.args[0].code, "kv_hidden_refused")
                            plan = dataclasses.replace(plan_check(c, uid, GUILD, channel, subject), hidden=True)
                        else:
                            plan = plan_check(c, uid, GUILD, channel, subject, hidden=hidden)
                    for (difficulty, net), possible in POSSIBLE.items():
                        s = settle(plan, part, net, difficulty)
                        if possible is None:
                            want = ("impossible", ())
                        elif possible == "both":
                            want = (BOTH_SETTLED_BY[(who, False) if refused else (who, hidden)], ("easier", "bonus_die"))
                        else:
                            want = ("one", (possible,))
                        with self.subTest(who=who, hidden=hidden, part=key, difficulty=difficulty, net=net):
                            self.assertEqual((s.who, s.effects), want)
                            walked += 1
        self.assertEqual(walked, 4 * 2 * 3 * 6)

    def test_i2_the_table_through_the_command(self):
        """/check declare:scary for each roller and hidden: Hard (both possible), Regular (one), Regular at five dice
        (none)."""
        self.table()
        self.keeper_hero()
        walked = 0
        for who, uid, channel, rule in self._plans():
            self.rule(talent_pick=rule)
            for hidden in (False, True):
                if BOTH_SETTLED_BY[(who, hidden)] == "refused":         # lane Kv: every case refused, nothing rolled
                    for case, difficulty, bp in (("hard", "hard", 0), ("regular", None, 0), ("regular, five dice", None, 5)):
                        before = self.state()
                        i = self.check(uid=uid, channel=channel, hidden=True, difficulty=difficulty, bp=bp)
                        with self.subTest(who=who, hidden=hidden, case=case):
                            self.assertEqual(i.response.calls, [("send_message", (KV_REFUSED,), {"ephemeral": True})])
                            self.assertEqual(self.state(), before)
                    walked += 1
                    continue
                before = self.state()
                i = self.check(uid=uid, channel=channel, hidden=hidden)
                text = play.text_of(i.response.calls[0])
                with self.subTest(who=who, hidden=hidden, case="hard"):
                    if BOTH_SETTLED_BY[(who, hidden)] == "keeper":
                        self.assertNotIn("ephemeral", i.response.calls[0][2])
                        self.assertIn("A Keeper of this campaign picks its effect", text)
                    else:
                        self.assertIn("Say which use of Scary", text)
                        self.assertIn("scary:intimidate:easier", text)
                        self.assertIn("scary:intimidate:bonus_die", text)
                    self.assertEqual(self.state(), before)
                rolls = self.q("SELECT COUNT(*) FROM rolls")[0][0]
                self.check(uid=uid, channel=channel, hidden=hidden, difficulty=None)            # Regular: one
                with self.subTest(who=who, hidden=hidden, case="regular"):
                    self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], rolls + 1)
                    self.assertEqual(self.q("SELECT talent_key, how, effect FROM roll_talents ORDER BY row_id DESC")[0],
                                     ("scary", "declared", "bonus_die"))
                before = self.state()
                i = self.check(uid=uid, channel=channel, hidden=hidden, difficulty=None, bp=5)  # none possible
                with self.subTest(who=who, hidden=hidden, case="regular, five dice"):
                    self.assertIn("Scary cannot give a bonus die on this roll", play.text_of(i.response.calls[0]))
                    self.assertEqual(self.state(), before)
                walked += 1
        self.assertEqual(walked, 8)

    # --- K4: declare and the list ---------------------------------------------------------------------------------
    def test_k4_declare_list_follows_who_settles(self):
        self.table()
        cb = self.bot.tree.get_command("check")._params["declare"].autocomplete

        def ask(difficulty=None, bp=0, hidden=False, channel=TABLE):
            i = play.it(ALICE, channel)
            i.namespace.target_or_skill = "intimidate"
            if difficulty:
                i.namespace.difficulty = play.choice(difficulty)
            i.namespace.bonus_penalty = bp
            i.namespace.hidden = hidden
            return [(c.name, c.value) for c in self.arun(cb(i, ""))]
        keeper = [("Scary: the Keeper picks the effect (before the roll)", "scary:intimidate")]
        both = [("Scary: the roll one difficulty level easier", "scary:intimidate:easier"),
                ("Scary: a bonus die", "scary:intimidate:bonus_die")]
        self.assertEqual(ask("hard"), keeper)
        self.assertEqual(ask("extreme"), keeper)
        self.assertEqual(ask("hard", hidden=True), keeper)        # lane Kv: hidden plays no part (refused at /check)
        self.assertEqual(ask("hard", channel=LOUNGE), both)
        self.assertEqual(ask(), [("Scary: a bonus die", "scary:intimidate:bonus_die")])
        self.assertEqual(ask("hard", bp=5), [("Scary: the roll one difficulty level easier", "scary:intimidate:easier")])
        self.assertEqual(ask(bp=5), [])
        self.rule(talent_pick="player")
        self.assertEqual(ask("hard"), both)

    def test_k4_an_effect_typed_where_the_keeper_picks_is_not_used(self):
        self.table()
        for value in ("scary", "scary:intimidate", "scary:intimidate:bonus_die", "Scary:intimidate:easier"):
            before = self.state()
            _, text, view = self.request(declare=value)
            with self.subTest(value=value):
                self.assertEqual(self.state(), before)
                self.assertEqual(view.effects, ("easier", "bonus_die"))
                (self.assertIn if value.count(":") == 2 else self.assertNotIn)(NOT_USED, text)

    # --- invariants 3, 4, 5: the request rolls nothing; who may press; one roll ----------------------------------
    def test_i3_a_request_rolls_nothing(self):
        self.table()
        before = self.state()
        i, text, view = self.request()
        self.assertEqual(self.state(), before)
        self.assertNotIn("ephemeral", i.response.calls[0][2])
        self.assertIn("Ada · User asks to use **Scary** on **Intimidate** (Hard)", text)
        self.assertEqual(sorted(view.pick_buttons), ["bonus_die", "easier"])
        self.assertIsNone(view.roll_with_button)
        self.press(view.pick_buttons["easier"], KEEPER)
        self.assertEqual(self.state(), before)                  # the Keeper's pick writes nothing either

    def test_i4_who_may_press(self):
        self.table()
        _, text, view = self.request()
        for uid in (ALICE, BOB, DAVE):
            before = self.state()
            p = self.press(view.pick_buttons["easier"], uid)
            with self.subTest(picker=uid):
                self.assertIn("Only a Keeper of this campaign can pick the effect", self.ephemeral(p))
                self.assertIsNone(view.pick)
                self.assertIsNone(view.roll_with_button)
                self.assertEqual(self.state(), before)
        for uid in (KEEPER, CAROL, BOB):
            for button in (view.roll_without_button, view.cancel_button):
                p = self.press(button, uid)
                with self.subTest(roller_button=button.label, uid=uid):
                    self.assertIn("Only the player who asked can roll or cancel this", self.ephemeral(p))
        for uid, effect in ((KEEPER, "easier"), (CAROL, "bonus_die"), (KEEPER, "easier")):
            p = self.press(view.pick_buttons[effect], uid)
            kind, _, k = self.shown(p)
            with self.subTest(keeper=uid, effect=effect):
                self.assertEqual(kind, "edit_original_response")
                self.assertEqual(view.pick, effect)
                self.assertIs(k["view"], view)
                self.assertIn(render(f"pp_apply_{effect}", "en"), k["content"])
                self.assertIsNotNone(view.roll_with_button)
        p = self.press(view.roll_with_button, KEEPER)
        self.assertIn("Only the player who asked", self.ephemeral(p))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 0)

    def test_i5_one_roll_and_then_the_request_is_closed(self):
        from apps.discord_bot.roll_views import run_check
        self.table()
        i, _, view = self.request()
        self.press(view.pick_buttons["bonus_die"], KEEPER)
        first = self.press(view.roll_with_button, ALICE, dice=(5, 2, 7))
        self.assertEqual(self.shown(first)[0], "edit_original_response")
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)
        for button, uid in ((view.roll_with_button, ALICE), (view.roll_without_button, ALICE),
                            (view.cancel_button, ALICE), (view.pick_buttons["easier"], KEEPER)):
            p = self.press(button, uid, dice=(1, 1, 1))
            with self.subTest(button=button.label):
                self.assertIn("This request is closed", self.ephemeral(p))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)
        self.assertTrue(view.is_finished())
        # the same request id at the service: the stored roll, replayed, nothing written
        before = self.state()
        _, out = run_check(self.db, ALICE, GUILD, TABLE, view.args, "en", i.id, declare="scary:intimidate:bonus_die",
                           keeper_picked=True)
        self.assertTrue(out.replayed)
        self.assertEqual(out.roll.id, self.last()[0])
        self.assertEqual(self.state(), before)
        # a cancelled request: every button refuses
        _, _, view = self.request()
        p = self.press(view.cancel_button, ALICE)
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertIn("withdrew the request", self.shown(p)[2]["content"])
        self.assertIsNone(self.shown(p)[2]["view"])
        for button, uid in ((view.roll_without_button, ALICE), (view.pick_buttons["easier"], KEEPER),
                            (view.cancel_button, ALICE)):
            self.assertIn("This request is closed", self.ephemeral(self.press(button, uid)))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)

    # --- invariant 6: the roll is the declared roll ------------------------------------------------------------------
    def test_i6_the_roll_is_the_declared_roll(self):
        """One Hard Intimidate roll per effect with fixed dice, against a hand-written expectation, and the same roll
        declared by the player with /check declare:scary:intimidate:<effect> in a player-rule campaign."""
        self.table()
        # (effect, dice, rolls row: net dice, difficulty, natural)
        expected = [("easier", (5, 2), (0, "regular", 25)), ("bonus_die", (5, 7, 2), (1, "hard", 25))]
        for effect, dice, row in expected:
            i, _, view = self.request()
            self.press(view.pick_buttons[effect], KEEPER)
            p = self.press(view.roll_with_button, ALICE, dice=dice)
            rid = self.last()[0]
            with self.subTest(effect=effect):
                self.assertEqual(self.last()[1:4], row)
                self.assertEqual(self.q("SELECT talent_key, part_id, how, effect, luck_cost, actor_user_id, request_id "
                                        "FROM roll_talents WHERE roll_id=?", rid),
                                 [("scary", "intimidate", "declared", effect, 0, str(ALICE), str(i.id))])
                desc = self.shown(p)[2]["embed"].description
                self.assertIn(f"**Scary**: declared before the roll: {render(f'pp_apply_{effect}', 'en')}, applied "
                              f"by the bot.", desc)
                self.assertIsNone(self.shown(p)[2]["content"])
        self.rule(talent_pick="player")
        for effect, dice, row in expected:
            self.check(declare=f"scary:intimidate:{effect}", dice=dice)
            with self.subTest(effect=effect, by="player"):
                self.assertEqual(self.last()[1:4], row)

    def test_i6_the_keepers_history_line_reads_as_for_a_declared_part(self):
        """Lane Kv: a request rolled under a stored private rule writes no "private roll" line (its result is public);
        an old row (a private roll with the Keeper's pick, stored before, made without a command) reads as before."""
        from cocbot.campaigns.service import CampaignService
        from cocbot.ui.keeper_text import event_line
        from tests.helpers import old_private_roll
        self.table()
        self.rule(roll_visibility="private")
        _, _, view = self.request()
        self.press(view.pick_buttons["bonus_die"], KEEPER)
        self.press(view.roll_with_button, ALICE, dice=(5, 7, 2))
        self.assertEqual(self.last()[4], "public")
        self.assertEqual(self.q("SELECT COUNT(*) FROM campaign_events WHERE kind='roll'")[0][0], 0)
        play.feed(5, 7, 2)
        with self.conn() as c:
            old_private_roll(c, ALICE, GUILD, TABLE, "intimidate", difficulty="hard",
                             declare="scary:intimidate:bonus_die", keeper_picked=True)
            evs = [e for e in CampaignService(c).history(KEEPER, self.cid) if e.kind == "roll"]
        self.assertEqual(len(evs), 1)
        self.assertIn("🤖 Auto · Scary: declared before the roll: a bonus die", event_line(evs[0], "en"))
        self.assertIn(f"#{self.last()[0]} Intimidate 50 (hard)", event_line(evs[0], "en"))

    # --- invariant 7: fresh at the roll ------------------------------------------------------------------------------
    def test_i7_the_press_follows_the_state_at_the_press(self):
        from cocbot.pulp.service import PulpService
        self.table()
        # the talent lost between the request and the press: refused, nothing written, the request still open
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        with self.conn() as c:
            PulpService(c).remove_talent(ALICE, self.ada_id, "scary")
        before = self.state()
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertIn("does not have Scary", self.ephemeral(p))
        self.assertEqual(self.state(), before)
        self.assertFalse(view.closed)
        p = self.press(view.roll_without_button, ALICE, dice=(5, 2))      # still open: rolls without the talent
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertEqual(self.last()[1:4], (0, "hard", 25))
        self.assertEqual(self.q("SELECT COUNT(*) FROM roll_talents WHERE roll_id=?", self.last()[0])[0][0], 0)
        self.give("scary")
        # the rule switched to the player between the pick and the press: the roll is made, with the effect picked
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        self.rule(talent_pick="player")
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertEqual(self.last()[1:5], (0, "regular", 25, "public"))
        self.rule(talent_pick="keeper")
        # lane Kv: a private rule stored between the pick and the press: the roll is public all the same
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        self.rule(roll_visibility="private")
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertEqual(self.last()[4], "public")
        self.assertIsNotNone(self.shown(p)[2]["embed"])
        self.assertEqual(p.followup.calls, [])
        # and back to public: the request message becomes the result
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        self.rule(roll_visibility="public")
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertEqual(self.last()[4], "public")
        self.assertIsNotNone(self.shown(p)[2]["embed"])
        self.assertEqual(p.followup.calls, [])

    # --- invariant 8, as changed by lane Kv: a stored private rule; the request and its result are public -----------
    def test_i8_private_campaign_public_request_private_result(self):
        self.table()
        self.rule(roll_visibility="private")
        i, text, view = self.request(dice=())
        self.assertNotIn("ephemeral", i.response.calls[0][2])                   # the request is public
        self.press(view.pick_buttons["bonus_die"], KEEPER)
        p = self.press(view.roll_with_button, ALICE, dice=(5, 7, 2))           # 25 against Hard 25
        kind, _, k = self.shown(p)
        self.assertEqual(kind, "edit_original_response")
        self.assertIsNone(k["content"])                                         # the request became the result
        self.assertIn("25", k["embed"].description)
        self.assertEqual(p.followup.calls, [])
        self.assertEqual(self.last()[4], "public")
        self.assertEqual(self.q("SELECT COUNT(*) FROM campaign_events WHERE kind='roll'")[0][0], 0)

    # --- invariant 9: the rule -----------------------------------------------------------------------------------------
    def test_i9_the_rule_through_keeper_rules(self):
        from cocbot.campaigns.rules import CampaignRules
        from cocbot.campaigns.service import CampaignService
        from cocbot.ui.keeper_text import rules_summary
        self.table()
        call = self.keeper_cmd("rules", play.it(KEEPER, TABLE))
        self.assertIn("two-effect talents (Scary, Shadow, Handy): the Keeper picks the effect", play.text_of(call))
        call = self.keeper_cmd("rules", play.it(KEEPER, TABLE), talent_pick=play.choice("player"))
        self.assertIn("the player picks the effect", play.text_of(call))
        with self.conn() as c:
            _, rules = CampaignService(c).rules(KEEPER, self.cid)
        self.assertEqual(rules.talent_pick, "player")
        self.assertNotIn("two-effect", rules_summary(CampaignRules(), "en"))          # a standard 7e campaign
        self.assertIn("由守秘人选择效果", rules_summary(CampaignRules(ruleset="pulp"), "zh"))
        both = rules_summary(CampaignRules(ruleset="pulp", talent_pick="player"), "both")
        self.assertEqual(both.count("the player picks the effect"), 1)
        self.assertEqual(both.count("由玩家选择效果"), 1)
        for line in both.split("\n"):
            self.assertFalse("the player picks" in line and "由玩家选择效果" in line, line)

    # --- lane Tk2, Z1: a request is pinned to the campaign and the investigator it was made for --------------------
    GONE = ("Ada · User's request to use **Scary** on **Intimidate** no longer applies. Nothing was rolled; a new "
            "`/check` starts afresh.")
    WHY_CAMPAIGN = "⚠️ This channel is no longer the table of the campaign this request was made in, so nothing was rolled."
    WHY_HERO = ("⚠️ The investigator this request was made for is no longer the one you play in this campaign, so nothing "
                "was rolled.")
    WAITING = ("🎭 Ada · User asks to use **Scary** on **Intimidate** (Hard). A Keeper of this campaign picks its effect.\n"
               "Waiting for a Keeper. Meanwhile Ada · User can roll without the talent or cancel.")

    def everything(self):
        """The row count of every table in the database."""
        names = [r[0] for r in self.q("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'")]
        return {n: self.q(f'SELECT COUNT(*) FROM "{n}"')[0][0] for n in names}

    def _unlink(self):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            CampaignService(c).unlink_channel(KEEPER, self.cid, TABLE)

    def _relink(self):
        """Review B's case: the channel moves to DAVE's campaign Other (Pulp, private rolls: lane Kv, a rule stored by
        hand, read as public), where Ada plays too."""
        from cocbot.campaigns.service import CampaignService
        from tests.helpers import store_rules
        self._unlink()
        with self.conn() as c:
            svc = CampaignService(c)
            other = svc.campaign_for_channel(ELSEWHERE).id
            svc.set_rules(DAVE, other, ruleset="pulp")
            store_rules(c, other, DAVE, roll_visibility="private")
            svc.invite(DAVE, other, ALICE)
            svc.join(ALICE, other, self.ada_id)
            svc.link_channel(DAVE, other, TABLE, guild_id=GUILD)

    def _archive(self):
        with self.conn() as c:
            c.execute("UPDATE campaigns SET status='archived' WHERE campaign_id=?", (self.cid,))
            c.commit()

    def _leave(self):
        from cocbot.campaigns.service import CampaignService
        with self.conn() as c:
            CampaignService(c).leave(ALICE, self.cid)

    def _rejoin(self):
        """Review B's case: the roller leaves and joins again with Newt, Intimidate 80, who holds Scary too."""
        from cocbot.campaigns.service import CampaignService
        from cocbot.characters.service import InvestigatorService
        from cocbot.pulp.service import PulpService
        self._leave()
        with self.conn() as c:
            svc = InvestigatorService(c)
            h = svc.create(ALICE, "Newt", ruleset="pulp")
            PulpService(c).set_archetype(ALICE, h.id, "beefcake")
            svc.set_characteristics(ALICE, h.id, play.FULL)
            newt = svc.finalize(ALICE, h.id).id
            PulpService(c).add_talent(ALICE, newt, "scary", "pulp", "award")
            svc.set_skill(ALICE, newt, "Intimidate", 80)
            CampaignService(c).invite(KEEPER, self.cid, ALICE)
            CampaignService(c).join(ALICE, self.cid, newt)

    def test_z1_a_request_rolls_only_for_its_campaign_and_investigator(self):
        cases = [("channel unlinked", self._unlink, self.WHY_CAMPAIGN),
                 ("relinked to another campaign", self._relink, self.WHY_CAMPAIGN),
                 ("campaign archived", self._archive, self.WHY_CAMPAIGN),
                 ("roller left", self._leave, self.WHY_HERO),
                 ("rejoined with another hero holding Scary", self._rejoin, self.WHY_HERO)]
        walked = 0
        for name, change, why in cases:
            for with_talent in (True, False):
                if walked:
                    self.tearDown()
                    self.setUp()
                self.table()
                _, _, view = self.request()
                self.press(view.pick_buttons["bonus_die"], KEEPER)
                change()
                before = (self.everything(), self.state())
                button = view.roll_with_button if with_talent else view.roll_without_button
                p = self.press(button, ALICE, dice=(5, 7, 2))
                with self.subTest(case=name, with_talent=with_talent):
                    kind, _, k = self.shown(p)
                    self.assertEqual(kind, "edit_original_response")
                    self.assertEqual((k["content"], k["embed"], k["view"]), (self.GONE, None, None))
                    self.assertEqual(p.followup.calls, [((why,), {"ephemeral": True})])
                    self.assertEqual((self.everything(), self.state()), before)        # no row in any table
                    self.assertTrue(view.closed)
                    self.assertTrue(view.is_finished())
                    for b, uid in ((view.roll_without_button, ALICE), (view.pick_buttons["easier"], KEEPER)):
                        self.assertEqual(self.ephemeral(self.press(b, uid, dice=(1, 1, 1))), "⚠️ This request is closed.")
                    self.assertEqual(self.everything(), before[0])
                walked += 1
        self.assertEqual(walked, 10)

    def test_z1_a_pick_by_someone_no_longer_a_keeper_is_cleared(self):
        from cocbot.campaigns.service import CampaignService
        self.table()
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], CAROL)                          # the assistant picks
        with self.conn() as c:
            CampaignService(c).set_assistant(KEEPER, self.cid, CAROL, False)    # and is demoted
        before = (self.everything(), self.state())
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        kind, _, k = self.shown(p)
        self.assertEqual(kind, "edit_original_response")
        self.assertEqual((k["content"], k["embed"]), (self.WAITING, None))
        self.assertIs(k["view"], view)
        self.assertEqual(p.followup.calls, [(("⚠️ Whoever picked the effect is no longer a Keeper of this campaign: the "
                                              "pick was cleared and nothing was rolled. Wait for a Keeper to pick "
                                              "again.",), {"ephemeral": True})])
        self.assertEqual((self.everything(), self.state()), before)
        self.assertEqual((view.pick, view.roll_with_button, view.closed), (None, None, False))
        self.assertEqual(self.ephemeral(self.press(view.pick_buttons["bonus_die"], CAROL)),
                         "⚠️ Only a Keeper of this campaign can pick the effect.")
        self.press(view.pick_buttons["easier"], KEEPER)                         # a Keeper picks again: it rolls
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertEqual(self.last()[1:4], (0, "regular", 25))

    def test_z1_controls_the_hero_values_and_the_rules_at_the_press(self):
        """What Z1 leaves fresh at the press: the skill's value (the rule and the visibility: test_i7)."""
        self.table()
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        self.skill("Intimidate", 90)
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertEqual(self.q("SELECT target, difficulty, natural FROM rolls ORDER BY roll_id DESC")[0],
                         (90, "regular", 25))

    # --- lane Tk2, Z2: one press at a time; the roll is the pick on the roller's screen ------------------------------
    def _overlap(self, first, second, dice=(), past_deadline=False):
        """Press ``first`` with its message edit held until ``second`` has been pressed too, as Discord can deliver
        two presses while the first one's answer is on its way. Returns (the message edits in the order they landed,
        the first press, the second). Lane Tk3, Y2: ``past_deadline``: the second press's deadline for a first
        response passes while the first one's answer is held."""
        landed = []
        gate = asyncio.Event()
        (b1, u1), (b2, u2) = first, second
        p1, p2 = _it(u1, TABLE, landed, gate), _it(u2, TABLE, landed, response=_Deadline())
        if dice:
            play.feed(*dice)

        async def run():
            t1 = asyncio.ensure_future(b1.callback(p1))
            for _ in range(5):
                await asyncio.sleep(0)
            t2 = asyncio.ensure_future(b2.callback(p2))
            for _ in range(5):
                await asyncio.sleep(0)
            p2.response.expired = past_deadline
            gate.set()
            await asyncio.gather(t1, t2)
        self.arun(run())
        return landed, p1, p2

    def test_z2_a_pick_change_then_a_roll_press(self):
        self.table()
        # "Roll with it" on the screen that showed easier, pressed while the change to a bonus die is on its way
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        shown = view.roll_with_button
        landed, k, a = self._overlap((view.pick_buttons["bonus_die"], KEEPER), (shown, ALICE), dice=(5, 2))
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 0)
        self.assertEqual(self.ephemeral(a), "⚠️ The Keeper's pick changed before your roll: nothing was rolled. The "
                                            "request shows the current pick.")
        self.assertEqual([who for who, _ in landed], [KEEPER])
        self.assertIn("Picked by User: **a bonus die**.", landed[-1][1]["content"])
        self.assertFalse(view.closed)
        p = self.press(view.roll_with_button, ALICE, dice=(5, 7, 2))           # the screen now shows a bonus die
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertEqual(self.q("SELECT effect FROM roll_talents"), [("bonus_die",)])
        self.assertEqual(self.last()[1:4], (1, "hard", 25))
        # "Roll without the talent" and "Cancel" pressed while a pick change is on its way: the last edit is theirs
        for button, final in (("roll_without_button", "result"), ("cancel_button", "cancel")):
            _, _, view = self.request()
            self.press(view.pick_buttons["easier"], KEEPER)
            rolls = self.q("SELECT COUNT(*) FROM rolls")[0][0]
            landed, k, a = self._overlap((view.pick_buttons["bonus_die"], KEEPER), (getattr(view, button), ALICE),
                                         dice=(5, 2))
            with self.subTest(button=button):
                self.assertEqual([who for who, _ in landed], [KEEPER, ALICE])
                last = landed[-1][1]
                if final == "result":
                    self.assertIsNone(last["content"])
                    self.assertIsNotNone(last["embed"])
                    self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], rolls + 1)
                    self.assertEqual(self.q("SELECT COUNT(*) FROM roll_talents WHERE roll_id=?", self.last()[0]),
                                     [(0,)])
                else:
                    self.assertEqual(last["content"], "Ada · User withdrew the request to use **Scary** on "
                                                      "**Intimidate**. Nothing was rolled.")
                    self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], rolls)
                    self.assertIsNone(last["view"])
                self.assertIsNot(last["view"], view)                            # never the request again

    def test_z2_a_roll_press_then_a_pick_change(self):
        self.table()
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        landed, a, k = self._overlap((view.roll_with_button, ALICE), (view.pick_buttons["bonus_die"], KEEPER),
                                     dice=(5, 2))
        self.assertEqual(self.q("SELECT effect FROM roll_talents"), [("easier",)])     # what the roller's press carried
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)
        self.assertEqual(self.last()[1:4], (0, "regular", 25))
        self.assertEqual(self.ephemeral(k), "⚠️ This request is closed.")
        self.assertEqual([who for who, _ in landed], [ALICE])                    # the result, never the request again
        self.assertIsNot(landed[-1][1]["view"], view)
        self.assertIsNone(landed[-1][1]["content"])
        self.assertIsNotNone(landed[-1][1]["embed"])

    # --- lane Tk2, Z3: the window is counted from the posting --------------------------------------------------------
    def test_z3_the_request_ends_thirty_minutes_after_it_was_posted(self):
        from unittest import mock
        ended = ("⚠️ This request has ended: it lasts 30 minutes from when it was posted. Nothing was rolled; a new "
                 "`/check` starts afresh.")
        clock = [1000.0]
        self.table()
        with mock.patch("apps.discord_bot.roll_views.monotonic", lambda: clock[0]):
            _, _, view = self.request()
            clock[0] = 1000.0 + 28 * 60                                         # minute 28: a bystander, a pick
            self.assertEqual(self.ephemeral(self.press(view.cancel_button, BOB)),
                             "⚠️ Only the player who asked can roll or cancel this.")
            self.assertEqual(self.shown(self.press(view.pick_buttons["easier"], KEEPER))[0], "edit_original_response")
            for minute in (30, 31):
                clock[0] = 1000.0 + minute * 60
                for button, uid in ((view.roll_with_button, ALICE), (view.roll_without_button, ALICE),
                                    (view.cancel_button, ALICE), (view.pick_buttons["bonus_die"], KEEPER)):
                    before = self.everything()
                    p = self.press(button, uid, dice=(5, 2))
                    with self.subTest(minute=minute, button=button.label):
                        self.assertEqual(self.ephemeral(p), ended)
                        self.assertEqual(self.everything(), before)
            self.assertEqual(view.pick, "easier")
            # control: a request posted at minute 31 still rolls at minute 31 + 29:59
            _, _, view = self.request()
            clock[0] += 29 * 60 + 59
            p = self.press(view.roll_without_button, ALICE, dice=(5, 2))
            self.assertEqual(self.shown(p)[0], "edit_original_response")
            self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)

    # --- lane Tk2, Z4: names cannot ping -------------------------------------------------------------------------------
    def test_z4_a_hero_named_with_mentions_pings_nobody(self):
        from discord.utils import MISSING
        from discord.webhook.async_ import interaction_message_response_params
        name = "<@222222222222222222> @everyone"
        self.table()
        with self.conn() as c:
            c.execute("UPDATE investigators SET name=? WHERE investigator_id=?", (name, self.ada_id))
            c.commit()

        def sent(call):
            """The content and the allowed_mentions Discord would get for this call, built by discord.py itself with
            the bot's default."""
            kind, args, k = call
            content = args[0] if args else k.get("content")
            params = interaction_message_response_params(
                type=4, content=content, allowed_mentions=k.get("allowed_mentions", MISSING),
                previous_allowed_mentions=self.bot.allowed_mentions)
            return content, params.payload["data"].get("allowed_mentions")
        i, _, view = self.request()
        posts = {"request": i.response.calls[0]}
        posts["pick line"] = self.shown(self.press(view.pick_buttons["easier"], KEEPER))
        posts["cancel line"] = self.shown(self.press(view.cancel_button, ALICE))
        # lane Kv: the private-result line is gone (a request's result is always the public message)
        for what, call in posts.items():
            content, allowed = sent(call)
            with self.subTest(post=what):
                self.assertIn(name, content)
                self.assertEqual(allowed, {"parse": []})

    # --- lane Tk2, Z5: what the messages say ---------------------------------------------------------------------------
    def test_z5_the_line_on_an_undeclared_roll_is_true_whoever_settles(self):
        line = ("Intimidate rolls are one difficulty level easier or get a bonus die (picked before the roll). Not applied "
                "by the bot: it works only when named before the roll, in `/check declare:` (next time).")
        self.table()
        for who, channel, rule, hidden in (("the Keeper picks", TABLE, "keeper", False),
                                           ("player rule", TABLE, "player", False),
                                           ("outside", LOUNGE, "keeper", False),
                                           ("hidden outside", LOUNGE, "keeper", True)):   # lane Kv: refused at TABLE
            self.rule(talent_pick=rule)
            i = self.check(declare=None, channel=channel, hidden=hidden)
            desc = i.response.calls[0][2]["embed"].description
            with self.subTest(who=who):
                self.assertIn(line, desc)
                self.assertNotIn("Keeper picks", desc)
        # the same parts as /pulp talents lists them
        listing = play.text_of(self.pulp_cmd("talents", play.it(ALICE, LOUNGE)))
        self.assertIn("Its effect: the roll one difficulty level easier or a bonus die (picked before the roll).", listing)
        self.assertNotIn("Keeper picks", listing)

    def test_z5_the_request_names_the_dice_asked_for(self):
        self.table()
        for bp, want in ((2, "Bonus dice asked for: 2."), (-1, "Penalty dice asked for: 1."), (0, None)):
            _, text, view = self.request(bp=bp)
            with self.subTest(bp=bp):
                lines = text.split("\n")
                if want is None:
                    self.assertNotIn("dice asked for", text)
                    self.assertEqual(len(lines), 2)
                else:
                    self.assertEqual(lines[1], want)
                self.press(view.pick_buttons["easier"], KEEPER)
                self.assertEqual(want is not None, "dice asked for" in view.content())

    # --- lane Tk2, Z6: the rules summary in bilingual mode -----------------------------------------------------------
    PAIRS = (("the player picks the effect", "由玩家选择效果"), ("Luck spending on", "幸运消耗开启"),
             ("talents per hero 2", "每名英雄天赋数 2"), ("starting skills capped at 80", "起始技能上限 80"),
             ("rolls public", "检定公开"))

    def test_z6_bilingual_rules_and_info_name_each_setting_once_per_language(self):
        from cocbot.preferences import set_language
        from cocbot.ui.keeper_text import roster_screen
        from cocbot.campaigns.rules import CampaignRules
        self.table()
        self.rule(talent_pick="player")
        with self.conn() as c:
            set_language(c, KEEPER, "both")
            set_language(c, ALICE, "both")
        rules = play.text_of(self.keeper_cmd("rules", play.it(KEEPER, TABLE)))
        i = play.it(ALICE, TABLE)
        self.arun(self.campaign_cog.app_command.get_command("info").callback(self.campaign_cog, i))
        info = i.response.calls[0][2]["embed"].description
        footer = roster_screen("Masks", [], 0, 2, CampaignRules(ruleset="pulp", talent_pick="player",
                                                                 luck_spending=True), "keeper", "both").footer
        for where, text in (("/keeper rules", rules), ("/campaign info", info), ("Keeper panel footer", footer)):
            pairs = self.PAIRS + {"/campaign info": (("Your role: Player", "你的身份：玩家"),),
                                  "Keeper panel footer": (("your role: Keeper", "你的身份：守秘人"),)}.get(where, ())
            for en, zh in pairs:
                with self.subTest(where=where, setting=en):
                    self.assertEqual((text.count(en), text.count(zh)), (1, 1), text)
                    for line in text.split("\n"):
                        self.assertFalse(en in line and zh in line, line)

    def test_z6_bilingual_rules_reply_fits_with_a_long_name_and_every_option(self):
        """An 80-character name, bilingual, a standard campaign switched to Pulp in one command: with every option
        changed, and with review B's set (Pulp, other rulesets; at the base commit with private rolls too, 2,100
        characters, cut mid-command; lane Kv removed the visibility option). Luck spending is left unset so the note on it turning on is in the reply, the longest case."""
        from cocbot.campaigns.service import CampaignService
        from cocbot.preferences import set_language
        long_name = "N" * 80
        with self.conn() as c:
            set_language(c, KEEPER, "both")
        option_sets = {
            "every option": dict(critical_max=5, fumble=play.choice("only_100"),
                                 ruleset=play.choice("pulp"), luck_cap=play.choice(25), talents=4, certain_death=False,
                                 halve_sanity=False, fumble_cost=play.choice(25), other_rulesets=True, skill_cap=200,
                                 talent_pick=play.choice("player")),
            "review B's set": dict(ruleset=play.choice("pulp"), other_rulesets=True)}     # lane Kv: no visibility
        for n, (label, options) in enumerate(option_sets.items()):
            with self.conn() as c:
                cid = CampaignService(c).create(KEEPER, long_name, channel_id=TABLE + 1000 + n, guild_id=GUILD).id
            text = play.text_of(self.keeper_cmd("rules", play.it(KEEPER, TABLE), campaign=str(cid), **options))
            with self.subTest(options=label):
                self.assertIn(long_name, text)
                self.assertLessEqual(len(text), 2000)
                self.assertTrue(text.endswith("可用 `/keeper rules luck_spending:False` 关闭。"), text[-200:])
                self.assertEqual(text.count("Luck spending on rolls is now **on**"), 1)

    # --- lane Tk2, Z7: tests the review showed missing ---------------------------------------------------------------
    def test_z7_the_declare_list_reads_a_raw_difficulty(self):
        self.table()
        cb = self.bot.tree.get_command("check")._params["declare"].autocomplete
        keeper = [("Scary: the Keeper picks the effect (before the roll)", "scary:intimidate")]
        both = [("Scary: the roll one difficulty level easier", "scary:intimidate:easier"),
                ("Scary: a bonus die", "scary:intimidate:bonus_die")]
        for raw, channel, want in (("hard", TABLE, keeper), ("Hard", TABLE, keeper), ("extreme", TABLE, keeper),
                                   ("hard", LOUNGE, both), ("regular", TABLE, [("Scary: a bonus die",
                                                                                "scary:intimidate:bonus_die")])):
            i = play.it(ALICE, channel)
            i.namespace.target_or_skill = "intimidate"
            i.namespace.difficulty = raw                    # as Discord passes a choice option: its raw value
            with self.subTest(raw=raw, channel=channel):
                self.assertEqual([(c.name, c.value) for c in self.arun(cb(i, ""))], want)

    def test_z7_roll_with_an_effect_no_longer_possible_is_refused(self):
        import dataclasses
        from apps.discord_bot.roll_views import CheckArgs, run_check
        from cocbot.characters.service import CharacterError
        self.table()
        # (stored options, effect carried, refusal): one effect possible and the other carried; both possible (the
        # Keeper settles) and an effect the part does not have carried
        for args, effect, code in ((CheckArgs("intimidate", 0, "regular", declare="scary"), "easier", "rt_impossible"),
                                   (CheckArgs("intimidate", 5, "hard", declare="scary"), "bonus_die", "rt_impossible"),
                                   (CheckArgs("intimidate", 0, "hard", declare="scary"), "drop_penalty", "rt_choose")):
            before = self.everything()
            with self.subTest(effect=effect):
                with self.assertRaises(CharacterError) as e:
                    run_check(self.db, ALICE, GUILD, TABLE, args, "en", 4242, declare=f"scary:intimidate:{effect}",
                              keeper_picked=True)
                self.assertEqual(e.exception.args[0].code, code)
                self.assertEqual(self.everything(), before)
        # through the request: the stored options made Regular after the pick of easier (as if the roll changed)
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        view.args = dataclasses.replace(view.args, difficulty="regular")
        before = self.everything()
        p = self.press(view.roll_with_button, ALICE, dice=(5, 2))
        self.assertIn("Scary cannot give the roll one difficulty level easier", self.ephemeral(p))
        self.assertEqual(self.everything(), before)
        self.assertFalse(view.closed)

    # --- lane Tk3, Y1: one request, one roll, whatever fails -----------------------------------------------------------
    FAILED = ("⚠️ Something failed during the roll, and the roll may have been recorded: look at `/rolls`, and start a "
              "new `/check` if needed. This request is closed.")

    def test_y1_a_roll_press_that_fails_closes_the_request(self):
        """A failure planted after the roll's commit (the roll stored, then an error, as review B's held database gave
        at the first read after the commit): one roll, the roller told, the retry refused as closed. A failure planted
        in the plan, before anything is written: closed, nothing stored."""
        import sqlite3
        from unittest import mock
        from cocbot.pulp.roll_talents import RollTalentService
        real = RollTalentService.check

        def after_commit(svc, *a, **k):
            real(svc, *a, **k)
            raise sqlite3.OperationalError("database is locked")

        def in_the_plan(*a, **k):
            raise sqlite3.OperationalError("database is locked")
        walked = 0
        for where, planted, rolls in (("after the commit", (RollTalentService, "check", after_commit), [(56,)]),
                                      ("in the plan", ("cocbot.campaigns.checks.plan_check", in_the_plan), [])):
            for first in ("with", "without"):
                for retry in ("with", "without", "cancel"):
                    if walked:
                        self.tearDown()
                        self.setUp()
                    self.table()
                    _, _, view = self.request()
                    self.press(view.pick_buttons["easier"], KEEPER)
                    buttons = {"with": view.roll_with_button, "without": view.roll_without_button,
                               "cancel": view.cancel_button}
                    before = self.everything()
                    patch = mock.patch.object(*planted) if len(planted) == 3 else mock.patch(*planted)
                    with patch, self.assertLogs("apps.discord_bot.roll_views", "ERROR"):
                        p = self.press(buttons[first], ALICE, dice=(6, 5))      # 56
                    with self.subTest(where=where, first=first, retry=retry):
                        self.assertEqual(self.ephemeral(p), self.FAILED)
                        self.assertEqual(p.edits, [])
                        self.assertEqual((view.closed, view.is_finished()), (True, True))
                        r = self.press(buttons[retry], ALICE, dice=(5, 2))
                        self.assertEqual(self.ephemeral(r), "⚠️ This request is closed.")
                        self.assertEqual(r.edits, [])
                        self.assertEqual(self.q("SELECT natural FROM rolls"), rolls)
                        if not rolls:
                            self.assertEqual(self.everything(), before)
                    walked += 1
        self.assertEqual(walked, 12)

    # --- lane Tk3, Y2: a press is acknowledged at once -----------------------------------------------------------------
    def test_y2_a_press_waiting_its_turn_was_acknowledged_before_it_waited(self):
        """The first press's answer held past the second press's deadline for a first response (the fake refuses any
        first response after it)."""
        self.table()
        # a roll press behind a pick change: rolled once, its result shown
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        landed, k, a = self._overlap((view.pick_buttons["bonus_die"], KEEPER), (view.roll_without_button, ALICE),
                                     dice=(5, 2), past_deadline=True)
        self.assertEqual(a.response.calls, [("defer", (), {})])
        self.assertEqual(self.q("SELECT bonus_penalty, difficulty, natural FROM rolls"), [(0, "hard", 25)])
        self.assertEqual([who for who, _ in landed], [KEEPER, ALICE])
        self.assertIsNone(landed[-1][1]["content"])
        self.assertIn("`25`", landed[-1][1]["embed"].description)
        self.assertEqual(a.followup.calls, [])
        # refused presses behind a held answer: told so, nothing rolled
        for first, second, told in (
                (("pick_buttons", "bonus_die", KEEPER), ("roll_with_button", None, ALICE),
                 "⚠️ The Keeper's pick changed before your roll: nothing was rolled. The request shows the current pick."),
                (("roll_with_button", None, ALICE), ("pick_buttons", "bonus_die", KEEPER), "⚠️ This request is closed.")):
            _, _, view = self.request()
            self.press(view.pick_buttons["easier"], KEEPER)
            rolls = self.q("SELECT COUNT(*) FROM rolls")[0][0]
            b1, b2 = ((getattr(view, n)[e] if e else getattr(view, n)) for n, e, _ in (first, second))
            landed, p1, p2 = self._overlap((b1, first[2]), (b2, second[2]), dice=(5, 2), past_deadline=True)
            with self.subTest(second=second[0]):
                self.assertEqual(self.ephemeral(p2), told)
                self.assertEqual(p2.edits, [])
                self.assertEqual([who for who, _ in landed], [first[2]])
                self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], rolls + (first[2] == ALICE))

    # --- lane Tk3, Y3: small rules ---------------------------------------------------------------------------------------
    def test_y3_the_window_counts_from_when_the_message_was_sent(self):
        from unittest import mock
        from tests.test_discord_layer import FakeResponse as Plain
        clock = [1000.0]

        class Slow(Plain):
            async def send_message(self, *a, **k):
                clock[0] += 2.0                             # the request takes two seconds to post
                await super().send_message(*a, **k)
        self.table()
        with mock.patch("apps.discord_bot.roll_views.monotonic", lambda: clock[0]), \
                mock.patch.object(play, "FakeResponse", Slow):
            _, _, view = self.request()
            clock[0] = 1002.0 + 29 * 60 + 59                    # 29:59 after it was sent, 30:01 after it was built
            p = self.press(view.roll_without_button, ALICE, dice=(5, 2))
        self.assertEqual(self.shown(p)[0], "edit_original_response")
        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)

    REDRAW_FAILED = ("⚠️ The request could not be updated, so it is closed: nothing was rolled. Start a new `/check` if "
                     "needed.")

    def test_y3_a_pick_whose_edit_did_not_land_is_not_the_pick(self):
        """Lane Tk5, R2 and R3 (this replaces lane Tk4's restore of the old buttons): the pick is not installed, the
        request is closed, the presser told, and the table's "Roll with it" rolls nothing."""
        import discord
        self.table()
        _, _, view = self.request()
        self.press(view.pick_buttons["easier"], KEEPER)
        shown = view.roll_with_button
        before = self.everything()
        p = _it(KEEPER, TABLE)

        async def fails(*a, **k):
            from types import SimpleNamespace
            raise discord.NotFound(SimpleNamespace(status=404, reason="Not Found"), {"code": 10015})
        p.edit_original_response = fails
        with self.assertLogs("apps.discord_bot.roll_views", "ERROR"):
            self.arun(view.pick_buttons["bonus_die"].callback(p))
        self.assertEqual(self.ephemeral(p), self.REDRAW_FAILED)
        self.assertEqual((view.pick, view.closed, view.is_finished()), ("easier", True, True))
        r = self.press(shown, ALICE, dice=(5, 2))                      # the table's screen: easier
        self.assertEqual(self.ephemeral(r), "⚠️ This request is closed.")
        self.assertEqual(r.edits, [])
        self.assertEqual(self.everything(), before)

    def test_y3_a_pick_where_the_channel_left_the_campaign_closes_the_request(self):
        walked = 0
        for name, change in (("channel unlinked", self._unlink), ("relinked to another campaign", self._relink),
                             ("campaign archived", self._archive)):
            if walked:
                self.tearDown()
                self.setUp()
            self.table()
            _, _, view = self.request()
            self.press(view.pick_buttons["easier"], KEEPER)
            change()
            before = (self.everything(), self.state())
            p = self.press(view.pick_buttons["bonus_die"], KEEPER)
            with self.subTest(case=name):
                kind, _, k = self.shown(p)
                self.assertEqual((k["content"], k["embed"], k["view"]), (self.GONE, None, None))
                self.assertEqual(p.followup.calls, [((self.WHY_CAMPAIGN,), {"ephemeral": True})])
                self.assertEqual((view.closed, view.is_finished()), (True, True))
                self.assertEqual((self.everything(), self.state()), before)
                for b, uid in ((view.roll_with_button, ALICE), (view.roll_without_button, ALICE)):
                    self.assertEqual(self.ephemeral(self.press(b, uid, dice=(5, 2))), "⚠️ This request is closed.")
                self.assertEqual(self.everything(), before[0])
            walked += 1
        self.assertEqual(walked, 3)

    # --- lane Tk3, Y4: tests the review showed missing ---------------------------------------------------------------
    def test_y4_roll_without_the_talent_whoever_picked_and_whatever_became_of_them(self):
        from cocbot.campaigns.service import CampaignService

        def demote():
            with self.conn() as c:
                CampaignService(c).set_assistant(KEEPER, self.cid, CAROL, False)
        walked = 0
        for case, picker, after in (("no pick", None, None), ("the Keeper picked", KEEPER, None),
                                    ("the assistant picked", CAROL, None),
                                    ("the assistant picked and was demoted", CAROL, demote)):
            if walked:
                self.tearDown()
                self.setUp()
            self.table()
            _, _, view = self.request()
            if picker:
                self.press(view.pick_buttons["bonus_die"], picker)
            if after:
                after()
            p = self.press(view.roll_without_button, ALICE, dice=(5, 2))
            with self.subTest(case=case):
                kind, _, k = self.shown(p)
                self.assertIn("`25`", k["embed"].description)
                self.assertEqual(p.followup.calls, [])
                self.assertEqual(self.q("SELECT bonus_penalty, difficulty, natural FROM rolls"), [(0, "hard", 25)])
                self.assertEqual(self.q("SELECT COUNT(*) FROM roll_talents"), [(0,)])
                self.assertTrue(view.closed)
            walked += 1
        self.assertEqual(walked, 4)

    def test_y4_the_window_refuses_at_exactly_thirty_minutes_and_accepts_just_before(self):
        from unittest import mock
        ended = ("⚠️ This request has ended: it lasts 30 minutes from when it was posted. Nothing was rolled; a new "
                 "`/check` starts afresh.")
        clock = [1000.0]
        self.table()
        with mock.patch("apps.discord_bot.roll_views.monotonic", lambda: clock[0]):
            _, _, view = self.request()                             # posted at 1000.0
            clock[0] = 1000.0 + 1799.75                             # a quarter second before the end
            p = self.press(view.roll_without_button, ALICE, dice=(5, 2))
            self.assertEqual(self.shown(p)[0], "edit_original_response")
            self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 1)
            clock[0] = 5000.0
            _, _, view = self.request()                             # posted at 5000.0
            clock[0] = 5000.0 + 1800.0                              # exactly 30 minutes
            before = self.everything()
            p = self.press(view.roll_without_button, ALICE, dice=(5, 2))
            self.assertEqual(self.ephemeral(p), ended)
            self.assertEqual(self.everything(), before)


    # --- lane Tk4, Q3: the order of presses by construction, and the checks that cover the class -------------------------
    REQUEST_ID = 777000000000000001             # the /check of every request below (each run starts from the same file)
    DICE = (5, 2, 7, 6, 1, 4, 3, 8, 9, 5, 2, 7)
    # (b) the press kinds: the button on the screen and who presses it
    KINDS = {"a Keeper's first pick": ("pick easier", KEEPER),
             "a change of pick": ("pick bonus_die", CAROL),
             "Roll with it (current screen)": ("with", ALICE),
             "Roll with it (screen showing the previous pick)": ("with previous", ALICE),
             "Roll without": ("without", ALICE),
             "Cancel": ("cancel", ALICE),
             "a bystander's refused press": ("without", BOB),
             "another campaign's Keeper's refused press": ("pick bonus_die", DAVE)}
    # the screen each pair starts from: no pick yet when a first pick is in the pair (there is no "Roll with it" then),
    # else the Keeper picked a bonus die and then changed it to easier (the previous screen's "Roll with it" carries a
    # bonus die)
    ON_SCREEN = {"none": ("a Keeper's first pick", "a change of pick", "Roll without", "Cancel",
                          "a bystander's refused press", "another campaign's Keeper's refused press"),
                 "changed": ("a change of pick", "Roll with it (current screen)",
                             "Roll with it (screen showing the previous pick)", "Roll without", "Cancel",
                             "a bystander's refused press", "another campaign's Keeper's refused press"),
                 # lane Tk5, C2: the screens that reach the other waiting points: the campaign gone (a pick or a roll
                 # press closes it: edit + follow-up), the picker withdrawn ("Roll with it" clears the pick: edit +
                 # follow-up), a roll press that fails after the commit (the /rolls warning, a follow-up)
                 "unlinked": ("a change of pick", "Roll without"),
                 "withdrawn": ("Roll with it (current screen)", "Roll without"),
                 "after commit": ("Roll with it (current screen)", "Roll without")}
    # authored: per visibility, the waiting points of the first press of a pair (it runs first in either order):
    # ack + edit, ack + followup (refusals). Lane Kv: "private" is a campaign whose stored rule says private, read as
    # public, so both visibilities count alike (the private roll's third point, its follow-up, is gone). "changed":
    # 7 seconds x 7 kinds x 2 points x 2 = 196; "none": a first pick first (2 points x 6 seconds x 2) = 24, a first pick
    # second (5 x 2 points x 2) = 20. 196 + 24 + 20 = 240.
    # Lane Tk5: "unlinked": 4 pairs x 3 points (ack, edit, followup) x 2 = 24; "withdrawn": "Roll with it" first 2 pairs
    # x 3 points x 2 = 12, "Roll without" first 2 pairs x 2 points x 2 = 8; "after commit": 4 pairs x 2 points
    # (ack, the warning) x 2 = 16. 240 + 24 + 20 + 16 = 300 (317 before lane Kv).
    MATRIX_CELLS = 300
    # lane Tk5, C2: the waiting points of the census the matrix holds (every one labelled ack, edit or followup)
    HELD_KINDS = ("ack", "edit", "followup")

    def _snapshots(self):
        self.table()
        with open(self.db, "rb") as fh:
            snaps = {"public": fh.read()}
        self.rule(roll_visibility="private")
        with open(self.db, "rb") as fh:
            snaps["private"] = fh.read()
        self._snaps = snaps

    def _screen(self, setup, vis):
        """A request on its first screen, from the same database file every time; then the presses ``setup`` names.
        Returns (view, the buttons on the screen by name, the board of messages as they landed)."""
        import dataclasses
        from cocbot.rolls.rules import LUCK_WINDOW_SECONDS
        self.drop_reader()                      # lane Q2: the file is replaced; the next read opens it afresh
        with open(self.db, "wb") as fh:
            fh.write(self._snaps[vis])
        i = play.it(ALICE, TABLE, interaction_id=self.REQUEST_ID)
        self.arun(self.bot.tree.get_command("check").callback(i, "intimidate", 0, play.choice("hard"), True, False,
                                                              "scary"))
        kind, args, k = i.response.calls[0]
        view = k["view"]
        board = [(None, _message({"content": args[0], "view": view}), list(view.children), True)]

        def by(effect, uid):
            self.arun(view.pick_buttons[effect].callback(_it(uid, TABLE, board=board)))
        previous = None
        if setup == "changed":
            by("bonus_die", KEEPER)
            previous = view.roll_with_button
            by("easier", KEEPER)
        elif setup == "withdrawn":
            from cocbot.campaigns.service import CampaignService
            by("bonus_die", CAROL)
            with self.conn() as c:
                CampaignService(c).set_assistant(KEEPER, self.cid, CAROL, False)
        elif setup != "none":
            by("easier", KEEPER)
        if setup == "unlinked":
            self._unlink()
        elif setup == "expired":
            view.posted_at -= LUCK_WINDOW_SECONDS
        elif setup == "impossible":                                     # a CharacterError, a stated refusal
            view.args = dataclasses.replace(view.args, difficulty="regular")
        elif setup == "unknown skill":                                  # a CheckTargetError, a stated refusal
            view.args = dataclasses.replace(view.args, target_or_skill="no such skill at all")
        buttons = {"pick easier": view.pick_buttons["easier"], "pick bonus_die": view.pick_buttons["bonus_die"],
                   "with": view.roll_with_button, "with previous": previous, "without": view.roll_without_button,
                   "cancel": view.cancel_button}
        return view, buttons, board

    def _rows(self, table):
        cols = [r[1] for r in self.q(f"PRAGMA table_info({table})") if not r[1].endswith("_at")]
        return self.q(f"SELECT {', '.join(cols)} FROM {table} ORDER BY rowid")

    @staticmethod
    def _told(p):
        return (tuple(kind for kind, _, _ in p.response.calls),
                tuple((a[0] if a else None, _embed(k.get("embed")), _buttons(k.get("view")), k.get("ephemeral"))
                      for a, k in p.followup.calls),
                tuple(p.seen))

    def _pair(self, setup, vis, first, second, hold=None):
        """Two presses dispatched in this order through the view's real callbacks: one after the other (``hold``
        None, the reference), or with the first press's waiting point ``hold`` held until the second press has gone as
        far as it can. Returns (the outcome, the first press)."""
        from contextlib import nullcontext
        view, buttons, board = self._screen(setup, vis)
        (n1, u1), (n2, u2) = self.KINDS[first], self.KINDS[second]
        p1, p2 = _it(u1, TABLE, board=board), _it(u2, TABLE, board=board)
        play.feed(*self.DICE)

        async def settle():
            for _ in range(30):
                await asyncio.sleep(0)

        async def run():
            if hold is None:
                out = []
                for b, p in ((buttons[n1], p1), (buttons[n2], p2)):
                    out.append(*(await asyncio.gather(b.callback(p), return_exceptions=True)))
                return out
            gate = asyncio.Event()
            p1.holds[hold] = gate
            t1 = asyncio.ensure_future(buttons[n1].callback(p1))
            await settle()
            t2 = asyncio.ensure_future(buttons[n2].callback(p2))
            await settle()
            gate.set()
            return await asyncio.gather(t1, t2, return_exceptions=True)
        with _after_commit() if setup == "after commit" else nullcontext():
            ran = self.arun(_limited(run()))
        errors = tuple(type(r).__name__ if isinstance(r, BaseException) else None for r in ran)
        outcome = {"rows": {t: self._rows(t) for t in ("rolls", "roll_talents", "campaign_events")},
                   "public message": board[-1][1], "told": (self._told(p1), self._told(p2)), "errors": errors,
                   "request": (view.pick, view.picked_by_id, view.closed, view.is_finished(), _buttons(view))}
        return outcome, p1

    def test_q3b_the_schedule_matrix(self):
        """Every ordered pair of press kinds, every waiting point of the first press held until the second has gone as
        far as it can, public and private: everything equals the same two presses one after the other."""
        self._snapshots()
        cells, held_at, lines = 0, set(), _census()
        for vis in ("public", "private"):
            for setup, kinds in self.ON_SCREEN.items():
                for first in kinds:
                    for second in kinds:
                        if setup == "none" and "a Keeper's first pick" not in (first, second):
                            continue
                        reference, p1 = self._pair(setup, vis, first, second)
                        points = list(dict.fromkeys(p1.points))
                        for point in points:
                            got, held = self._pair(setup, vis, first, second, hold=point)
                            with self.subTest(vis=vis, first=first, second=second, held=point):
                                self.assertEqual(held.reached, [point])
                                self.assertEqual(got, reference)
                            held_at.update(key for key, (a, b) in lines.items() for f, n in held.held_at
                                           if key[0] == f and a <= n <= b)
                            cells += 1
        self.assertEqual(cells, self.MATRIX_CELLS)
        # lane Tk5, C2 (review A, MAJOR 1): every census waiting point labelled ack, edit or followup was held
        want = {c[:3] for c in CENSUS if c[3] in self.HELD_KINDS}
        self.assertEqual(want - held_at, set())

    # (d) the failure census: for every waiting point of the census, the presses that reach it with a failure planted
    # there, each as (screen, visibility, presses, rolls written, request closed). A press is (button, presser);
    # "overlap": a Keeper's pick held at its acknowledgement while the roller's "Roll without" waits its turn.
    _PICK, _BYSTANDERS = [("pick bonus_die", KEEPER)], [("pick bonus_die", DAVE), ("without", BOB), ("cancel", BOB)]
    FAILURES = {
        ("_reply", "interaction.followup.send", 1): [("picked", "public", [p], 0, False) for p in _BYSTANDERS],
        ("_reply", "interaction.response.send_message", 1): [],    # not reached: every press is acknowledged first
        ("KeeperPickView._turn", "asyncio.wait", 1): [("overlap", "public", None, 0, False)],
        ("KeeperPickView._refuse", "_reply", 1): [("picked", "public", [p], 0, False) for p in _BYSTANDERS],
        # lane Tk5, R1 and R3: a request whose edit failed is closed (these four were open at lane Tk4)
        ("KeeperPickView._gone", "interaction.edit_original_response", 1): [
            ("unlinked", "public", _PICK, 0, True), ("unlinked", "public", [("without", ALICE)], 0, True)],
        ("KeeperPickView._gone", "interaction.followup.send", 1): [
            ("unlinked", "public", _PICK, 0, True), ("unlinked", "private", [("with", ALICE)], 0, True)],
        ("KeeperPickView._redraw", "interaction.edit_original_response", 1): [
            ("picked", "public", _PICK, 0, True), ("withdrawn", "public", [("with", ALICE)], 0, True)],
        # lane Tk5, R3: telling the presser that the redraw failed (its edit refused) fails too: closed all the same
        ("KeeperPickView._redraw", "self._failed", 1): [("redraw refused", "public", _PICK, 0, True)],
        ("KeeperPickView._failed", "interaction.followup.send", 1): [
            ("after commit", "public", [("without", ALICE)], 1, True),
            ("after commit", "private", [("with", ALICE)], 1, True)],
        ("KeeperPickView._pick.<locals>.cb", "interaction.response.defer", 1): [("picked", "public", _PICK, 0, False)],
        ("KeeperPickView._pick.<locals>.cb", "self._turn", 1): [("picked", "public", _PICK, 0, False)],
        ("KeeperPickView._pick.<locals>.cb", "self._refuse", 1): [("expired", "public", _PICK, 0, False)],
        ("KeeperPickView._pick.<locals>.cb", "self._refuse", 2): [
            ("picked", "public", [("pick bonus_die", DAVE)], 0, False)],
        ("KeeperPickView._pick.<locals>.cb", "self._gone", 1): [("unlinked", "public", _PICK, 0, False)],
        ("KeeperPickView._pick.<locals>.cb", "self._redraw", 1): [("picked", "private", _PICK, 0, False)],
        ("KeeperPickView._roll.<locals>.cb", "interaction.response.defer", 1): [
            ("picked", "public", [("with", ALICE)], 0, False), ("picked", "private", [("without", ALICE)], 0, False)],
        ("KeeperPickView._roll.<locals>.cb", "self._turn", 1): [
            ("picked", "public", [("with", ALICE)], 0, False), ("picked", "private", [("without", ALICE)], 0, False)],
        ("KeeperPickView._roll.<locals>.cb", "self._roll_body", 1): [
            ("picked", "public", [("with", ALICE)], 0, False), ("picked", "private", [("without", ALICE)], 0, False)],
        ("KeeperPickView._roll_body", "self._refuse", 1): [("picked", "public", [("with", BOB)], 0, False)],
        ("KeeperPickView._roll_body", "self._refuse", 2): [("expired", "public", [("without", ALICE)], 0, False)],
        ("KeeperPickView._roll_body", "self._refuse", 3): [("changed", "public", [("with previous", ALICE)], 0, False)],
        ("KeeperPickView._roll_body", "self._gone", 1): [("unlinked", "public", [("with", ALICE)], 0, False)],
        ("KeeperPickView._roll_body", "self._redraw", 1): [("withdrawn", "public", [("with", ALICE)], 0, False)],
        ("KeeperPickView._roll_body", "interaction.followup.send", 1): [
            ("withdrawn", "public", [("with", ALICE)], 0, False)],
        ("KeeperPickView._roll_body", "_reply", 1): [("unknown skill", "public", [("without", ALICE)], 0, False)],
        ("KeeperPickView._roll_body", "_reply", 2): [("impossible", "public", [("with", ALICE)], 0, False)],
        ("KeeperPickView._roll_body", "interaction.edit_original_response", 1): [
            ("picked", "public", [("with", ALICE)], 1, True), ("picked", "public", [("without", ALICE)], 1, True)],
        ("KeeperPickView._roll_body", "self._failed", 1): [
            ("after commit", "public", [("without", ALICE)], 1, True),
            ("after commit", "private", [("with", ALICE)], 1, True)],
        ("KeeperPickView._cancel", "interaction.response.defer", 1): [
            ("picked", "public", [("cancel", ALICE)], 0, False)],
        ("KeeperPickView._cancel", "self._turn", 1): [("picked", "public", [("cancel", ALICE)], 0, False)],
        ("KeeperPickView._cancel", "self._refuse", 1): [("picked", "public", [("cancel", BOB)], 0, False)],
        ("KeeperPickView._cancel", "self._refuse", 2): [("expired", "public", [("cancel", ALICE)], 0, False)],
        ("KeeperPickView._cancel", "interaction.edit_original_response", 1): [
            ("picked", "public", [("cancel", ALICE)], 0, True)],             # lane Tk5, R1: closed before its edit
    }
    FAILURE_CASES = 45          # authored: the scenarios listed above (lane Tk5: one more, for _redraw's warning; lane
                                # Kv: four fewer, the private result's edit and follow-up being gone)

    def test_q3d_the_failure_census(self):
        """A failure planted at every waiting point of the census. A roll press: at most one roll, and once a roll may be
        stored no press on the request rolls or cancels; a stated refusal leaves it open with nothing written. A pick
        or a cancel: nothing rolled; an open request answers the buttons on the message as the table last saw it, a
        closed one answers none (lane Tk5). Every request left open still rolls once afterwards: a failing press never
        blocks the line. Every wait has a time limit (lane Tk5, C4)."""
        import inspect
        from unittest import mock
        from apps.discord_bot import roll_views
        from apps.discord_bot.roll_views import KeeperPickView
        from cocbot.pulp.roll_talents import RollTalentService
        self.assertEqual(set(self.FAILURES), set(_census()))
        self._snapshots()
        lines = _census()
        real_check = RollTalentService.check

        def planting(owner, name):
            """The awaited callable ``owner.name``, failing when called from the planted waiting point."""
            real = inspect.getattr_static(owner, name)
            fn = real.__func__ if isinstance(real, staticmethod) else real

            def wrapper(*a, **k):
                _planted_here()
                return fn(*a, **k)
            return mock.patch.object(owner, name, staticmethod(wrapper) if isinstance(real, staticmethod) else wrapper)
        patches = [planting(KeeperPickView, n) for n in ("_turn", "_refuse", "_gone", "_redraw", "_failed",
                                                         "_roll_body")]
        patches += [planting(roll_views, "_reply"), planting(asyncio, "wait")]
        cases = 0
        for site, scenarios in self.FAILURES.items():
            for setup, vis, presses, rolls, closed in scenarios:
                view, buttons, board = self._screen("picked" if setup in ("overlap", "after commit") else setup, vis)
                before, before_rows = self.everything(), self.q("SELECT COUNT(*) FROM rolls")[0][0]
                play.feed(*self.DICE)
                _PLANT["at"], _PLANT["mode"], _PLANT["hits"] = (site[0],) + lines[site], "refused", []
                try:
                    with _after_commit() if setup == "after commit" \
                            else mock.patch.object(RollTalentService, "check", real_check):
                        for p in patches:
                            p.start()
                        try:
                            self.arun(_limited(self._planted_presses(setup, presses, buttons, board)))
                        finally:
                            for p in reversed(patches):
                                p.stop()
                finally:
                    _PLANT["at"] = None
                with self.subTest(site=site, setup=setup, vis=vis, presses=presses):
                    self.assertEqual(len(_PLANT["hits"]), 1, "the planted failure fired once")
                    self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], before_rows + rolls)
                    if not rolls:
                        self.assertEqual(self.everything(), before)
                    self.assertEqual(view.closed, closed)
                    if not rolls:                       # the buttons answered are the buttons on the message
                        answered = [] if view.is_finished() else list(view.children)
                        shown = [] if closed else board[-1][2]          # lane Tk5: a closed request answers none
                        self.assertEqual(len(answered), len(shown))
                        for a, s in zip(answered, shown):
                            self.assertIs(a, s)
                    after = self.everything()
                    if closed:                          # no press on it rolls or cancels
                        for name in ("with", "without", "cancel"):
                            if buttons[name] is None:
                                continue
                            p = _it(ALICE, TABLE)
                            self.arun(_limited(buttons[name].callback(p)))
                            self.assertEqual(self.ephemeral(p), "⚠️ This request is closed.")
                            self.assertEqual(self.everything(), after)
                    else:                               # the line is free: the request still rolls, once
                        p = _it(ALICE, TABLE)
                        play.feed(*self.DICE)
                        self.arun(_limited(view.roll_without_button.callback(p)))  # A MINOR 3: a leak fails
                        self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0],
                                         before_rows + (setup not in ("expired", "unknown skill", "unlinked")))
                cases += 1
        self.assertEqual(cases, self.FAILURE_CASES)

    async def _planted_presses(self, setup, presses, buttons, board):
        """The presses of one failure-census case, each failing press's exception kept from the test."""
        if setup == "overlap":
            gate = asyncio.Event()
            k, a = _it(KEEPER, TABLE, board=board), _it(ALICE, TABLE, board=board)
            k.holds["ack"] = gate
            t1 = asyncio.ensure_future(buttons["pick bonus_die"].callback(k))
            for _ in range(10):
                await asyncio.sleep(0)
            t2 = asyncio.ensure_future(buttons["without"].callback(a))
            for _ in range(10):
                await asyncio.sleep(0)
            gate.set()
            await asyncio.gather(t1, t2, return_exceptions=True)
            return
        for name, uid in presses:
            p = _it(uid, TABLE, board=board)
            if setup == "redraw refused":                                 # lane Tk5: the redraw's edit is refused
                p.fails["edit"] = "refused"
            await asyncio.gather(buttons[name].callback(p), return_exceptions=True)

    def test_q3a_the_fakes_model_waiting(self):
        """The acknowledgement is awaited and can be held; an edit or a follow-up before it completed fails, and so
        does a second first response."""
        async def run():
            p = _it(ALICE, TABLE)
            gate = asyncio.Event()
            p.holds["ack"] = gate
            ack = asyncio.ensure_future(p.response.defer())
            await asyncio.sleep(0)
            self.assertEqual((p.reached, p.response.is_done()), (["ack"], False))
            with self.assertRaises(AssertionError):
                await p.edit_original_response(content="x", embed=None, view=None)
            with self.assertRaises(AssertionError):
                await p.followup.send("x", ephemeral=True)
            with self.assertRaises(AssertionError):
                await p.response.send_message("x", ephemeral=True)      # one first response, even while on its way
            gate.set()
            await ack
            self.assertTrue(p.response.is_done())
            with self.assertRaises(AssertionError):
                await p.response.defer()
            await p.edit_original_response(content="x", embed=None, view=None)
            await p.followup.send("x", ephemeral=True)
            self.assertEqual((len(p.edits), len(p.followup.calls)), (1, 1))
            q = _it(ALICE, TABLE)
            gates = {point: asyncio.Event() for point in ("edit", "followup")}    # the other waiting points hold too
            q.holds.update(gates)
            await q.response.defer()
            e = asyncio.ensure_future(q.edit_original_response(content="y", embed=None, view=None))
            f = asyncio.ensure_future(q.followup.send("y", ephemeral=True))
            await asyncio.sleep(0)
            self.assertEqual((q.reached, q.edits, q.followup.calls), (["edit", "followup"], [], []))
            for gate in gates.values():
                gate.set()
            await asyncio.gather(e, f)
            self.assertEqual((len(q.edits), len(q.followup.calls)), (1, 1))
            self.assertEqual(q.holds, {})                              # each held once, then released
        self.arun(run())


    # --- lane Tk5: fail closed, under the fault model of the module's docstring ------------------------------------------
    CLOSED = "⚠️ This request is closed."
    NOT_ROLLER = "⚠️ Only the player who asked can roll or cancel this."
    WITHDRAWN = ("⚠️ Whoever picked the effect is no longer a Keeper of this campaign: the pick was cleared and nothing "
                 "was rolled. Wait for a Keeper to pick again.")
    CANCELLED = "Ada · User withdrew the request to use **Scary** on **Intimidate**. Nothing was rolled."
    RESULT = "a result (an embed)"

    @staticmethod
    def _said(p):
        """What a presser was told privately, in order: each follow-up's text, or RESULT for one carrying a roll."""
        for _, k in p.followup.calls:
            assert k.get("ephemeral"), k
        return tuple(KeeperPickTests.RESULT if k.get("embed") is not None else a[0] for a, k in p.followup.calls)

    def test_x1_the_fakes_fail_each_call_both_ways(self):
        """C1: each call to Discord fails "refused" (raises, nothing applied) or "applied" (it takes effect, then
        raises: an edit is on the board, its view not registered); a presser's record of an edit is a snapshot taken
        when it landed (review B, MINOR 1)."""
        import discord

        async def run():
            walked = 0
            for point in ("ack", "edit", "followup"):
                for how in ("refused", "applied"):
                    board = []
                    p = _it(ALICE, TABLE, board=board)
                    if point != "ack":
                        await p.response.defer()
                    view = discord.ui.View()
                    view.add_item(discord.ui.Button(label="one"))
                    call = {"ack": p.response.defer,
                            "edit": lambda: p.edit_original_response(content="x", embed=None, view=view),
                            "followup": lambda: p.followup.send("x", ephemeral=True)}[point]
                    p.fails[point] = how
                    with self.subTest(point=point, how=how):
                        with self.assertRaises(_Planted) as raised:
                            await call()
                        self.assertIs(type(raised.exception), _Lost if how == "applied" else _Planted)
                        self.assertEqual(p.failed, [(point, how)])
                        took = {"ack": p.response.is_done(), "edit": len(board), "followup": len(p.followup.calls)}
                        self.assertEqual(took[point], how == "applied")
                        if point == "edit" and how == "applied":
                            self.assertEqual([(m[0], r) for _, m, _, r in board], [("x", False)])
                        if point != "ack":                          # the next call goes through
                            await call()
                            if point == "edit":
                                self.assertEqual(board[-1][3], True)
                                shot = p.seen[-1]
                                view.clear_items()
                                view.add_item(discord.ui.Button(label="two"))
                                self.assertEqual(p.seen[-1], shot)  # not the live view
                                self.assertNotEqual(_message({"content": "x", "view": view}), shot)
                    walked += 1
            self.assertEqual(walked, 6)
        self.arun(_limited(run()))

    # C3: a failing middle press with a third press behind it (review B, MAJOR 3)
    MIDDLE_FAILS = ("its acknowledgement fails", "it fails while waiting its turn", "it is cancelled while waiting")
    THREE_CASES = 48            # authored: 8 kinds of middle press x 3 ways it fails x 2 visibilities

    def _three(self, vis, kind, mode, overlapped):
        """On the changed screen (easier): Alice's "Roll with it", a middle press of the kind that fails as `mode`
        says, then Alice's "Roll without". One after the other, or the first held at its acknowledgement while the
        middle press fails and the third is dispatched."""
        from contextlib import nullcontext
        from unittest import mock
        from apps.discord_bot.roll_views import KeeperPickView
        view, buttons, board = self._screen("changed", vis)
        name, uid = self.KINDS[kind]
        p, q, r = _it(ALICE, TABLE, board=board), _it(uid, TABLE, board=board), _it(ALICE, TABLE, board=board)
        play.feed(*self.DICE)
        real_wait, real_turn, tasks = asyncio.wait, KeeperPickView._turn, {}

        async def failing_wait(fs, *a, **k):            # the middle press's line fails while it waits
            if asyncio.current_task() is tasks.get("q"):
                await asyncio.sleep(0)
                raise _Planted("the line")
            return await real_wait(fs, *a, **k)

        async def failing_turn(before):                 # one after the other: its line fails as it is entered
            if asyncio.current_task() is tasks.get("q"):
                raise _Planted("the line")
            await real_turn(before)

        async def run():
            gate = asyncio.Event()
            if mode == self.MIDDLE_FAILS[0]:
                q.fails["ack"] = "refused"
            if overlapped:
                p.holds["ack"] = gate
            tasks["p"] = asyncio.ensure_future(buttons["with"].callback(p))
            await _settle()
            if not overlapped:
                await tasks["p"]
            if mode == self.MIDDLE_FAILS[2] and not overlapped:
                q.holds["ack"] = asyncio.Event()        # never set: it waits there until cancelled
            tasks["q"] = asyncio.ensure_future(buttons[name].callback(q))
            await _settle()
            if mode == self.MIDDLE_FAILS[2]:
                self.assertFalse(tasks["q"].done())
                tasks["q"].cancel()
            middle = await asyncio.gather(tasks["q"], return_exceptions=True)
            tasks["r"] = asyncio.ensure_future(buttons["without"].callback(r))
            await _settle()
            gate.set()
            await asyncio.gather(tasks["p"], tasks["r"])
            return type(middle[0]).__name__
        if mode != self.MIDDLE_FAILS[1]:
            planted = nullcontext()
        elif overlapped:
            planted = mock.patch.object(asyncio, "wait", failing_wait)
        else:
            planted = mock.patch.object(KeeperPickView, "_turn", staticmethod(failing_turn))
        with planted:
            middle = self.arun(_limited(run()))
        return {"rows": {t: self._rows(t) for t in ("rolls", "roll_talents", "campaign_events")},
                # the middle press: what it showed (an acknowledgement shows nothing: held in one run, made in the other)
                "messages": [m for _, m, *_ in board], "told": (self._told(p), self._told(q)[1:], self._told(r)),
                "middle": middle, "request": (view.pick, view.closed, view.is_finished())}

    def test_x3_a_failing_middle_press_with_a_third_behind_it(self):
        """Whatever the middle press and however it fails, the outcome equals the three presses one after the other:
        the first rolls with easier, the third is told the request is closed."""
        self._snapshots()
        cases = 0
        for vis in ("public", "private"):
            for mode in self.MIDDLE_FAILS:
                for kind in self.KINDS:
                    serial = self._three(vis, kind, mode, overlapped=False)
                    overlapped = self._three(vis, kind, mode, overlapped=True)
                    with self.subTest(vis=vis, mode=mode, kind=kind):
                        self.assertEqual(overlapped, serial)
                        self.assertEqual(len(serial["rows"]["rolls"]), 1)
                        self.assertEqual([r[-1] for r in self.q("SELECT effect FROM roll_talents")], ["easier"])
                        self.assertEqual(serial["told"][2][1][-1][0], self.CLOSED)
                        self.assertEqual(serial["middle"], "CancelledError" if mode == self.MIDDLE_FAILS[2]
                                         else "_Planted")
                    cases += 1
        self.assertEqual(cases, self.THREE_CASES)

    # C4: the fault census. Each case: (screen, visibility, the press (button, presser), how it fails, where), then
    # what must follow, authored: rolls written, closed, the installed pick, what the presser was told. "refused" and
    # "applied" are planted at a waiting point of the census (F2); "raise" is F3 (an exception in the roll press:
    # "plan" in the planning, "after commit" once the roll is stored, "embed" while drawing the result, "lang" at the
    # roll press's first read, "buttons" while a redraw builds its buttons); "cancelled" is F4 (the press's task
    # cancelled at that waiting point). Screens: "picked" (the Keeper picked easier), "unlinked" (then the channel left
    # the campaign), "withdrawn" (the assistant picked a bonus die, then was demoted), "after commit" (picked, and the
    # roll fails after its commit), "redraw refused" (picked, and the press's edit is refused).
    _ACK = {"pick": ("KeeperPickView._pick.<locals>.cb", "interaction.response.defer", 1),
            "roll": ("KeeperPickView._roll.<locals>.cb", "interaction.response.defer", 1),
            "cancel": ("KeeperPickView._cancel", "interaction.response.defer", 1)}
    _EDIT = {"gone": ("KeeperPickView._gone", "interaction.edit_original_response", 1),
             "redraw": ("KeeperPickView._redraw", "interaction.edit_original_response", 1),
             "result": ("KeeperPickView._roll_body", "interaction.edit_original_response", 1),
             "cancel": ("KeeperPickView._cancel", "interaction.edit_original_response", 1)}
    _FOLLOW = {"refusal": ("_reply", "interaction.followup.send", 1),
               "gone": ("KeeperPickView._gone", "interaction.followup.send", 1),
               "failed": ("KeeperPickView._failed", "interaction.followup.send", 1),
               "withdrawn": ("KeeperPickView._roll_body", "interaction.followup.send", 1)}
    _KP, _AW, _AWO, _AC = ("pick bonus_die", KEEPER), ("with", ALICE), ("without", ALICE), ("cancel", ALICE)

    def _fault_cases(self):
        F, R, W, WHY, NR = self.FAILED, self.REDRAW_FAILED, self.WITHDRAWN, self.WHY_CAMPAIGN, self.NOT_ROLLER
        A, E, FO = self._ACK, self._EDIT, self._FOLLOW
        both = [   # (screen, vis, press, where, rolls, closed, pick, told when refused, told when applied)
            ("picked", "public", self._KP, A["pick"], 0, False, "easier", (), ()),
            ("picked", "public", self._AW, A["roll"], 0, False, "easier", (), ()),
            ("picked", "public", self._AC, A["cancel"], 0, False, "easier", (), ()),
            ("unlinked", "public", self._KP, E["gone"], 0, True, "easier", (), ()),
            ("picked", "public", self._KP, E["redraw"], 0, True, "easier", (R,), (R,)),
            ("withdrawn", "public", self._AW, E["redraw"], 0, True, "bonus_die", (R,), (R,)),
            ("picked", "public", self._AW, E["result"], 1, True, "easier", (F,), (F,)),
            ("picked", "public", self._AWO, E["result"], 1, True, "easier", (F,), (F,)),
            ("picked", "public", self._AC, E["cancel"], 0, True, "easier", (), ()),
            ("picked", "public", ("without", BOB), FO["refusal"], 0, False, "easier", (), (NR,)),
            ("unlinked", "public", self._KP, FO["gone"], 0, True, "easier", (), (WHY,)),
            ("after commit", "public", self._AWO, FO["failed"], 1, True, "easier", (), (F,)),
            ("redraw refused", "public", self._KP, FO["failed"], 0, True, "easier", (), (R,)),
            ("withdrawn", "public", self._AW, FO["withdrawn"], 0, False, None, (), (W,))]
        cases = []
        for screen, vis, press, where, rolls, closed, pick, refused, applied in both:
            cases.append((screen, vis, press, "refused", where, rolls, closed, pick, refused))
            cases.append((screen, vis, press, "applied", where, rolls, closed, pick, applied))
        cases += [
            ("picked", "public", self._AW, "raise", "plan", 0, True, "easier", (F,)),
            ("picked", "private", self._AWO, "raise", "after commit", 1, True, "easier", (F,)),
            ("picked", "public", self._AW, "raise", "embed", 1, True, "easier", (F,)),
            ("picked", "public", self._AWO, "raise", "lang", 0, True, "easier", (F,)),
            ("picked", "public", self._KP, "raise", "buttons", 0, True, "easier", (R,)),
            ("picked", "public", self._AW, "cancelled", "ack", 0, False, "easier", ()),
            ("picked", "public", self._AW, "cancelled", "line", 0, False, "easier", ()),
            ("picked", "public", self._AW, "cancelled", "edit", 1, True, "easier", ()),
            ("withdrawn", "private", self._AW, "cancelled", "followup", 0, False, None, ()),   # lane Kv: was a private result
            ("picked", "public", self._KP, "cancelled", "edit", 0, True, "easier", ()),
            ("picked", "public", self._AC, "cancelled", "edit", 0, True, "easier", ()),
            ("unlinked", "public", self._AWO, "cancelled", "edit", 0, True, "easier", ())]
        # lane Kv, V8: a CharacterError (NotFound) from the roll service. After the commit (the read of the stored
        # roll): the roll is stored, so the request closes and the roller gets the /rolls warning, for both roll
        # buttons. Before it (the plan; the declared part's resolution): a stated refusal, nothing written, still open.
        NF = "⚠️ No such roll of yours."
        cases += [
            ("picked", "public", self._AW, "raise", "not found after commit", 1, True, "easier", (F,)),
            ("picked", "public", self._AWO, "raise", "not found after commit", 1, True, "easier", (F,)),
            ("picked", "public", self._AWO, "raise", "not found in the plan", 0, False, "easier", (NF,)),
            ("picked", "public", self._AW, "raise", "not found in resolve", 0, False, "easier", (NF,))]
        # lane Kv2, Z1: EVERY exception at that read after the commit, whatever its class, closes the request with one
        # roll and the /rolls warning: a CheckTargetError (which the view reads as a stated refusal), an SQLite error
        # and a plain RuntimeError, for both roll buttons (the NotFound above is the CharacterError case)
        cases += [
            ("picked", "public", self._AW, "raise", "target error after commit", 1, True, "easier", (F,)),
            ("picked", "public", self._AWO, "raise", "target error after commit", 1, True, "easier", (F,)),
            ("picked", "public", self._AW, "raise", "locked after commit", 1, True, "easier", (F,)),
            ("picked", "public", self._AWO, "raise", "locked after commit", 1, True, "easier", (F,)),
            ("picked", "public", self._AW, "raise", "runtime after commit", 1, True, "easier", (F,)),
            ("picked", "public", self._AWO, "raise", "runtime after commit", 1, True, "easier", (F,))]
        return cases
    FAULT_CASES = 50            # authored: 14 waiting points x 2 ways (28), 5 exceptions (F3), 7 cancellations (F4);
                                # lane Kv: the private result's two waiting points gone; V8: 2 pins and 2 controls
                                # (28 + 5 + 7 + 4 = 44); lane Kv2, Z1: 3 more classes x 2 buttons = 6 (44 + 6 = 50)
    # lane Kv2, Z1: the exception planted at the read of the stored roll once its transaction is committed, by `where`
    _AFTER_COMMIT_READ = ("not found after commit", "target error after commit", "locked after commit",
                          "runtime after commit")

    def _raising(self, where, target):
        """F3: the exception planted for `where`, raised only in the press's own task (`target`)."""
        import sqlite3
        from types import SimpleNamespace
        from unittest import mock
        import importlib
        button_module = importlib.import_module("discord.ui.button")    # discord.ui.button is also a function

        def fails(*a, **k):
            raise sqlite3.OperationalError("database is locked")
        if where == "plan":
            return mock.patch("cocbot.campaigns.checks.plan_check", fails)
        if where.startswith("not found") or where in self._AFTER_COMMIT_READ:     # lane Kv, V8; lane Kv2, Z1
            from cocbot.characters.check_target import CheckTargetError
            from cocbot.characters.service import NotFound
            from cocbot.i18n import Msg
            from cocbot.pulp.roll_talents import RollTalentService
            from cocbot.rolls.service import RollService

            def not_found(*a, **k):
                raise NotFound(Msg("roll_not_found"))
            if where == "not found in the plan":
                return mock.patch("cocbot.campaigns.checks.plan_check", not_found)
            if where == "not found in resolve":
                return mock.patch.object(RollTalentService, "resolve_declare", not_found)
            real_get, raised = RollService._get, []
            planted = {"not found after commit": lambda: NotFound(Msg("roll_not_found")),
                       "target error after commit": lambda: CheckTargetError("planted target error"),
                       "locked after commit": lambda: sqlite3.OperationalError("database is locked"),
                       "runtime after commit": lambda: RuntimeError("planted")}[where]

            def get(svc, roll_id):                  # the read of the stored roll, once the transaction is committed
                if not raised and not svc.conn.in_transaction and asyncio.current_task() is target[0]:
                    raised.append(roll_id)
                    raise planted()
                return real_get(svc, roll_id)
            return mock.patch.object(RollService, "_get", get)
        if where == "after commit":
            return _after_commit()
        if where == "embed":
            return mock.patch("apps.discord_bot.roll_views.roll_embed", fails)
        if where == "lang":
            return mock.patch("apps.discord_bot.roll_views._lang", fails)
        real = button_module.os.urandom

        def urandom(n):                                 # discord.py's button id, while the redraw builds its buttons
            if asyncio.current_task() is target[0]:
                raise OSError("planted: no button id")
            return real(n)
        return mock.patch.object(button_module, "os", SimpleNamespace(urandom=urandom))

    def test_x4_the_fault_census(self):
        """I1: a roll is made only by a roll press on an open request, and "Roll with it" rolls only the effect its
        button carried when that equals the installed pick. I2: once a request is closed, no press on it rolls, cancels
        or edits its message. I3: after any failed edit of the request's message, the request is closed. Each case's
        outcome is authored; then, closed: every button is refused as closed, with no edit and no row; open: the line
        is free and the request rolls once. Every wait has a time limit."""
        from contextlib import nullcontext
        self._snapshots()
        lines, cases, planted = _census(), 0, set()
        for screen, vis, (name, uid), how, where, rolls, closed, pick, told in self._fault_cases():
            setup = "picked" if screen in ("after commit", "redraw refused") else screen
            view, buttons, board = self._screen(setup, vis)
            before, before_rows = self.everything(), self.q("SELECT COUNT(*) FROM rolls")[0][0]
            p, target = _it(uid, TABLE, board=board), [None]
            if screen == "redraw refused":
                p.fails["edit"] = "refused"
            play.feed(*self.DICE)

            async def run():
                if how != "cancelled":
                    target[0] = asyncio.ensure_future(buttons[name].callback(p))
                    await asyncio.gather(target[0], return_exceptions=True)
                    return
                ahead = None
                if where == "line":                     # waiting its turn behind a press held at its acknowledgement
                    ahead, gate = _it(BOB, TABLE, board=board), asyncio.Event()
                    ahead.holds["ack"] = gate
                    first = asyncio.ensure_future(buttons["without"].callback(ahead))
                    await _settle()
                else:
                    p.holds[where] = asyncio.Event()
                task = asyncio.ensure_future(buttons[name].callback(p))
                await _settle()
                self.assertFalse(task.done())
                self.assertEqual(p.reached, [] if where == "line" else [where])
                task.cancel()
                if ahead is not None:
                    gate.set()
                    await asyncio.gather(first, return_exceptions=True)
                self.assertIsInstance((await asyncio.gather(task, return_exceptions=True))[0], asyncio.CancelledError)
            if how in ("refused", "applied"):
                _PLANT["at"], _PLANT["mode"], _PLANT["hits"] = (where[0],) + lines[where], how, []
                planted.add((how, where))
            context = self._raising(where, target) if how == "raise" else \
                _after_commit() if screen == "after commit" else nullcontext()
            try:
                with context:
                    self.arun(_limited(run()))
            finally:
                _PLANT["at"], _PLANT["mode"] = None, "refused"
            failed_edit = (how in ("refused", "applied") and where in self._EDIT.values()) or \
                (how == "cancelled" and where == "edit") or screen == "redraw refused" or where == "buttons"
            with self.subTest(screen=screen, vis=vis, press=(name, uid), how=how, where=where):
                if how in ("refused", "applied"):
                    self.assertEqual(len(_PLANT["hits"]), 1, "the planted failure fired once")
                self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], before_rows + rolls)
                if not rolls:
                    self.assertEqual(self.everything(), before)
                self.assertEqual((view.closed, view.is_finished(), view.pick), (closed, closed, pick))
                self.assertEqual(self._said(p), told)
                if failed_edit:                                                     # I3
                    self.assertTrue(view.closed)
                after, shown = self.everything(), len(board)
                if closed:                                                          # I2
                    for b, u in (("with", ALICE), ("without", ALICE), ("cancel", ALICE), ("pick bonus_die", KEEPER)):
                        r = _it(u, TABLE, board=board)
                        play.feed(*self.DICE)
                        self.arun(_limited(buttons[b].callback(r)))
                        self.assertEqual((self._said(r), r.edits), ((self.CLOSED,), []))
                    self.assertEqual((self.everything(), len(board)), (after, shown))
                else:                                                               # I1: the line is free
                    r = _it(ALICE, TABLE, board=board)
                    play.feed(*self.DICE)
                    self.arun(_limited(view.roll_without_button.callback(r)))
                    self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], before_rows + rolls + 1)
            cases += 1
        self.assertEqual(cases, self.FAULT_CASES)
        discord_points = {c[:3] for c in CENSUS if c[3] in self.HELD_KINDS}
        for how in ("refused", "applied"):                  # every call to Discord of the census, both ways
            self.assertEqual(discord_points - {w for h, w in planted if h == how}, set())

    # C5: the tests the confirmations showed missing
    def test_x5_a_private_roll_without_the_talent_never_shows_its_result_publicly(self):
        """Review B, MAJOR 4, as changed by lane Kv: under a stored private rule "Roll without the talent", picked or
        not, makes the request message the public result, as in a public campaign; nothing goes to the roller alone."""
        self._snapshots()
        walked = 0
        for setup in ("none", "picked"):
            view, buttons, board = self._screen(setup, "private")
            p = _it(ALICE, TABLE, board=board)
            play.feed(*self.DICE)
            self.arun(_limited(buttons["without"].callback(p)))
            with self.subTest(setup=setup):
                self.assertEqual(len(p.seen), 1)
                self.assertEqual(board[-1][1], p.seen[0])
                self.assertIsNone(p.seen[0][0])                                   # no line: the result itself
                self.assertIsNotNone(p.seen[0][1])
                self.assertEqual(self._said(p), ())
                self.assertEqual(self.q("SELECT COUNT(*) FROM roll_talents")[0][0], 0)
                self.assertEqual(self.last()[4], "public")
            walked += 1
        self.assertEqual(walked, 2)

    def _held_first(self, vis, first, second, fails=None):
        """On the "picked" screen (easier): `first` held at its acknowledgement, `second` dispatched and waiting its
        turn, then `first` released with its edit failing as `fails` says. Returns (view, board, p1, p2)."""
        view, buttons, board = self._screen("picked", vis)
        p1, p2 = _it(first[1], TABLE, board=board), _it(second[1], TABLE, board=board)
        p1.fails.update(fails or {})
        play.feed(*self.DICE)

        async def run():
            gate = asyncio.Event()
            p1.holds["ack"] = gate
            t1 = asyncio.ensure_future(buttons[first[0]].callback(p1))
            await _settle()
            t2 = asyncio.ensure_future(buttons[second[0]].callback(p2))
            await _settle()
            self.assertTrue(p2.response.is_done())
            self.assertFalse(t2.done())
            gate.set()
            await asyncio.gather(t1, t2, return_exceptions=True)
        self.arun(_limited(run()))
        return view, board, p1, p2

    def test_x5_a_cancel_shown_but_whose_edit_raised_with_a_roll_press_waiting(self):
        """Review B, MAJOR 2a: no roll, and nothing lands after the withdrawal line."""
        walked = 0
        self._snapshots()
        for vis in ("public", "private"):
            for roll in ("with", "without"):
                view, board, c, a = self._held_first(vis, ("cancel", ALICE), (roll, ALICE), {"edit": "applied"})
                with self.subTest(vis=vis, roll=roll):
                    self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 0)
                    self.assertEqual(board[-1][1], (self.CANCELLED, None, None))
                    self.assertEqual(c.failed, [("edit", "applied")])
                    self.assertEqual((self._said(a), a.edits), ((self.CLOSED,), []))
                    self.assertTrue(view.closed)
                walked += 1
        self.assertEqual(walked, 4)

    def test_x5_a_pick_shown_but_whose_edit_raised_with_the_old_roll_with_it_waiting(self):
        """Review B, MAJOR 2b: Carol's change to a bonus die lands on the message, its call raises; Alice's "Roll with
        it" from the easier screen waits: nothing is rolled, the request is closed and both are told."""
        walked = 0
        self._snapshots()
        for vis in ("public", "private"):
            view, board, c, a = self._held_first(vis, ("pick bonus_die", CAROL), ("with", ALICE), {"edit": "applied"})
            with self.subTest(vis=vis):
                self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 0)
                self.assertIn("Picked by User: **a bonus die**.", board[-1][1][0])
                self.assertEqual(board[-1][3], False)
                self.assertEqual((view.pick, view.closed), ("easier", True))
                self.assertEqual(self._said(c), (self.REDRAW_FAILED,))
                self.assertEqual((self._said(a), a.edits), ((self.CLOSED,), []))
            walked += 1
        self.assertEqual(walked, 2)

    def test_x5_a_redraw_whose_buttons_fail_to_build(self):
        """Review B, MAJOR 1, both sequences: a failure while the redraw builds its buttons (discord.py failing to make
        a button id) closes the request, so no roll is made with an effect whose display was not confirmed.
        "lost": Carol's change held at its acknowledgement, Alice's "Roll with it" (easier) waiting, Carol's buttons
        fail. "wrong": Ken's change to a bonus die held, Carol's change back to easier and Alice's "Roll with it"
        (easier) waiting; Ken's lands, Carol's buttons fail."""
        walked = 0
        self._snapshots()
        for vis in ("public", "private"):
            for sequence in ("lost", "wrong"):
                view, buttons, board = self._screen("picked", vis)
                k, c, a = (_it(u, TABLE, board=board) for u in (KEEPER, CAROL, ALICE))
                play.feed(*self.DICE)
                target = [None]

                async def run():
                    gate = asyncio.Event()
                    tasks = []
                    if sequence == "wrong":
                        k.holds["ack"] = gate
                        tasks.append(asyncio.ensure_future(buttons["pick bonus_die"].callback(k)))
                        await _settle()
                        target[0] = asyncio.ensure_future(buttons["pick easier"].callback(c))
                    else:
                        c.holds["ack"] = gate
                        target[0] = asyncio.ensure_future(buttons["pick bonus_die"].callback(c))
                    tasks.append(target[0])
                    await _settle()
                    tasks.append(asyncio.ensure_future(buttons["with"].callback(a)))
                    await _settle()
                    self.assertTrue(a.response.is_done())
                    gate.set()
                    await asyncio.gather(*tasks, return_exceptions=True)
                with self._raising("buttons", target):
                    self.arun(_limited(run()))
                with self.subTest(vis=vis, sequence=sequence):
                    self.assertEqual(self.q("SELECT COUNT(*) FROM rolls")[0][0], 0)
                    self.assertTrue(view.closed)
                    self.assertEqual(view.pick, "bonus_die" if sequence == "wrong" else "easier")
                    self.assertEqual(self._said(c), (self.REDRAW_FAILED,))
                    self.assertEqual((self._said(a), a.edits), ((self.CLOSED,), []))
                    # the board: the request, the Keeper's easier, and in "wrong" Ken's bonus die; nothing of Carol's
                    self.assertEqual(len(board), 3 if sequence == "wrong" else 2)
                    self.assertIn("**a bonus die**" if sequence == "wrong" else "**the roll one difficulty level easier**",
                                  board[-1][1][0])
                walked += 1
        self.assertEqual(walked, 4)

    def test_x6_each_press_takes_its_place_before_any_await_and_is_acknowledged_first(self):
        """C6 (review B, MINOR 2): in each press callback the statement taking the place in the line is its first
        statement, before any await, and the first await is the acknowledgement."""
        with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), _RV), encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        view = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "KeeperPickView")
        methods = {n.name: n for n in view.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
        callbacks = {"_cancel": methods["_cancel"]}
        for name in ("_pick", "_roll"):
            callbacks[name] = next(n for n in methods[name].body if isinstance(n, ast.AsyncFunctionDef))
        self.assertEqual(len(callbacks), 3)
        for name, fn in callbacks.items():
            with self.subTest(callback=name):
                first = fn.body[0]
                self.assertEqual(ast.unparse(first), "before, mine = self._join()")
                awaits = sorted(((n.lineno, n.col_offset), ast.unparse(n.value)) for n in ast.walk(fn)
                                if isinstance(n, ast.Await))
                self.assertLess((first.lineno, first.col_offset), awaits[0][0])
                self.assertFalse(any(isinstance(n, ast.Await) for n in ast.walk(first)))
                self.assertEqual(awaits[0][1], "interaction.response.defer()")


# --- lane Tk4, Q3(c): the waiting-point census --------------------------------------------------------------------------
# Every await in KeeperPickView and in the functions it calls from apps/discord_bot/roll_views.py (run_check, the one
# path of a roll, waits for nothing): (function, what is awaited, its number among those awaits in the function), and
# what it is for the schedule matrix: "ack", "edit" or "followup" (a waiting point the matrix holds), "line" (the
# press's turn), "inner" (the request's own coroutine, whose awaits are listed here too), "unreached" (not reached
# from a request: every press is acknowledged first). Authored at lane Tk4; a new await fails the census until it is
# listed here and in the failure census (KeeperPickTests.FAILURES).
CENSUS = [
    ("_reply", "interaction.followup.send", 1, "followup"),
    ("_reply", "interaction.response.send_message", 1, "unreached"),
    ("KeeperPickView._turn", "asyncio.wait", 1, "line"),
    ("KeeperPickView._refuse", "_reply", 1, "inner"),
    ("KeeperPickView._gone", "interaction.edit_original_response", 1, "edit"),
    ("KeeperPickView._gone", "interaction.followup.send", 1, "followup"),
    ("KeeperPickView._redraw", "interaction.edit_original_response", 1, "edit"),
    ("KeeperPickView._redraw", "self._failed", 1, "inner"),                    # lane Tk5, R3
    ("KeeperPickView._failed", "interaction.followup.send", 1, "followup"),
    ("KeeperPickView._pick.<locals>.cb", "interaction.response.defer", 1, "ack"),
    ("KeeperPickView._pick.<locals>.cb", "self._turn", 1, "line"),
    ("KeeperPickView._pick.<locals>.cb", "self._refuse", 1, "inner"),
    ("KeeperPickView._pick.<locals>.cb", "self._refuse", 2, "inner"),
    ("KeeperPickView._pick.<locals>.cb", "self._gone", 1, "inner"),
    ("KeeperPickView._pick.<locals>.cb", "self._redraw", 1, "inner"),
    ("KeeperPickView._roll.<locals>.cb", "interaction.response.defer", 1, "ack"),
    ("KeeperPickView._roll.<locals>.cb", "self._turn", 1, "line"),
    ("KeeperPickView._roll.<locals>.cb", "self._roll_body", 1, "inner"),
    ("KeeperPickView._roll_body", "self._refuse", 1, "inner"),
    ("KeeperPickView._roll_body", "self._refuse", 2, "inner"),
    ("KeeperPickView._roll_body", "self._refuse", 3, "inner"),
    ("KeeperPickView._roll_body", "self._gone", 1, "inner"),
    ("KeeperPickView._roll_body", "self._redraw", 1, "inner"),
    ("KeeperPickView._roll_body", "interaction.followup.send", 1, "followup"),
    ("KeeperPickView._roll_body", "_reply", 1, "inner"),
    ("KeeperPickView._roll_body", "_reply", 2, "inner"),
    ("KeeperPickView._roll_body", "interaction.edit_original_response", 1, "edit"),
    ("KeeperPickView._roll_body", "self._failed", 1, "inner"),
    ("KeeperPickView._cancel", "interaction.response.defer", 1, "ack"),
    ("KeeperPickView._cancel", "self._turn", 1, "line"),
    ("KeeperPickView._cancel", "self._refuse", 1, "inner"),
    ("KeeperPickView._cancel", "self._refuse", 2, "inner"),
    ("KeeperPickView._cancel", "interaction.edit_original_response", 1, "edit"),
]


def _census():
    """The awaits found in roll_views.py for KeeperPickView and the module functions it calls: {(function, what is
    awaited, number): (first line, last line)}. Raises if run_check waits for anything."""
    with open(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), _RV), encoding="utf-8") as fh:
        tree = ast.parse(fh.read())
    module = {n.name: n for n in tree.body if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef))}
    view = next(n for n in tree.body if isinstance(n, ast.ClassDef) and n.name == "KeeperPickView")
    found, numbers = {}, {}

    def walk(node, qual):
        for ch in ast.iter_child_nodes(node):
            if isinstance(ch, (ast.FunctionDef, ast.AsyncFunctionDef)):
                walk(ch, f"{qual}.{ch.name}.<locals>")
                continue
            if isinstance(ch, ast.Await):
                where = qual.removesuffix(".<locals>")
                what = ast.unparse(ch.value.func if isinstance(ch.value, ast.Call) else ch.value)
                numbers[(where, what)] = numbers.get((where, what), 0) + 1
                found[(where, what, numbers[(where, what)])] = (ch.lineno, ch.end_lineno)
            walk(ch, qual)
    for item in view.body:
        if isinstance(item, (ast.FunctionDef, ast.AsyncFunctionDef)):
            walk(item, f"KeeperPickView.{item.name}.<locals>")
    called = {n.id for n in ast.walk(view) if isinstance(n, ast.Name) and n.id in module}
    for name in sorted(called):
        walk(module[name], f"{name}.<locals>")
    assert "run_check" in called and not isinstance(module["run_check"], ast.AsyncFunctionDef)
    assert not any(isinstance(n, ast.Await) for n in ast.walk(module["run_check"]))
    return found


class WaitingPointCensusTests(unittest.TestCase):
    def test_q3c_every_waiting_point_is_listed(self):
        self.assertEqual(sorted(_census()), sorted(c[:3] for c in CENSUS))
        self.assertEqual(len(CENSUS), 33)          # lane Kv: 35 before, the private result's edit and follow-up gone
        self.assertLessEqual({c[3] for c in CENSUS}, {"ack", "edit", "followup", "line", "inner", "unreached"})


class RuleTests(unittest.TestCase):
    def test_i9_an_older_row_reads_keeper_player_stores_and_bad_values_are_refused(self):
        from cocbot.campaigns.rules import CampaignRules, RulesError, from_json, validate
        older = ('{"critical_max": 1, "fumble": "raw", "luck_spending": true, "roll_visibility": "public", '
                 '"ruleset": "pulp", "schema": 1}')
        self.assertEqual(from_json(older).talent_pick, "keeper")
        self.assertEqual(CampaignRules().to_json(),
                         '{"critical_max": 1, "fumble": "raw", "luck_spending": false, "roll_visibility": "public", '
                         '"schema": 1}')
        player = validate({"talent_pick": "player"})
        self.assertEqual(json.loads(player.to_json())["talent_pick"], "player")
        self.assertEqual(from_json(player.to_json()).talent_pick, "player")
        self.assertNotIn("talent_pick", json.loads(validate({"talent_pick": "keeper"}).to_json()))
        for bad in ("Keeper", "both", "", None, 1, True, ["keeper"]):
            with self.subTest(value=bad), self.assertRaises(RulesError) as e:
                validate({"talent_pick": bad})
            self.assertEqual(e.exception.args[0].code, "tk_rules_talent_pick")


class StringTests(unittest.TestCase):
    CODES = [c for c in CATALOG if c.startswith("tk_")]

    def test_i10_every_string_in_both_languages(self):
        # lane Tk's 20 (lane Kv removed tk_rolled_private: 19), lane Tk2's 8, lane Tk3's 1, lane Tk5's 1
        self.assertEqual(len(self.CODES), 29)
        for code in self.CODES:
            en, zh = CATALOG[code]
            with self.subTest(code=code):
                self.assertEqual(set(re.findall(r"{(\w+)}", en)), set(re.findall(r"{(\w+)}", zh)))
                self.assertIsNone(CJK.search(en))
                if code != "tk_rules_pulp":                     # "{pulp} · {pick}": no words of its own
                    self.assertRegex(zh, CJK)
                    self.assertNotEqual(en, zh)

    @unittest.skipUnless(HAVE_DISCORD, "discord.py not installed")
    def test_i10_the_request_and_its_buttons_fit_in_every_language(self):
        import asyncio
        from apps.discord_bot.roll_views import CheckArgs, KeeperPickView

        async def build(lang, pick):
            v = KeeperPickView(":memory:", roller=ALICE, display_name="User", hero="Ada", lang=lang, guild_id=GUILD,
                               channel_id=TABLE, request_id=1, campaign_id=1, investigator_id=1,
                               args=CheckArgs("handgun", 0, "extreme"),
                               talent_key="handy", part_id="repair", effects=("easier", "bonus_die"),
                               skill="Operate Heavy Machinery", typed="easier")
            v.pick, v.picked_by = pick, "Keeper"
            v._draw(pick)
            return v
        loop = asyncio.new_event_loop()
        try:
            for lang in ("en", "zh", "both"):
                for pick in (None, "easier", "bonus_die"):
                    v = loop.run_until_complete(build(lang, pick))
                    text = v.content()
                    with self.subTest(lang=lang, pick=pick):
                        self.assertLessEqual(len(text), 2000)
                        self.assertEqual(len(v.children), 4 if pick is None else 5)
                        for item in v.children:
                            self.assertLessEqual(len(item.label), 80)
                            self.assertFalse(item.label.endswith("…"), item.label)
                        for line in text.split("\n"):           # one language per line in bilingual mode
                            if lang == "both" and CJK.search(line):
                                for english in ("asks to use", "Waiting for", "Picked by", "the roll one difficulty",
                                                "is not used"):
                                    self.assertNotIn(english, line)
                            elif lang == "both":
                                self.assertIsNone(CJK.search(line), line)
                        if lang == "both":
                            self.assertEqual(len(text.split("\n")), 6)
                        if lang == "zh":
                            self.assertNotIn("asks to use", text)
                            self.assertNotIn("Extreme", text)
        finally:
            loop.close()

    def test_i10_one_line_per_refusal_and_answer_in_both(self):
        for code in ("tk_not_keeper", "tk_not_roller", "tk_closed", "tk_apply_before_roll", "tk_rules_talent_pick"):
            text = render(code, "both", talent="Scary", modes="keeper, player")
            with self.subTest(code=code):
                parts = text.split("\n") if "\n" in text else text.split(" / ")
                self.assertEqual(len(parts), 2)
                self.assertIsNone(CJK.search(parts[0]))
                self.assertRegex(parts[1], CJK)


if __name__ == "__main__":
    unittest.main()
