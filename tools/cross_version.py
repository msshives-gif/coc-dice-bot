"""Play across an upgrade within one database lineage, offline. See CONTRIBUTING.md.

Each worker imports the same replay driver in a fresh interpreter. Only SQLite
files and JSON cross the boundary. No Discord objects or callbacks survive.
"""
import argparse
import asyncio
from collections import Counter
from contextlib import closing
import datetime as dt
import inspect
import itertools
import json
from pathlib import Path
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import traceback
from types import SimpleNamespace
from unittest.mock import patch

from catalogue_same import read_aliases
from packages import DEFAULT, GAMES


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("old", type=Path)
    parser.add_argument("new", type=Path)
    parser.add_argument("--out", type=Path, help="write the full JSON transcript and state for each sequence")
    args = parser.parse_args()
    sys.stdout.reconfigure(errors="backslashreplace")    # a refusal's emoji on a console without it
    start = time.perf_counter()
    with tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        for mode, tree in (("make", args.old), ("restart", args.old), ("press", args.new)):
            subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--worker", mode, tmp],
                           cwd=tree, check=True)
        # Only the release with sections can originate this question. Carry that same database and
        # message through the rollback and back, whichever direction the other sequences are running.
        trees = [args.old, args.new]
        sections = [tree for tree in trees if (tree / "engine/discord/sections.py").is_file()]
        if len(sections) == 1:
            current, = sections
            previous, = [tree for tree in trees if tree != current]
            for mode, tree in (("pending-make", current), ("pending-rollback", previous), ("pending-press", current)):
                subprocess.run([sys.executable, "-B", str(Path(__file__).resolve()), "--worker", mode, tmp],
                               cwd=tree, check=True)
        results = json.loads((folder / "results.json").read_text(encoding="utf8"))
        for key in GAMES:
            script = f"tests/{key}_screens.py"
            fixture = Path(__file__).resolve().parents[1] / script
            if key == DEFAULT or not fixture.is_file() or not all((tree / script).is_file() for tree in trees):
                continue
            game_folder = folder / key
            game_folder.mkdir()
            for mode, tree in (("make", args.old), ("press", args.new)):
                subprocess.run([sys.executable, "-I", "-B", "-X", "utf8", str(fixture), "mixed",
                                str(tree.resolve()), str(game_folder), mode], check=True)
            results[f"{key.upper()} public offer edit"] = {"failures": []}
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf8")
    failures = 0
    for name, result in results.items():
        if result["failures"]:
            failures += 1
            for problem in result["failures"]:
                print(f"FAIL {name}  {problem}")
    for name, result in results.items():
        for note in result.get("notes", ()):
            print(f"NOTE {name}  {note}")
    print(f"{len(results)} sequences, {failures} failed, {time.perf_counter()-start:.2f} s")
    return int(bool(failures))


if __name__ == "__main__" and sys.argv[1:2] != ["--worker"]:
    sys.exit(main())

# Only in the worker. Replay isolates imports, disables dotenv and installs
# the clock before importing the checkout's fixtures or bot modules.
from replay import replay as D
import draft_addresses
announcer = D.bot_module("announcer")
if Path("engine/bootstrap.py").is_file():
    from engine.bootstrap import bootstrap
elif Path("cocbot/bootstrap.py").is_file():
    from cocbot.bootstrap import bootstrap
else:
    from cocbot.db.bootstrap import bootstrap  # earlier checkouts

P, E, K = D.P, D.E, D.K


# These controls can behave differently after an ordinary restart than in
# uninterrupted play. Compare the upgrade with a restart of the old bot.
RANDOM_POSTS = ("roll buttons", "ammunition", "choices", "free draw undone", "free draw removed",
                "free draw relinked", "free draw alone")


TABLE_POSTS = ("table mark", "table picked", "table apply", "table hit", "table return",
               "table battered", "table robbed", "table picked both", "table replaced")

CAMPAIGN_POSTS = ("campaign leave", "campaign remove", "campaign end", "join request", "deny request")


def sequences():
    yield from draft_addresses.sequences()
    for kind in CAMPAIGN_POSTS:
        yield kind, False, False
    for kind in TABLE_POSTS:
        yield kind, False, kind == "table robbed"
        if kind in ("table mark", "table picked"):
            yield kind, False, True
    for kind in RANDOM_POSTS:
        yield kind, False, False
    for kind in ("answer form", "fight picker", "fight search", "starter price", "opposed damage", "defence", "swap", "tie"):
        yield kind, False, False
    for kind in ("push", "tick", "luck", "price", "opposed", "comparison", "defender luck", "keeper pick", "concealed",
                 "single", "shots", "shooter luck", "wound", "healed", "killing", "sanity", "confirm reduction",
                 "reduce alone", "insanity", "already drawn", "party", "draft", "editor", "announcement"):
        if kind != "killing":  # HP at zero needs a Keeper ruling only in standard play.
            yield kind, False, False
        if kind not in ("keeper pick", "confirm reduction", "reduce alone", "already drawn"):
            yield kind, True, False
    yield "push", False, True
    for kind in SHEET_PAGES:
        yield kind, False, False
    yield "keeper sheet", True, True
    yield "weapon section", False, False
    yield "weapon entrance", False, False
    yield "waiting", False, False
    yield "history", False, False
    yield "history", True, False
    yield "help", False, False
    yield "damage", False, False
    yield "psychic cost", False, False
    yield "psychic resist", False, False


# A sheet page's tab: its old ID (screen:view:, screen:keeper_sheet:) or the shared sheet's (screen:jtab:) after a
# restart of the other release. It writes nothing; the press must show the page it names, or say why not.
SHEET_PAGES = ("sheet view", "public sheet", "keeper sheet")


class Message(D.Message):
    def __init__(self, game, private=False):
        super().__init__(game, private)
        self.channel = game.channel(game.ch)

    def record(self, kind, args, kw):
        # A content-only edit leaves the components in place.
        if "view" in kw:
            view = kw["view"]
            self.components = [D.discord.ActionRow(r) for r in view.to_components()] if view else []
        elif not hasattr(self, "components"):
            self.components = []
        self.game.messages[self.id] = self
        return super().record(kind, args, kw)

    def save(self):
        return dict(private=self.flags.ephemeral, content=self.content,
                    embeds=[e.to_dict() for e in self.embeds],
                    components=[row.to_dict() for row in self.components])

    @classmethod
    def load(cls, game, mid, data):
        m = cls(game, data["private"])
        m.id, m.content = int(mid), data["content"]
        m.embeds = [D.discord.Embed.from_dict(e) for e in data["embeds"]]
        m.components = [D.discord.ActionRow(r) for r in data["components"]]
        m.created_at = D.epoch - dt.timedelta(minutes=1)
        game.messages[m.id] = m
        return m


interaction = D.play.it


class Table(D.SheetGame):
    def __init__(self, bot, db, fixtures, standard, zh, log):
        self.messages = {}
        self.queued = {}
        self.log = log
        self.targets = {}
        self.forms = {}
        super().__init__(bot, db, fixtures, standard, zh, log.append)

    def channel(self, cid):
        async def send(*args, **kw):
            return Message(self).record("channel", args, kw)

        return SimpleNamespace(id=cid, get_partial_message=lambda mid: self.messages[int(mid)], send=send)

    async def click(self, button, key, who, value=None, feed=()):
        view, msg, item = button
        # A recovered Roll must be a component press for Cancel to return in place.
        code = D.bare_id(item.custom_id)
        if not (code.startswith(("jd:", "jbuild:", "c:editor:", "x:editor:"))
                or code.startswith("question:") and isinstance(item, D.discord.ui.Button)):
            return await super().click(button, key, who, value, feed)

        async def invoke(i):
            i.type = D.discord.InteractionType.component
            i.data = dict(custom_id=item.custom_id, component_type=item.type.value)
            if await view.interaction_check(i):
                await D.as_discord(item.callback, i)
        return await self.act(who, f"press {key}", invoke, feed, msg, message=msg.id, value=value)

    def interaction(self, user, channel, *args):
        i = interaction(user, channel, *args)
        i.channel = self.channel(channel)
        return i

    async def characters(self):
        await super().characters()
        self.bot.get_channel = self.channel

    def mark(self, posts, key, who=P):
        """Remember the actual button identity and actor before discarding the view."""
        if key == "form":
            item, msg = posts.form()
            self.forms[item.custom_id] = item.to_dict()
        else:
            _, msg, item = posts.get(key)
        self.targets[key] = (msg.id if msg else None, item.custom_id, who)
        return posts

    def state(self):
        ids = set(self.iid.values())
        ids.update(r[0] for r in self.db.execute("SELECT investigator_id FROM investigators WHERE owner_user_id=?",
                                               (str(self.uid(P)),)))
        return D.snapshot(self.db, ids, self.cid, sheets=True)


async def random_posts(g, kind):
    """Save real stamped controls, including the stored successors of random ones."""
    def mark(name, post, key, who=P):
        _, message, item = post.get(key)
        bare = D.bare_id(item.custom_id)
        if key == "push_button" and bare.startswith("jg:"):
            return  # covered by the dedicated Push sequence
        if (name in ("targets", "weapon offer") and bare != item.custom_id
                and re.fullmatch(r"weapon:(same|add):\d+:\d+", bare)):
            g.targets[name] = message.id, item.custom_id, who
            return
        if (name in ("pick", "list", "reload") and bare != item.custom_id
                and re.fullmatch(r"ja:[1-9]\d*:\d+\.(choose|entry|open)", bare)):
            g.targets[name] = message.id, item.custom_id, who
            return
        if name == "add" and re.fullmatch(r"jd:[1-9]\d*:talent", bare) and bare != item.custom_id:
            g.targets[name] = message.id, item.custom_id, who
            return
        if (name in ("talents", "choice") and bare != item.custom_id
                and re.fullmatch(r"screen:award:0:[1-9]\d*:" + ("" if name == "talents" else "fast_load")
                                 + r":[a-f0-9]{32}", bare)):
            g.targets[name] = message.id, item.custom_id, who
            return
        if name == "stray" and bare != item.custom_id and re.fullmatch(r"roll:[1-9]\d*:[a-f0-9]{32}", bare):
            g.targets[name] = message.id, item.custom_id, who
            return
        if key == "luck_button" and bare.startswith("jg:"):
            return  # exercised by the opener and price sequences
        if bare == item.custom_id or not re.fullmatch("[0-9a-f]{32}", bare):
            raise D.Missing(f"{name} lacks a stamped random id")
        g.targets[name] = message.id, item.custom_id, who

    if kind == "roll buttons":
        miss = await g.check("Spot Hidden", 75)
        mark("push", miss, "push_button")
        mark("retry luck", miss, "luck_button")
        mark("luck", await g.check("Spot Hidden", 41), "luck_button")
        mark("offers", await g.detail(), "luck_button")
        hit = await g.check("Handgun", 41, E, weapon=D.GUN)
        mark("hit luck", hit, "luck_button", E)
        mark("damage", hit, "damage_buttons.0", E)
        await g.cmd("adjust", hp="-3")
        heal = await g.check("First Aid", 30, E)
        mark("heal luck", heal, "luck_button", E)
        mark("heal", heal, "heal_button", E)
        mark("sanity", await g.check("SAN", 90), "sanity_button", K)
        await g.check("Spot Hidden", 41, E, opposed=True)
        mark("pick", await g.cmd("check", "Brawl"), "select")
        menu = await g.press(await g.cmd("check", "Brawl"), "select", value="list")
        mark("list", menu, "list_select")
    elif kind == "ammunition":
        from cocbot import weapon_list
        g.talent("insane_accuracy")
        shots = await g.cmd("check", "Handgun", weapon=D.GUN, shots=2, declare="insane_accuracy",
                            feed=(1, 2, 2, 9, 9, 9, 5, 5, 5, 5, 5, 5))
        mark("stray", shots, "stray_button")
        g.skill("Rifle/Shotgun", 60)
        add = D.SheetRestService(g.db).add_weapon
        gun = weapon_list.sheet_fields(weapon_list.get("g12_semi"), "pulp", "en")
        add(g.uid(P), g.iid[P], **gun)
        mark("targets", await g.cmd("check", "Rifle/Shotgun", shots=2, weapon=gun["name"]), "same_button")
        add(g.uid(P), g.iid[P], name="Empty", skill="Handgun", damage="1D10", ammo="0")
        mark("reload", await g.cmd("check", "Handgun", weapon="Empty"), "reload_button")
        mark("weapon offer", await g.check("Handgun", 41, weapon="list:revolver_45"), "yes_button")
    elif kind == "choices":
        g.talent("insane_understanding")
        g.talent("fast_load")
        talents = await g.cmd("pulp talents")
        mark("talents", talents, "pick")
        mark("understanding", talents, "used")
        mark("choice", await g.press(talents, "pick", value="fast_load"), 0)
        await D.initial(g, "zero")
        panel = await g.keep("party", "Spot Hidden")
        await g.press(panel, "pick", K, (g.iid[P], g.iid[E]))
        mark("confirm", await g.press(panel, "picked_button", K), "confirm_button", K)
    else:
        svc = D.CampaignService(g.db)
        if kind != "free draw alone":
            await g.cmd("adjust", san="-5")
            await g.check("INT", 30, extra=(4,))
            if kind == "free draw relinked":
                svc.remove_player(K, g.cid, g.uid(P))
                svc.unlink_channel(K, g.cid, g.ch)
            else:
                condition, = g.db.execute("SELECT condition_id FROM campaign_conditions WHERE investigator_id=? "
                                          "AND removed_at IS NULL", (g.iid[P],)).fetchone()
                svc.remove_condition(K, g.cid, condition)
                removal = g.db.execute("SELECT max(event_id) FROM campaign_events").fetchone()[0]
        draw = await g.cmd("pulp table", D.play.choice("insane_talents"), g.name[P], feed=(4,))
        mark("add", draw, "~Add")
        if kind == "free draw undone":
            svc.revert(K, g.cid, removal)
        elif kind == "free draw relinked":
            svc.link_channel(K, g.cid, g.ch)
            svc.invite(K, g.cid, g.uid(P))
            svc.join(g.uid(P), g.cid, g.iid[P])


def has_options():
    from engine.discord import attacks
    return getattr(attacks, "PREFIX", None) == "ja:"


def picked_result(line, mid, number, *, fight=False):
    """Require the actual public result on the first successful selection, before comparing transports."""
    from engine.discord import announcer
    # The working tree always owes the new transport. A separate older checkout
    # runs this same worker with its own Discord package.
    current = (Path.cwd().samefile(Path(__file__).resolve().parents[1])
               or "fallback_on_forbidden" in inspect.signature(announcer.announce).parameters)
    expected = "channel" if current else "followup"
    messages = line["messages"]
    if len(messages) < 2:
        return False
    edit, result = messages[:2]
    if not (edit["kind"] == "edit_message" and edit["private"] and edit["message"] == mid
            and not edit["controls"] and result["kind"] == expected and result["private"] is False):
        return False
    if fight:
        if len(messages) != 4:
            return False
        damage, original = messages[2:]
        text = result["content"] or ""
        return ("fights back and hits" in text and "Opposed roll #1 against roll #2" in text
                and "Erin" in text and "Ada" in text and any(
                    button.get("label") == "Tick Brawl (yours)" for button in result["controls"])
                and damage["kind"] == "followup" and damage["private"] is False
                and "Erin" in (damage["content"] or "") and any(
                    button.get("label") == "Roll damage: Unarmed" and not button["disabled"]
                    for button in damage["controls"])
                and original["kind"] == "edit" and original["private"] is False
                and any(card.get("footer", {}).get("text", "").endswith("Roll #1")
                        for card in original["embeds"]))
    cards = result["embeds"]
    return (len(cards) == 1 and "Brawl" in cards[0].get("title", "")
            and cards[0].get("footer", {}).get("text", "").endswith(f"Roll #{number}")
            and sum(m["private"] is False for m in messages) == 1)


def weapon_results(log):
    """Compare the public roll after closing a private weapon picker across delivery versions.
    Keep the exact transcripts, including the private Add prompt, in the report."""
    for row in log:
        messages = row["messages"]
        data = row.get("inputs", {})
        if (data.get("custom_id", "").startswith("ja:") and data["custom_id"].endswith((".choose", ".entry"))
                and len(messages) >= 2
                and messages[0]["kind"] == "edit_message" and messages[0]["private"]
                and messages[0]["message"] == data.get("message")
                and messages[1]["kind"] == "channel" and messages[1]["private"] is False
                and messages[1]["embeds"]):
            row = dict(row, messages=[messages[0], dict(messages[1], kind="followup"), *messages[2:]])
        yield row


def private_continuation(original, row):
    messages = row["messages"]
    return (row["post"] == original and len(messages) == 1
            and messages[0]["kind"] == "send_message" and messages[0]["private"])


def kept_public_post(saved, name, prior, current):
    """Across the cleanup change only the old executable strips a public row before the same answer."""
    from engine.discord import recovery
    kept, stripped = (current, prior) if hasattr(recovery, "clear_dead") else (prior, current)
    mid = saved["targets"][name][0]
    original = saved["messages"][str(mid)]
    if original["private"] or not private_continuation(original, kept) or kept["dice"]:
        return False
    answer, = kept["messages"]
    edit = dict(kind="edit_message", message=mid, private=False, content=original["content"],
                embeds=original["embeds"], controls=[])
    return stripped == dict(kept, post=dict(original, components=[]),
                            messages=[edit, dict(answer, kind="followup")])


def old_screen_transition(saved, name, prior, current):
    """The last live release predates both the language change and private-only cleanup.

    Reconstruct its exact transcript from the expected changes only. Even the followup's
    message number and the controls on the continuation must agree in both directions.
    """
    from cocbot.catalogue import CATALOG
    old, new = (prior, current) if "restart_roll_post" in CATALOG else (current, prior)
    if name not in ROLL_REPLIES or not new["messages"] or new["dice"]:
        return False
    earlier, now = ROLL_REPLIES[name]
    mid, cid, _ = saved["targets"][name]
    original = saved["messages"][str(mid)]
    answer = new["messages"][-1]
    if not answer["private"] or answer["content"] != now or answer["embeds"]:
        return False
    previous = dict(answer, content=earlier)
    clear = dict(kind="edit_message", message=mid, private=original["private"],
                 content=original["content"], embeds=original["embeds"], controls=[])
    if original["private"]:
        if name not in ("talents", "choice", "confirm") or answer["kind"] != "followup":
            return False
        status = {"disabled": True, "label": "Out of date. Continue below."}
        button = dict(status, type=2, style=2, custom_id=cid.removesuffix(D.bare_id(cid)) + "retired")
        if new["post"] != dict(original, components=[dict(type=1, components=[button])]):
            return False
        if new["messages"] != [dict(clear, controls=[dict(status, type="button")]), answer]:
            return False
    elif not private_continuation(original, new):
        return False
    elif name not in ("understanding", "sanity"):
        return old == dict(new, messages=[previous])
    return old == dict(new, post=dict(original, components=[]),
                       messages=[clear, dict(previous, kind="followup")])


_LEAD = draft_addresses.LEAD + "\n"
_KEEPER = "See **Waiting on you** in `/keeper panel` for open questions and roll numbers."
_HEAL = "Reopen your roll here with `/rolls roll:4`."
_PARTY = "Run `/keeper party` with the same check, select the same people and prompt them again."
_TALENT = "The player can reopen the question with `/pulp talents` for this investigator."
ROLL_REPLIES = {
    "heal": ("⚠️ " + _HEAL + "\nThe bot restarted. Keep the original result, don’t reroll.",
             "⚠️ " + _LEAD + "Keep the original result, don’t reroll.\n" + _HEAL),
    "sanity": ("Recovered after restart or timeout.\n" + _KEEPER, _LEAD + _KEEPER),
    "understanding": ("This button expired. " + _TALENT, _LEAD + _TALENT),
    "confirm": ("This warning expired. " + _PARTY, _LEAD + _PARTY),
    **{key: ("This press saved nothing.\n" + text, _LEAD + text) for key, text in (
        ("talents", "Choose or change a talent's choice…"),
        ("choice", "**Fast Load** needs a choice: pick the skill it is for."))},
    **{key: (f"This press saved nothing. Continue here for roll #{n}.",
             _LEAD + f"Continue here for roll #{n}. Ignore the old button still on the post.")
       for key, n in (("damage", 3), ("stray", 2))},
}


def changed_restart(kind, saved, name, prior, current):
    """Compare a known restart transition. Keep every other transcript field exact."""
    from apps.discord_bot.recovery import roll_controls
    modern = hasattr(roll_controls, "expired_action")
    old, new = (prior, current) if modern else (current, prior)
    mid, cid, _ = saved["targets"][name]
    original = saved["messages"][str(mid)]
    if old != dict(new, messages=old["messages"], post=old["post"]) or new["dice"]:
        return False
    if name in ("damage", "stray") and not original["private"] and private_continuation(original, current):
        from cocbot.catalogue import CATALOG
        earlier, later = (prior, current) if "restart_roll_post" in CATALOG else (current, prior)
        number = 2 if name == "stray" else 3
        text = ("This screen timed out or the bot restarted. Nothing was saved by this press.\n"
                f"Continue here for roll #{number}.")
        if private_continuation(original, earlier) and earlier["messages"][0]["content"] == text:
            answer = dict(earlier["messages"][0], content=text + " Ignore the old button still on the post.")
            return later == dict(earlier, messages=[answer])
    # Both versions must leave public posts alone, even with just one action.
    if not new["messages"] or len(new["messages"]) != len(old["messages"]):
        return False
    if new["post"] != old["post"] or new["messages"][:-1] != old["messages"][:-1]:
        return False
    reply = new["messages"][-1]
    if reply["kind"] != old["messages"][-1]["kind"] or not reply["private"] or reply["embeds"]:
        return False
    restarted = "The bot restarted, so this button no longer works."
    generic = ("⚠️ If this came from one of your recent checks, look in `/rolls`. "
               "Otherwise ask the Keeper to settle it.\n" + restarted)
    old_text = generic
    old_controls = []
    old_card = False
    buttons = reply["controls"]
    if name in ("stray", "damage"):
        number = 2 if name == "stray" else 3
        if name == "damage" or D.bare_id(cid).startswith("roll:"):
            old_text = (f"⚠️ Reopen your roll here with `/rolls roll:{number}`.\n"
                        "The bot restarted. Keep the original result, don’t reroll.")
        want = f"This press saved nothing. Continue here for roll #{number}."
        if buttons != [dict(type="button", disabled=False, label=new["action"][4:],
                            emoji="🎯" if name == "stray" else "💥")]:
            return False
    elif name in ("choice", "talents") and D.bare_id(cid).startswith("screen:award:"):
        old_text = ("Recovered the saved sheet. Use `/character edit investigator:1` to reopen it. "
                    "Repeat any unsaved changes.")
        old_controls = ["Characteristics", "Bio", "Skill", "Use /adjust here", "Make active",
                        "Pulp options", "Archive", "Backstory"]
        old_card = True
        want = "This press saved nothing.\n" + ("Choose or change a talent's choice…" if name == "talents"
                                              else "**Fast Load** needs a choice: pick the skill it is for.")
        if (len(buttons) != 1 or buttons[0]["disabled"] or buttons[0]["placeholder"] != new["action"][4:]
                or buttons[0]["options"][0]["value"] != ("fast_load" if name == "talents" else "bow")):
            return False
    else:
        if buttons:
            return False
        if name == "confirm":
            old_text = ("⚠️ " + restarted + "\nSee **Waiting on you** in `/keeper panel` for open questions and roll numbers.")
            want = ("This warning expired. Run `/keeper party` with the same check, "
                    "select the same people and prompt them again.")
        elif name == "understanding":
            want = "This button expired. The player can reopen the question with `/pulp talents` for this investigator."
        else:
            want = "⚠️ Use `/pulp talents` and pick the talent to make or change its choice."
    messages = old["messages"]
    if kind == "choices" and original["private"]:
        if len(messages) != 2 or old["post"] != dict(original, components=[]):
            return False
        edit, earlier = messages
        if (edit["kind"] != "edit_message" or edit["message"] != mid or edit["content"] != original["content"]
                or edit["private"] != original["private"] or edit["controls"] or earlier["kind"] != "followup"):
            return False
    else:
        if len(messages) != 1 or old["post"] != original or messages[0]["kind"] != "send_message":
            return False
        earlier, = messages
    return (earlier["private"] and earlier["content"] == old_text and reply["content"] == want
            and [b["label"] for b in earlier["controls"]] == old_controls
            and (len(earlier["embeds"]) == 1 and "Ada" in str(earlier["embeds"]) if old_card else not earlier["embeds"]))


RESTART_CHANGES = {"choices": ("choice", "talents", "understanding", "confirm"),
                   "ammunition": ("stray",), "roll buttons": ("damage",)}


async def check_random_posts(g, kind, recovery):
    from cocbot.catalogue import CATALOG
    from engine.discord import recovery as engine_recovery

    for name, (mid, cid, who) in recovery.saved["targets"].items():
        live_only = D.bare_id(cid).startswith("weapon:")
        before = effects(g.state()) if live_only or D.bare_id(cid).startswith("ja:") else None
        check_read = name in ROLL_REPLIES and kind in RESTART_CHANGES
        prior = effects(g.state()) if check_read else None
        page = await recovery.press(mid, cid, who)
        g.line["post"] = g.messages[mid].save()
        # Check this receiver even when both versions made the same mistake.
        if hasattr(engine_recovery, "clear_dead") and (kind == "choices" or check_read):
            original = recovery.saved["messages"][str(mid)]
            if not original["private"] and not private_continuation(original, g.line):
                recovery.problems.append(f"{name} must keep the public post and send one private answer")
            if check_read and "restart_roll_post" in CATALOG:
                answer = g.line["messages"][-1]
                if not answer.get("private") or answer.get("content") != ROLL_REPLIES[name][1]:
                    recovery.problems.append(f"{name} missing private restart instructions")
        if check_read and (g.line["dice"] or effects(g.state()) != prior):
            recovery.problems.append(f"{name} restart changed state or rolled dice")
        if kind == "roll buttons" and name in ("pick", "list") and has_options() and D.bare_id(cid).startswith("ja:"):
            number = 7 if name == "pick" else 8
            if not picked_result(g.line, mid, number):
                recovery.problems.append(f"{name} did not post the expected public roll #{number}")
        if before is not None and not has_options():
            messages = g.line["messages"]
            from engine.text.i18n import render
            if live_only:
                from apps.discord_bot.recovery import roll_controls
                original = recovery.saved["messages"][str(mid)]
                hint = render("b16b_dead_by_hand", g.lang)
                ended = render("dead_button_restarted", g.lang)
                lines = (ended, hint) if hasattr(roll_controls, "expired_action") else (hint, ended)
                answered = (len(messages) == 2 and [m["kind"] for m in messages] == ["edit_message", "followup"]
                            and all(m["private"] and not m["controls"] and not m["embeds"] for m in messages)
                            and messages[0]["message"] == mid and messages[0]["content"] == original["content"]
                            and messages[1]["content"] == "⚠️ " + "\n".join(lines)
                            and g.line["post"] == dict(original, components=[]))
            else:
                answered = (len(messages) == 1 and messages[0].get("private")
                            and messages[0].get("content") == render("control_newer", g.lang))
            if not answered or g.line["dice"] or effects(g.state()) != before:
                recovery.problems.append(f"{name} rollback did not explain the unavailable choice privately")
        if name == "add" and D.bare_id(cid).startswith("jd:"):
            newer = Path("cocbot/pulp/table_results.py").exists()
            if not newer:
                from engine.text.i18n import render
                messages = g.line["messages"]
                if (len(messages) != 1 or not messages[0]["private"]
                        or messages[0]["content"] != render("control_newer", "both" if kind.endswith("both") else g.lang)):
                    recovery.problems.append("unrecognized Add did not refuse privately")
            held = g.db.execute("SELECT count(*) FROM investigator_talents WHERE investigator_id=? "
                                "AND talent_key='insane_constitution'", (g.iid[P],)).fetchone()[0]
            if held != int(newer and kind != "free draw relinked"):
                recovery.problems.append(f"wrong award on stored Add: {held}")
        elif name == "add":
            if kind == "free draw undone":
                # Both recovered copies must draw on the same receipt.
                other = await recovery.press(mid, cid, who)
                await g.press(page, "~Add")
                await g.press(other, "~Add")
                await recovery.press(mid, cid, who)
            receipts = [tuple(r) for r in g.db.execute("SELECT status,answer FROM questions WHERE kind='san.add'")]
            held = g.db.execute("SELECT count(*) FROM investigator_talents WHERE investigator_id=? "
                                "AND talent_key='insane_constitution'", (g.iid[P],)).fetchone()[0]
            expected = [("answered", "insane_constitution")] if kind == "free draw undone" else []
            if receipts != expected or held != len(expected):
                recovery.problems.append(f"unexpected Add receipts {receipts}, held {held}")


async def prepare(g, kind):
    """Stop just before the decision. Return the live posts for the uninterrupted play."""
    if kind == "campaign leave":
        return g.mark(await g.cmd("campaign leave"), "confirm_button")
    if kind == "campaign remove":
        return g.mark(await g.keep("remove", SimpleNamespace(id=g.uid(P), bot=False)), "confirm_button", K)
    if kind == "campaign end":
        return g.mark(await g.keep("end"), "confirm_button", K)
    if kind in ("join request", "deny request"):
        await g.leave()
        await g.cmd("campaign join", g.name[P])
        request = await g.press(await g.keep("panel"), "requests", K, g.uid(P))
        assert isinstance(request.get(0)[0], D.bot_module("campaign_requests").RequestView)
        if kind == "join request":
            return g.mark(request, "~Approve", K)
        return g.mark(await g.press(request, 1, K), "confirm_button", K)
    if kind == "help":
        return g.mark(await g.cmd("help", who=K), "menu", K)
    if kind == "history":
        for _ in range(20):
            await g.cmd("adjust", luck="-1")
        await g.cmd("adjust", hp="-3")
        g.mark(await g.panel(True), "older_button", K)
        g.mark(await g.press(await g.panel(True), "older_button", K), "newer_button", K)
        g.mark(await g.panel(True), "~Back", K)
        g.mark(await g.panel(True), "~Refresh", K)
        g.mark(await g.press(await g.keep("panel"), "~Campaign history", K), "revert_select", K)
        for key in ("cancel_button", "confirm_button"):
            g.mark(await g.option(await g.panel(True), "revert_select", who=K), key, K)
        return
    if kind in TABLE_POSTS:
        if kind == "table battered":
            D.fixture_hp(g.db, 16, g.iid[P])
            g.db.commit()
            draw = await D.table(g, "battered")
            await g.cmd("adjust", hp="-4")
            await g.press(draw, "apply_button", K)
            assert await g.revert()
            return g.mark(g.last_revert, "apply_button", K)
        if kind == "table robbed":
            draw = await g.cmd("pulp table", D.play.choice("bout_summary"), g.name[P], who=K, feed=(2, 4))
            return g.mark(draw, "robbed_button")
        if kind == "table replaced":
            draw = await g.cmd("pulp table", D.play.choice("bout_summary"), g.name[P], who=K, feed=(1, 4))
            await g.cmd("pulp table", D.play.choice("bout_real_time"), g.name[P], who=K, feed=(1, 3))
            return g.mark(draw, "crisis_button")
        if kind == "table return":
            post = await g.cmd("pulp table", D.play.choice("bout_real_time"), g.name[P], who=K, feed=(1, 4))
            return g.mark(post, "return_button")
        if kind == "table mark":
            return g.mark(await D.table(g, "bout"), "condition_button", K)
        if kind.startswith("table picked"):
            if kind.endswith("both"):
                D.set_language(g.db, g.uid(K), "both")
            post = await g.cmd("pulp table", D.play.choice("bout_real_time"), g.name[P], who=K, feed=(9, 4))
            drawn = await g.press(post, "pick_button", K, feed=(1,))
            drawn.views = drawn.views[:1]
            return g.mark(drawn, 0, K)
        if kind == "table hit":
            g.talent("insane_constitution")
            hit = await g.press(await D.table(g, "casting"), "apply_button", K)
            return g.mark(hit, "take")
        return g.mark(await D.table(g, "casting"), "apply_button", K)
    if kind == "waiting":
        for _ in range(7):
            await g.press(await g.check("SAN", 45), "sanity_button", K)
        for name, post in (("roster", await g.keep("panel")), ("detail", await g.panel())):
            g.mark(post, "~Show items", K)
            g.targets[name] = g.targets.pop("~Show items")
        return
    if kind == "damage":
        return g.mark(await g.check("Handgun", 41, E, weapon=D.GUN), "damage_buttons.0", E)
    if kind in ("psychic cost", "psychic resist"):
        if kind == "psychic resist":
            g.talent("insane_constitution")
        await D.divination(g)
        power = await g.check("Divination", 30)
        bill = await g.press(power, "psychic_button", feed=(6,))
        if kind == "psychic resist":
            choice = await g.press(bill, "con_button")
            return g.mark(await g.press(choice, "take", feed=D.dice(60)), "luck_button")
        return g.mark(bill, "con_button")
    if kind == "tick":
        return g.mark(await g.check("Spot Hidden", 32), "tick_button")
    if kind == "price":
        menu = await g.press(await g.check("Spot Hidden", 75), "luck_button")
        return g.mark(menu, "option_buttons.0")
    if kind in ("push", "luck"):
        post = await g.check("Spot Hidden", 75)
        g.mark(post, "push_button")
        return g.mark(post, "luck_button")
    if kind == "starter price":
        post = await g.check("Spot Hidden", 75, opposed=True)
        return g.mark(await g.press(post, "luck_button"), "option_buttons.0")
    if kind == "opposed damage":
        return g.mark(await D.opposed(g, "Brawl", 34, "Dodge", 55, weapon="Club"), "damage_buttons.0")
    if kind == "tie":
        return g.mark(await D.opposed(g, "Brawl", 4, "Brawl", 5, weapon="Kitchen knife"), "luck_button", E)
    if kind in ("defence", "swap"):
        post = await D.opposed(g, "Brawl", 34, "45", 4, K, weapon="Club")
        return g.mark(post, "~Fought back" if kind == "defence" else "~The other side attacked", K)
    if kind in ("answer form", "fight picker", "fight search"):
        post = await g.check("Brawl", 34, opposed=True, weapon="Club")
        form = await g.press(post, "against_button", E)
        if kind == "answer form":
            return g.mark(form, "form", E)
        picker = await g.submit(form, E, subject="Brawl", dice="0")
        if kind == "fight picker":
            return g.mark(picker, "select", E)
        listing = await g.press(picker, "select", E, "list")
        return g.mark(await g.press(listing, "~Search", E), "form", E)
    if kind == "opposed":
        post = await g.check("Spot Hidden", 41, opposed=True)
        return g.mark(post, "against_button", E)
    if kind in ("comparison", "defender luck"):
        post = await D.opposed(g, "Brawl", 34, "Dodge", 21, E, weapon="Club")
        g.mark(post, "side_luck_buttons.1", E)
        return g.mark(post, "side_luck_buttons.0")
    if kind == "keeper pick":
        post = await D.question(g, "effect", {})
        g.mark(post, "roll_without_button")
        g.mark(post, "pick_buttons.easier", K)
        return g.mark(post, "pick_buttons.bonus_die", K)
    if kind == "concealed":
        return g.mark(await g.keep("check", g.name[P], "Spot Hidden", feed=D.dice(27)), "~Post it", K)
    if kind in ("single", "shots", "shooter luck"):
        post = await D.attack(g, "single" if kind == "single" else "shots")
        if kind == "shots":
            menu = await D.pick(g, post)
            await g.press(menu, "select", K, ("1",))
        if kind != "single":
            g.mark(post, "set_luck_button", E)
        g.mark(post, "armour_button", K)
        return g.mark(post, "apply_button", K)
    if kind in ("wound", "healed"):
        post = await g.cmd("adjust", hp="-6" if g.standard else "-12")
        g.mark(post, "con_button")
        if kind == "healed":
            await g.cmd("adjust", hp="+6" if g.standard else "+12")
        return post
    if kind == "killing":
        await D.initial(g, "dying")
        post = await D.attack(g, "single")
        return g.mark(await D.pick(g, post), "kill", K)
    if kind in ("sanity", "confirm reduction", "reduce alone"):
        if kind == "reduce alone":
            # With no belief question on the post, an older confirmation has no message ID.
            form = await g.press(await g.check("SAN", 90), "sanity_button", K)
            post = await g.submit(form, K, (4,), loss="1/1D6", creature="")
        else:
            post = await D.loss(g)
            g.mark(post, "~First-hand", K)
        if not g.standard:
            g.mark(post, "reduce_button")
        if kind != "sanity":
            confirm = await g.press(post, "reduce_button")
            g.mark(confirm, "confirm_button")
            post.views.extend(confirm.views)
        return post
    if kind in ("insanity", "already drawn"):
        await g.cmd("adjust", san="-5")
        post = await g.check("INT", 30, extra=(4,))
        g.mark(post, "~real time", K)
        g.mark(post, "~The Mythos", K)
        if not g.standard:
            g.mark(post, "~insane talent", K)
        if kind == "already drawn":
            draw = await g.cmd("pulp table", D.play.choice("insane_talents"), g.name[P], feed=(4,))
            g.mark(draw, "~Add")
            post.views.extend(draw.views)
        return post
    if kind == "party":
        panel = await g.keep("party", "SAN")
        await g.submit(await g.press(panel, "loss_button", K), K, loss="1/1D6", creature="")
        await g.press(panel, "pick", K, (g.iid[P], g.iid[E]))
        post = await g.press(panel, "picked_button", K)
        await g.press(post, "roll_button", feed=D.dice(15))
        return g.mark(post, "roll_button", E)
    if kind == "draft":
        page = await g.submit(await D.new_sheet(g, "free"), **D.BIO)
        if not g.standard:
            page = await g.press(page, "arch_select", value="beefcake")
            page = await g.press(page, "core_buttons.0")
            page = await g.press(page, "step_menu" if D.PHONE else "pulp_nav", value="sheet")
        return g.mark(await D.edit_form(g, page, "chars1"), "form")
    if kind == "editor":
        return g.mark(await g.press(await g.edit(), "bio_button"), "form")
    if kind == "weapon entrance":
        page = await g.cmd("character view", g.name[P], False)
        if not Path("engine/discord/sections.py").is_file():
            # An older build can supply the Story tab but cannot draw the entrance itself.
            return g.mark(page, STORY)
        return g.mark(await g.press(page, STORY), "~Weapons")
    if kind in ("weapon section", "pending removal"):
        story = await g.press(await g.press(await g.edit(), "story_button"), 2)
        weapons = await g.press(story, "edit_select", value="weapons") if D.PHONE else await g.press(story, 7)
        selected = await g.option(weapons, 0, 0)
        if kind == "pending removal":
            return g.mark(await g.press(selected, "~Remove"), "~Confirm")
        return g.mark(selected, "~Edit")
    if kind in ("sheet view", "public sheet"):
        return g.mark(await g.cmd("character view", g.name[P], kind == "public sheet"), BACKSTORY)
    if kind == "keeper sheet":
        return g.mark(await g.keep("sheet", g.name[P]), BACKSTORY, K)
    if kind == "announcement":
        async def interrupted(*args, **kwargs):
            pass
        with patch.object(announcer, D.bot_attribute(announcer, "deliver"), interrupted):
            await g.cmd("character skill", "Spot Hidden", 73, g.name[P])
        return D.Posts()
    raise ValueError(kind)


def answer(line):
    return " | ".join(message.get("content") or message.get("title") or
                      " ".join(e.get("title", "") for e in message.get("embeds", []))
                      for message in line["messages"] if message["kind"] not in ("defer", "edit_message"))


def controls(saved):
    for mid, post in saved["messages"].items():
        for row in post["components"]:
            for item in row["components"]:
                if not item.get("disabled") and "custom_id" in item:
                    yield int(mid), item
    for mid, cid, _ in saved["targets"].values():
        if cid in saved["forms"]:
            yield mid, saved["forms"][cid]


def actor(kind, saved, mid, item):
    for message, cid, who in saved["targets"].values():
        if mid == message and cid == item["custom_id"]:
            return who
    label = item.get("label", "")
    # A Tick now acts directly. Probe incidental ones as a bystander so that a damage
    # or cost sequence still makes exactly its scripted writes. The tick sequence above
    # always uses the roller and checks the actual mark and delivery, including a retry.
    if label.startswith("Tick "):
        return K
    if "Keeper" in label or kind == "keeper sheet" or kind == "party" and saved["messages"][str(mid)]["private"]:
        return K
    if kind in ("single", "shots", "shooter luck", "comparison", "defender luck"):
        return E
    if kind == "killing":
        if "Roll CON" in label:
            return P
        return E if "Handgun" in label or "damage:" in label or "Spend Luck" in label else K
    return P


class Recovery:
    def __init__(self, game, kind, saved, problems):
        self.g, self.kind, self.saved, self.problems = game, kind, saved, problems
        self.items = {(mid, item["custom_id"]): item for mid, item in controls(saved)}
        self.pressed = set()

    async def press(self, mid, cid, who):
        g = self.g
        fight = (self.kind == "fight picker" and (mid, cid) not in self.pressed
                 and (mid, cid, who) == tuple(self.saved["targets"]["select"])
                 and D.bare_id(cid).startswith("ja:") and has_options())
        msg = g.messages[mid] if mid is not None else None
        item = self.items[mid, cid]
        self.pressed.add((mid, cid))
        form = cid in self.saved["forms"]
        label = item.get("label") or item.get("placeholder") or item.get("title") or "component"

        async def invoke(i):
            i.data = {"custom_id": cid}
            if form:
                i.type = D.discord.InteractionType.modal_submit
                i.data["components"] = item["components"]
                if self.kind in ("answer form", "fight search"):
                    values = ("Brawl", "0", "") if self.kind == "answer form" else ("club",)
                    for row, value in zip(item["components"], values):
                        field = row["component"] if "component" in row else row["components"][0]
                        field["value"] = value
            else:
                i.type = D.discord.InteractionType.component
                i.data["component_type"] = item["type"]
                if item.get("options"):
                    option = item["options"][0]
                    if self.kind == "fight picker" and D.bare_id(cid).startswith("ja:"):
                        option = next(o for o in item["options"] if o["value"] == "unarmed")
                    i.data["values"] = [option["value"]]
            if self.kind == "shooter luck" and label in ("Armour (Keeper)", "Apply to… (Keeper)"):
                # The queued press carries the components visible at click time, before the Luck edit.
                before = msg.components
                msg.components = [D.discord.ActionRow(row) for row in self.saved["messages"][str(mid)]["components"]]
                try:
                    await D.dispatch_dead(g.bot, i)
                finally:
                    if msg.components and any(child.custom_id == cid for row in msg.components for child in row.children):
                        msg.components = before
            else:
                await D.dispatch_dead(g.bot, i)

        feed = D.dice(21) if D.bare_id(cid).startswith("ja:") else ()
        result = await g.act(who, "old " + label, invoke, feed, msg=msg, message=mid, custom_id=D.bare_id(cid))
        # On a sheet page, a tab turned in place with its controls answers too (the sheet sequences check which).
        if fight:
            if not picked_result(g.line, mid, 2, fight=True):
                self.problems.append("expected the menu edit, one comparison, Roll damage and the original post edit")
        elif self.kind in draft_addresses.CASES:
            draft_addresses.visible(g.line)
        elif not any(m["kind"] in ("send_message", "followup", "send_modal") and
                   (m.get("content") or m.get("embeds") or m.get("controls"))
                   or self.kind in CAMPAIGN_POSTS and m["kind"] in ("edit_message", "edit_original")
                   and m["message"] == mid and m.get("content")
                   or self.kind in ("tick", "price", "starter price", "roll buttons", "fight search") and m["kind"] == "edit_message"
                   and m["message"] == mid
                   and (m.get("embeds") or m.get("content"))
                   or self.kind == "history" and m["kind"] == "edit_original" and m.get("controls")
                   and str(m.get("message")) == str(mid)
                   or self.kind in (*SHEET_PAGES, "weapon entrance", "pending removal", "waiting", "history", "help")
                   and m["kind"] == "edit_message" and m.get("controls")
                   or self.kind == "history" and m["kind"] == "edit_original" and m["message"] == mid
                   and g.line["messages"][0]["kind"] == "defer" and m.get("controls")
                   for m in g.line["messages"]):
            self.problems.append(f"{label} on {mid} got no answer")
        return result

    async def sweep(self, repeat=False, completed=True):
        for (mid, cid), item in self.items.items():
            if repeat or (mid, cid) not in self.pressed:
                try:
                    who = actor(self.kind, self.saved, mid, item)
                    page = await self.press(mid, cid, who)
                    if repeat and completed:
                        await self.retry(mid, cid, who, page)
                except Exception as exc:
                    self.problems.append(f"{mid} {item.get('label', cid)}: {exc!r}")

    async def retry(self, mid, cid, who, page):
        """A dead press may just give another live copy. Try using it too."""
        g = self.g
        for key, (message, custom, _) in self.saved["targets"].items():
            if (message, custom) != (mid, cid):
                continue
            if key == "apply_button" and page.has(key):
                menu = await g.press(page, key, K)
                if menu.has("select"):
                    await g.press(menu, "select", K, g.iid[P])
            elif key in ("kill", "con_button", "roll_button", "~Post it", "~Add", "~insane talent",
                         "~real time", "~The Mythos", "confirm_button") and page.has(key):
                await g.press(page, key, who, feed=(3, 4, 2))
            elif key == "reduce_button" and page.has(key):
                ask = await g.press(page, key)
                if ask.has("confirm_button"):
                    await g.press(ask, "confirm_button")
            elif key == "against_button" and page.has(key):
                form = await g.press(page, key, E)
                if form.views and isinstance(form.views[0][0], D.discord.ui.Modal):
                    await g.submit(form, E, D.dice(21), subject="Spot Hidden", dice="0")
            elif key in ("push_button", "luck_button") and self.kind == key.split("_")[0]:
                for number in re.findall(r"/rolls roll:(\d+)", answer(g.line)):
                    page = await g.detail(who, int(number))
                if key == "push_button" and page.has(key):
                    await D.push(g, page, 18)
                if key == "luck_button" and page.has(key):
                    await D.buy(g, page)

    async def get(self, key, *alternatives):
        mid, cid, who = self.saved["targets"][key]
        page = await self.press(mid, cid, who)
        if (self.kind in ("single", "shots", "shooter luck") and key in ("armour_button", "apply_button")
                and Path("apps/discord_bot/play/combat/damage_offers.py").exists()):
            return page
        if Path("apps/discord_bot/play/rolls/luck_offers.py").exists():
            if key == "luck_button" and self.kind in ("luck", "psychic resist"):
                if not page.has("option_buttons.0"):
                    self.problems.append("opener did not return the price menu directly")
                return page
            if key == "option_buttons.0" and self.kind in ("price", "starter price"):
                # The private menu answers the press. A separate table receipt cannot acknowledge it.
                if not any(m["kind"] == "edit_message" and m["message"] == mid and m["private"]
                           and "Spent 15 Luck" in (m.get("content") or "")
                           for m in self.g.line["messages"]):
                    self.problems.append("price did not settle directly")
                return page
        if key == self.kind + "_button" and self.kind in ("push", "tick") and Path("engine/discord/action_groups.py").exists():
            expected = "send_modal" if self.kind == "push" else "edit_message"
            if not any(m["kind"] == expected for m in self.g.line["messages"]):
                self.problems.append(f"{key} did not answer the original press directly")
            return page
        if self.kind in ("tie", "defence", "swap", "opposed") and any(
                m["kind"] == "send_modal" or not m.get("private") and m.get("content")
                for m in self.g.line["messages"]):
            return page  # direct settlement is checked against uninterrupted effects and public text
        if key == "form" or any(page.has(k) for k in (key, *alternatives)):
            return page
        hint = answer(self.g.line)
        numbers = re.findall(r"/rolls roll:(\d+)", hint)
        if "/rolls roll:<number>" in hint:
            # Older replies leave the number to the reader. In these isolated
            # scenes all the rolls belong to the same post or contest.
            numbers.extend(str(r[0]) for r in self.g.db.execute("SELECT roll_id FROM rolls ORDER BY roll_id"))
        for number in dict.fromkeys(numbers):
            page = await self.g.detail(who, int(number))
            if any(page.has(k) for k in (key, *alternatives)):
                return page
        if "/keeper panel" in hint:
            # Waiting on you is a list of links to posts, not a view with callbacks.
            await self.g.keep("panel")
            waiting = D.encode(self.g.line["messages"])
            for number in dict.fromkeys(re.findall(r"/rolls roll:(\d+)", waiting)):
                page = await self.g.detail(who, int(number))
                if any(page.has(k) for k in (key, *alternatives)):
                    return page
            if f"/{mid})" in waiting:
                page = await self.press(mid, cid, who)
        return page


async def finish(g, kind, live=None, recovery=None):
    """Play the same choice live or through the route offered by the new client."""
    async def get(key, *alternatives):
        return live if recovery is None else await recovery.get(key, *alternatives)

    if kind in CAMPAIGN_POSTS:
        key = "~Approve" if kind == "join request" else "confirm_button"
        if recovery:
            live = await recovery.press(*recovery.saved["targets"][key])
            if kind.startswith("campaign "):
                return  # jd: settles on the original press
            if kind == "deny request":
                live = await g.press(live, 0, K)  # Resume the console confirmation
        await g.press(live, key, P if kind == "campaign leave" else K)
    elif kind == "damage":
        page = await get("damage_buttons.0", "~Roll damage")
        if not page.has("~Roll damage"):
            page = await g.detail(E, 1)
        await g.press(page, "~Roll damage", E, feed=(5,))
    elif kind == "psychic cost":
        await g.press(await get("con_button", "~Roll CON"), "~Roll CON" if recovery else "con_button",
                      feed=D.dice(10))
    elif kind == "psychic resist":
        page = await get("luck_button", "option_buttons.0")
        choice = await g.press(page, "option_buttons.0") if page.has("option_buttons.0") else await D.buy(g, page)
        await g.press(choice, "resist", feed=D.dice(15))
    elif kind == "push":
        page = await get("push_button")
        if page.views and isinstance(page.views[0][0], D.discord.ui.Modal):
            await g.submit(page, feed=D.dice(18), line="Try the side door")
        elif recovery and not page.has("push_button"):
            await D.push(g, await g.detail(P, 1), 18)
        else:
            await D.push(g, page, 18)
    elif kind == "tick":
        page = await get("tick_button")
        if not g.db.execute("SELECT 1 FROM investigator_ticks WHERE roll_id=1").fetchone():
            if not page.has("tick_button"):
                page = await g.detail(P, 1)
            await g.press(page, "tick_button")
    elif kind == "price":
        page = await get("option_buttons.0")
        if page.has("option_buttons.0"):
            await g.press(page, "option_buttons.0")
    elif kind == "luck":
        page = await get("luck_button", "option_buttons.0")
        if page.has("option_buttons.0"):
            await g.press(page, "option_buttons.0")
        else:
            await D.buy(g, page)
    elif kind == "starter price":
        page = await get("option_buttons.0")
        if not recovery or page.has("option_buttons.0"):
            await g.press(page, "option_buttons.0")
    elif kind == "opposed damage":
        await g.press(await get("damage_buttons.0"), "damage_buttons.0", feed=(4, 1))
    elif kind == "tie":
        page = await get("luck_button")
        if not recovery or page.has("luck_button"):
            await g.press(page, "luck_button", E)
    elif kind in ("defence", "swap"):
        key = "~Fought back" if kind == "defence" else "~The other side attacked"
        page = await get(key)
        if not recovery or page.has(key):
            await g.press(page, key, K)
    elif kind in ("answer form", "fight picker", "fight search"):
        if recovery:
            key = "select" if kind == "fight picker" else "form"
            page = await recovery.press(*recovery.saved["targets"][key])
            messages = g.line["messages"]
            if kind != "answer form" and D.bare_id(recovery.saved["targets"][key][1]).startswith("ja:"):
                # The attack picker survives. Compare the same selection against uninterrupted play.
                if (not messages or not messages[0].get("private") or messages[0]["kind"] != "edit_message"
                        or kind == "fight search" and (not messages[0].get("controls")
                                                       or "club" not in messages[0]["content"].lower())):
                    recovery.problems.append("the stored weapon choice did not update its private menu")
                return
            if not messages or any(not m.get("private") for m in messages if m["kind"] != "defer"):
                recovery.problems.append("lost answer or weapon choice did not reply privately")
            if page.has("select"):
                picker = page  # the still-addressed answer form went straight to the weapon question
            else:
                if not page.has("against_button"):
                    page = await g.detail(E, 1)
                form = await g.press(page, "against_button", E)
                picker = await g.submit(form, E, subject="Brawl", dice="0")
        elif kind == "answer form":
            picker = await g.submit(live, E, subject="Brawl", dice="0")
        elif kind == "fight search":
            await g.submit(live, E, words="club")
            return
        else:
            picker = live
        if kind == "fight search":
            listing = await g.press(picker, "select", E, "list")
            await g.submit(await g.press(listing, "~Search", E), E, words="club")
        else:
            await g.press(picker, "select", E, "unarmed", D.dice(21))
    elif kind == "opposed":
        page = await get("against_button")
        form = await g.press(page, "against_button", E) if page.has("against_button") else page
        await g.submit(form, E, D.dice(21), subject="Spot Hidden", dice="0")
    elif kind in ("comparison", "defender luck"):
        who, side = (P, "0") if kind == "comparison" else (E, "1")
        page = await get("side_luck_buttons." + side, "~Spend Luck", "option_buttons.0")
        if not page.has("option_buttons.0"):
            key = "~Spend Luck" if recovery else "side_luck_buttons." + side
            page = await g.press(page, key, who)
        await g.press(page, "option_buttons.1" if who == P else "option_buttons.0", who)
    elif kind == "keeper pick":
        key = "pick_buttons.bonus_die"
        chosen = await g.press(await get(key), key, K)
        if recovery:
            # The Keeper's recovered copy is private. The player needs their own.
            chosen = await get("roll_without_button", "roll_with_button")
        await g.press(chosen, "roll_with_button", feed=(5, 4, 2))
    elif kind == "concealed":
        first = await get("~Post it")
        if recovery:
            other = await g.detail(K, 1)
            if not first.has("~Post it"):
                first = other
            for line in g.log:
                for message in line["messages"]:
                    if not message.get("private") and (message.get("embeds") or "27" in (message.get("content") or "")):
                        recovery.problems.append("concealed result public before Post it: " + answer(line))
        await g.press(first, "~Post it", K)
        if recovery and other is not first and other.has("~Post it"):
            await g.press(other, "~Post it", K)
    elif kind in ("single", "shots", "shooter luck"):
        if kind == "shooter luck":
            page = await get("set_luck_button")
            menu = await g.press(page, "set_luck_button", E)
            price = await g.press(menu, "select", E, 2)
            await g.press(price, "option_buttons.0", E)
        if recovery and Path("apps/discord_bot/play/combat/damage_offers.py").exists():
            await g.submit(await get("armour_button"), K, points="2")
            menu = await g.press(await get("apply_button"), "select", K, g.iid[P])
        else:
            await D.armour(g, await get("armour_button"), 2)
            menu = await D.pick(g, await get("apply_button"))
        if kind != "single" and menu.has("select"):
            hits = ("2",) if kind == "shots" else ("1", "2")
            await g.press(menu, "select", K, hits)
    elif kind in ("wound", "healed"):
        page = await get("con_button")
        if kind == "wound" or page.has("con_button"):
            await g.press(page, "con_button", feed=D.dice(30))
    elif kind == "killing":
        await g.press(await get("kill"), "kill", K)
    elif kind in ("sanity", "confirm reduction", "reduce alone"):
        if not g.standard:
            if kind != "sanity":
                ask = await get("confirm_button", "~Resume")
                if ask.has("~Resume"):
                    ask = await g.press(ask, "~Resume")
            else:
                ask = await g.press(await get("reduce_button"), "reduce_button")
            await g.press(ask, "confirm_button")
        if kind == "reduce alone":
            return
        page = await get("~First-hand", "~Convert")
        if page.has("~First-hand"):
            page = await g.press(page, "~First-hand", K)
        if page.has("~Convert"):
            await g.press(page, "~Convert", K)
    elif kind in ("insanity", "already drawn"):
        if not g.standard:
            if kind == "already drawn" and not recovery:
                draw = live
            else:
                page = await get("~insane talent", "~Add")
                if page.has("~insane talent"):
                    draw = await g.press(page, "~insane talent", K, feed=(3,))
                else:
                    draw = page
                if kind == "already drawn" and not draw.has("~Add"):
                    draw = await get("~Add")
            await g.press(draw, "~Add")
        for key in ("~real time", "~The Mythos"):
            await g.press(await get(key), key, K, feed=(3, 4, 2))
    elif kind == "party":
        await g.press(await get("roll_button"), "roll_button", E, feed=D.dice(85)+(4,))
    elif kind in ("draft", "editor"):
        form = await get("form")
        if recovery:
            key = ("characteristics_button" if D.PHONE else "chars1_button") if kind == "draft" else "bio_button"
            if form.has("~Reopen"):
                form = await g.press(form, "~Reopen")
            else:
                if not form.has(key):
                    form = await g.edit(D.HERO if kind == "draft" else g.name[P])
                form = await D.edit_form(g, form, "chars1" if kind == "draft" else "bio")
        if kind == "draft":
            await g.submit(form, STR="60" if g.standard else "85", CON="55", SIZ="65", DEX="70", APP="50")
        else:
            await g.submit(form, **D.edits["bio"][1])
    elif kind == "weapon entrance":
        if not recovery:
            await g.press(live, "~Weapons" if live.has("~Weapons") else STORY)
            return
        targets = recovery.saved["targets"]
        mid, cid, who = targets.get("~Weapons") or targets[STORY]
        page = await recovery.press(mid, cid, who)
        if STORY in targets:
            if not Path("engine/discord/sections.py").is_file():
                return  # the old release's own restart
            # The upgraded bot draws the entrance on the old message. Discard its callback too.
            cid = page.get("~Weapons")[2].custom_id
            page = await g.dead(page, "~Weapons", who, True)
        if not D.bare_id(cid).startswith("screen:jopen:"):
            recovery.problems.append("no section entrance ID")
        if Path("engine/discord/sections.py").is_file():
            titles = [e.get("title") for m in g.line["messages"] for e in m.get("embeds", [])]
            if titles != [f"{g.name[P]} — Weapons"] or not page.has("~Armour") or not page.has("~Add"):
                recovery.problems.append("entrance did not open Weapons: " + answer(g.line))
        elif not any(word in answer(g.line) for word in NEWER):
            recovery.problems.append("no newer-version notice for the entrance: " + answer(g.line))
    elif kind == "weapon section":
        if not recovery:
            await g.press(live, "~Edit")
            return
        mid, cid, who = recovery.saved["targets"]["~Edit"]
        page = await recovery.press(mid, cid, who)
        if not D.bare_id(cid).startswith("screen:weapons:") and not Path("engine/discord/sections.py").is_file():
            if not any(word in answer(g.line) for word in NEWER):
                recovery.problems.append("expected a newer-version notice for the section: " + answer(g.line))
        else:
            if not page.has("~Edit") or page.get("~Edit")[2].disabled:
                recovery.problems.append("lost the selected weapon: " + answer(g.line))
            else:
                edited = await g.press(page, "~Edit")
                form, _ = edited.form()
                field = form.children[0]
                if getattr(field, "component", field).default != "Club":
                    recovery.problems.append("the selected weapon form did not open on Club")
    elif kind == "pending removal":
        view, msg, item = live.get("~Confirm")

        async def confirm(it):
            it.type = D.discord.InteractionType.component
            it.data = {"custom_id": item.custom_id, "component_type": 2}
            if await view.interaction_check(it):
                await D.as_discord(item.callback, it)

        await g.act(P, "press Confirm", confirm, msg=msg)
    elif kind == "announcement":
        if recovery:
            await g.restart()
        else:
            await g.cmd("character view", g.name[P])
    elif kind in SHEET_PAGES:
        who = K if kind == "keeper sheet" else P
        if recovery is None:
            await g.press(live, BACKSTORY, who)
            return
        mid, cid, _ = recovery.saved["targets"][BACKSTORY]
        g.sheet_post, g.sheet_repost = mid, None
        before = recovery.saved["messages"][str(mid)]
        page = await recovery.press(mid, cid, who)          # the first press on the untouched post
        problems, zh = recovery.problems, g.lang == "zh"
        # Both releases can now use shared tabs. Only a receiver predating the shared sheet needs the retry.
        if D.bare_id(cid).startswith(OLD_SHEET_IDS) or Path("engine/discord/sheet_open.py").is_file():
            turned(g.line, mid, before, 1, zh, problems)
            await g.press(page, SHEET, who)                  # a control it returned works, on the same post
            turned(g.line, mid, before, 0, zh, problems)
        else:
            if not any(word in (m.get("content") or "") for m in g.line["messages"] for word in NEWER):
                problems.append("a newer tab on the previous release was not told it is newer: " + answer(g.line))
                return
            page = await (g.keep("sheet", g.name[P]) if who == K else
                          g.cmd("character view", g.name[P], kind == "public sheet"))
            if kind == "public sheet":
                g.sheet_repost = page.get(BACKSTORY)[1].id
            await g.press(page, BACKSTORY, who)


SHEET, BACKSTORY, STORY = "children.0", "children.1", "children.2"  # tabs by position in either language
OLD_SHEET_IDS = ("screen:view:", "screen:keeper_sheet:")    # the previous release's sheet pages
NEWER = ("newer version", "较新版本")     # control_newer, the previous release's answer to a newer ID


def check_history_screen(g, key, mid, event, change, failures):
    """Check the destination named by a saved History control after restart."""
    replies = [m for m in g.line["messages"] if m["kind"] != "defer"]
    if (len(replies) != 1 or replies[0]["kind"] not in ("edit_message", "edit_original")
            or replies[0]["message"] != mid or not replies[0]["controls"] or len(replies[0]["embeds"]) != 1):
        failures.append(f"{key} did not redraw the original History message")
        return
    card = replies[0]["embeds"][0]
    body = card.get("description", "")
    first = body.partition("\n")[0]
    buttons = {c.get("label") for c in replies[0]["controls"] if not c.get("disabled")}
    if key == "~Back":
        if card.get("title") != g.name[P] or "History" not in buttons:
            failures.append("Back did not return to the investigator's console")
    elif key == "revert_select":
        if (f"Revert this change? #{event} " not in body or change not in body
                or not {"Confirm (Keeper)", "Cancel"} <= buttons):
            failures.append("History pick did not ask about the selected HP change")
    elif key == "older_button":
        # Twenty one-point Luck spends followed by the HP loss put the sixth spend at line 16.
        if "Page 2: lines 16–30" not in body or "Luck 45 → 44" not in first or "Newer" not in buttons:
            failures.append("Older did not show the second History page")
    elif "Page 1: lines 1–15" not in body or change not in first or "Older" not in buttons:
        failures.append(f"{key} did not show the first History page")


# The History row menu's id from menus2 on: the five numbers in base 36 and a part new on every draw
# (engine/discord/history.py _MENU). Only this control, in exactly this shape, may be refused after a rollback.
MENU_ID = re.compile(r"screen:jh:m(?::[0-9a-z]{1,13}){5}:[0-9a-f]{12}")


def unread_menu(key, custom, item):
    """The History row menu (revert_select, a select) drawn with MENU_ID by a newer release and pressed after a
    rollback to a release that cannot read it (engine/discord/history.py without Place.menu). Any other control
    with a screen:jh:m: id, or a malformed one, is not this case and is checked as History's other controls are."""
    if key != "revert_select" or item.get("type") != 3 or not MENU_ID.fullmatch(custom):
        return False
    from engine.discord import history
    return not hasattr(history.Place, "menu")


def dump(db):
    """Every row of every table, to show a press changed nothing (data_version: a commit by another connection)."""
    return db.execute("PRAGMA data_version").fetchone()[0], list(db.iterdump())


def check_unread_menu(g, key, before, failures, notes):
    """The only answer accepted for unread_menu: the release's ordinary refusal of an unknown History id, alone,
    private, a new message without controls or a card, and no change anywhere in the database (`before`)."""
    from engine.discord import replies
    refusal = "⚠️ " + replies.refusal("gone", "zh" if g.lang == "zh" else "en")
    sent = [m for m in g.line["messages"] if m["kind"] != "defer"]
    if (len(sent) != 1 or sent[0]["kind"] not in ("send_message", "followup") or not sent[0].get("private")
            or sent[0].get("content") != refusal or sent[0].get("controls") or sent[0].get("embeds")):
        failures.append(f"{key} with a row menu id this release cannot read did not get its ordinary refusal: "
                        + answer(g.line))
        return
    after = dump(g.db)
    if after != before:
        changed = sorted(set(before[1]) ^ set(after[1]))
        failures.append(f"{key} with a row menu id this release cannot read changed the database: "
                        + ("; ".join(changed[:3]) if changed else "a commit with no row changed"))
        return
    notes.append(f"{key}: a row menu id drawn by a newer release ({MENU_ID.pattern}) is refused after a rollback, "
                 "as expected, and nothing changed: " + refusal)


async def check_history(g, recovery, saved, failures, notes):
    current = Path("engine/discord/history.py").is_file()
    change = "HP 12 → 9" if g.standard else "HP 24 → 21"
    event = g.db.execute("SELECT max(event_id) FROM campaign_events WHERE investigator_id=? AND field='hp'",
                         (g.iid[P],)).fetchone()[0]
    expected = [("withdrawn", "cancel"), ("answered", "confirm")] if current else [("open", None)] * 2
    for key, (mid, cid, who) in saved["targets"].items():
        custom = D.bare_id(cid)
        rollback = not current and custom.startswith(("screen:jh:", "jd:"))
        unread = current and unread_menu(key, custom, recovery.items[mid, cid])
        before = dump(g.db) if unread else None
        await recovery.press(mid, cid, who)
        messages = g.line["messages"]
        if rollback:
            if not any(word in answer(g.line) for word in NEWER):
                failures.append(f"{key} gave no rollback advice")
        elif key == "confirm_button":
            if not any(m.get("private") and "Change reverted" in (m.get("content") or "") for m in messages):
                failures.append("History did not confirm directly")
            public = [m for m in messages if not m.get("private") and m["kind"] != "defer"]
            if (len(public) != 1 or f"Reverted #{event}" not in public[0]["content"]
                    or public[0]["content"].count(f"<@{K}>") != 1):
                failures.append(f"Expected one signed reversal before retry, got {public}")
            await recovery.press(mid, cid, who)
            note = answer(g.line)
            if current:
                from apps.discord_bot.keeper import history_notes  # absent before addressed History
                # The first release with History still warned even for a posted reversal.
                if hasattr(history_notes, "latest"):
                    saved_note = "The reversal is saved." in note and "may not have been posted" in note
                else:
                    saved_note = "This was already saved." in note and "may not have been posted" not in note
                if (not saved_note or f"Reverted #{event}" not in note or f"<@{K}>" not in note
                        or any(m.get("controls") for m in g.line["messages"])):
                    failures.append("History repeat did not give the signed private reminder without controls")
            elif "already saved" not in note:
                failures.append("History repeat did not say saved")
        elif key == "cancel_button":
            if not any("Cancelled" in (m.get("content") or "") for m in messages):
                failures.append("History did not cancel directly")
        elif unread:
            check_unread_menu(g, key, before, failures, notes)      # no new question: `expected` is left as it is
        elif custom.startswith("screen:jh:"):
            check_history_screen(g, key, mid, event, change, failures)
            if key == "revert_select":
                expected.append(("open", None))  # a new question, independent of the two saved before restart
        # Legacy random IDs can only reopen History at the first page.
        elif not any(change in e.get("description", "") for m in messages if m.get("controls")
                     for e in m.get("embeds", [])):
            failures.append(f"{key} failed to show the original change")
        if any(not m.get("private") for m in g.line["messages"] if m["kind"] != "defer"):
            failures.append(f"{key} leaked a private answer")
    states = [tuple(row) for row in g.db.execute(
        "SELECT status,answer,event_id FROM questions WHERE kind='console' AND event_id IS NOT NULL "
        "ORDER BY question_id")]
    if states != [(status, answer, event) for status, answer in expected]:
        failures.append(f"History decisions {states}")
    if g.db.execute("SELECT count(*) FROM event_reversals").fetchone()[0] != int(current):
        failures.append("wrong number of History reversals")


async def check_help(g, recovery, saved, failures, start):
    """The /help topic menu drawn by one release, picked after a restart of the other: its id (screen:jhelp:m and,
    from the /help fix on, a part new on every draw) opens the first topic privately, and nothing changes. Both
    releases must have the /help fix (3804d66a): one before it refuses the new id, and this sequence then fails."""
    mid, cid, who = saved["targets"]["menu"]
    first = next(item for m, item in controls(saved) if m == mid and item["custom_id"] == cid)["options"][0]["label"]
    await recovery.press(mid, cid, who)
    sent = [m for m in g.line["messages"] if m["kind"] != "defer"]
    if (len(sent) != 1 or not sent[0].get("private") or len(sent[0]["embeds"]) != 1 or not sent[0]["controls"]
            or first not in sent[0]["embeds"][0].get("title", "") or effects(start) != effects(g.state())):
        failures.append("the help menu did not open its first topic privately: " + answer(g.line))


def check_waiting(line, name, cid, before, failures):
    messages = line["messages"]
    if any(not m["private"] for m in messages if m["kind"] != "defer"):
        failures.append(f"{name} answered publicly")
    ranged = D.bare_id(cid).startswith("screen:jwait:")
    if ranged and not Path("engine/discord/waiting.py").is_file():
        if not any(word in answer(line) for word in NEWER):
            failures.append(f"{name} gave no rollback advice: {answer(line)}")
        return
    # The legacy reader first removes expired controls. Only the private follow-up carries the new panel.
    cards = [card for m in messages if m.get("controls") for card in m.get("embeds", [])]
    if (len(cards) != 1 or cards[0]["title"] != before["embeds"][0]["title"]
            or cards[0]["description"].count("enter Sanity loss") != (1 if ranged else 6)):
        failures.append(f"{name} did not reopen on the expected range")


def turned(line, mid, before, tab, zh, problems):
    """The step turned the post ``mid`` itself to its tab ``tab`` (0 Sheet, 1 Backstory): its title, that tab
    greyed and the others not, its privacy and its line above the card as they were."""
    edits = [m for m in line["messages"] if m["kind"] == "edit_message" and str(m.get("message")) == str(mid)]
    if not edits:
        problems.append(f"tab {tab} did not turn post {mid}: {answer(line)}")
        return
    page = edits[-1]
    original = (before.get("embeds") or [{}])[0].get("title")
    expected = original if tab == 0 else f"{original} — {'背景故事' if zh else 'Backstory'}"
    cards = page.get("embeds") or []
    title = cards[0].get("title") if len(cards) == 1 else None
    greyed = [c.get("disabled", False) for c in page.get("controls", [])]
    if (not original or title != expected or greyed != [i == tab for i in range(3)]
            or page.get("private") != before["private"]
            or (page.get("content") or "") != (before.get("content") or "")):
        problems.append(f"tab {tab} drew {title!r}, greyed {greyed}, private {page.get('private')} "
                        f"(was {before['private']}), line {page.get('content')!r}")


def shows(line, zh=False):
    """Whether a step drew the Backstory page."""
    title = "背景故事" if zh else "Backstory"
    return any(e.get("title", "").endswith(title) for m in line["messages"] for e in m.get("embeds", []))


def effects(state):
    """Compare game consequences, ignoring prompt copies, clocks and interaction IDs."""
    columns = {
        "investigators": "investigator_id name char_str char_con hp_current mp_current san_current luck believer",
        "investigator_skills": "investigator_id skill_key value",
        "investigator_ticks": "investigator_id skill_key roll_id",
        "investigator_weapons": "investigator_id name ammo",
        "rolls": "investigator_id natural effective luck_spent opposed_of parent_roll_id bonus_penalty",
        "roll_talents": "roll_id talent_key effect",
        "combat_damage": "roll_id armour applied_to",
        "zero_hit_answers": "investigator_id answers",
        "investigator_talents": "investigator_id talent_key kind",
        "campaign_conditions": "investigator_id state_key label removed_by",
        "campaign_events": "kind investigator_id field",
        "roll_events": "roll_id kind",
        "pulp_events": "investigator_id kind",
        "sheet_outbox": "investigator_id field delivery",
    }
    return {table: [[row[col] for col in fields.split()] for _, row in sorted(state.get(table, {}).items())]
            for table, fields in columns.items()}


def verify(g, kind, state, failures):
    """The live route can also be wrong. Check the scripted outcomes independently."""
    hero = state["investigators"][str(g.iid[P])]
    peer = state["investigators"][str(g.iid[E])]
    rolls = list(state.get("rolls", {}).values())
    events = [row["kind"] for row in state.get("campaign_events", {}).values()]
    public = [m for step in g.log for m in step["messages"]
              if not m.get("private") and m["kind"] in ("send_message", "channel", "followup")]

    def expect(condition, message):
        if not condition:
            failures.append(message)

    if kind in CAMPAIGN_POSTS:
        archived = kind == "campaign end"
        status, = g.db.execute("SELECT status FROM campaign_records WHERE campaign_id=?", (g.cid,)).fetchone()
        expect(status == ("archived" if archived else "active"), "wrong campaign status")
        member, = g.db.execute("SELECT status FROM campaign_people WHERE campaign_id=? AND user_id=?",
                               (g.cid, str(g.uid(P)))).fetchone()
        expect(member == ("active" if kind == "join request" else "removed"), "wrong membership")
        expect(len(public) == 1, "expected one public campaign announcement including retries")
    elif kind == "damage":
        expect([r["roll_id"] for r in state.get("combat_damage", {}).values()] == [1], "expected one damage roll")
    elif kind == "psychic cost":
        expect([r["natural"] for r in rolls] == [30, 10] and hero["mp_current"] == 0,
               "expected one psychic payment and CON check")
    elif kind == "psychic resist":
        expect([(r["natural"], r["effective"]) for r in rolls] == [(30, 30), (60, 55), (15, 15)]
               and (hero["luck"], hero["mp_current"], hero["hp_current"]) == (45, 0, 22),
               "expected one Luck spend and a resistance roll halving the hit")
    elif kind == "tick":
        expect(g.db.execute("SELECT count(*) FROM investigator_ticks WHERE roll_id=1 AND investigator_id=?",
                            (g.iid[P],)).fetchone()[0] == 1, "expected the roller's skill tick")
    elif kind == "push":
        expect([r["natural"] for r in rolls] == [75, 18] and rolls[1]["parent_roll_id"] == 1,
               "expected one push of roll 1")
    elif kind in ("luck", "price"):
        expect(hero["luck"] == 35 and rolls[0]["effective"] == 60, "expected one 15 Luck spend")
    elif kind == "starter price":
        expect(hero["luck"] == 35 and rolls[0]["effective"] == 60, "expected one starter spend")
        expect(sum("Luck 50 → 35" in (m.get("content") or "") for m in public) == 1,
               "expected one public starter Luck receipt")
    elif kind == "opposed damage":
        expect([r["roll_id"] for r in state.get("combat_damage", {}).values()] == [1], "expected winner damage")
    elif kind == "tie":
        expect(peer["luck"] == 46 and rolls[1]["effective"] == 1, "expected one tie spend")
    elif kind in ("defence", "swap"):
        words = "fights back and hits" if kind == "defence" else "Attacker corrected"
        expect(any(words in (m.get("content") or "") for m in public), "missing judgement")
    elif kind == "fight search":
        expect(len(rolls) == 1 and not public, "a search wrote a roll or leaked a private menu")
    elif kind in ("answer form", "fight picker", "opposed"):
        expect(len(rolls) == 2 and rolls[1]["opposed_of"] == 1 and rolls[1]["natural"] == 21,
               "expected one answer to the contest")
    elif kind in ("comparison", "defender luck"):
        expected = (28, 50) if kind == "comparison" else (50, 39)
        expect((hero["luck"], peer["luck"]) == expected, f"expected the two Luck balances {expected}")
    elif kind == "keeper pick":
        expect(len(rolls) == 1 and rolls[0]["bonus_penalty"] == 1, "expected one roll with the Keeper's bonus")
    elif kind == "concealed":
        expect(events.count("concealed_post") == 1 and sum(bool(m.get("embeds")) for m in public) == 1,
               "expected a single public result")
    elif kind in ("single", "shots", "shooter luck"):
        loss = {"single": 6, "shots": 10, "shooter luck": 8}[kind]
        expect(hero["hp_current"] == (12 if g.standard else 24) - loss, f"expected {loss} HP lost after armour")
        expect(peer["luck"] == (39 if kind == "shooter luck" else 50), "wrong shooter Luck balance")
    elif kind == "wound":
        expect(len(rolls) == 1 and rolls[0]["natural"] == 30, "expected one CON roll")
    elif kind == "healed":
        expect(not rolls, "rolled CON after treatment")
    elif kind == "killing":
        expect(len(state.get("zero_hit_answers", {})) == 1 and
               any(c["state_key"] == "dead" and not c["removed_by"] for c in state["campaign_conditions"].values()),
               "expected one killing blow and a death mark")
    elif kind in ("sanity", "confirm reduction"):
        expect(hero["believer"] and (hero["san_current"], hero["luck"]) == ((37, 50) if g.standard else (39, 42)),
               "expected one belief conversion and the agreed Sanity loss")
    elif kind == "reduce alone":
        expect((hero["san_current"], hero["luck"]) == (43, 42), "expected 8 Luck spent to recover 2 SAN")
    elif kind in ("insanity", "already drawn"):
        expect(events.count("sanity_bout") == events.count("sanity_mythos") == 1, "expected one bout and Mythos gain")
        if not g.standard:
            expect(events.count("pulp_talent_add") == 1, "expected one insane talent added")
    elif kind == "party":
        expect([r["investigator_id"] for r in rolls] == [g.iid[P], g.iid[E]] and peer["san_current"] == 41,
               "expected one SAN roll per prompted player and 4 lost on the second")
    elif kind == "draft":
        expect([r["char_str"] for r in state["investigators"].values() if r["name"] == D.HERO]
               == [60 if g.standard else 85], "draft characteristics were not saved")
    elif kind == "editor":
        expect(hero["name"] == "Robin" and hero["age"] == 34, "biography was not saved")
    elif kind in ("weapon section", "weapon entrance"):
        expect(not public, "a private weapon section was posted in the channel")
        expect(effects(state) == g.weapon_start, "restoring the selected weapon changed the sheet")
    elif kind in SHEET_PAGES:
        expect(any(shows(line, g.lang == "zh") for line in g.log), "the Backstory page was never shown")
        posted = [m for step in g.log for m in step["messages"] if m.get("embeds") and not m.get("private")]
        if kind == "public sheet":      # the owner's post turned in place (turned() checks which), or reposted
            expected = g.sheet_repost or g.sheet_post
            expect(all(m.get("message") == expected and len(m["embeds"]) == 1
                       and m["kind"] in ("edit_message", "send_message") for m in posted)
                   and sum(m["kind"] == "send_message" for m in posted) == int(g.sheet_repost is not None),
                   "unexpected public sheet post or edit")
        else:
            expect(not posted, "a private sheet was posted, or a post edited, in the channel")
    elif kind == "announcement":
        expect(sum("73" in (m.get("content") or "") for m in public) == 1 and
               not any(r["delivery"] == "pending" for r in state["sheet_outbox"].values()),
               "expected one delivery of the skill change and no pending announcement")


def check_log(lines, failures):
    for line in lines:
        if "something went wrong" in D.encode(line["messages"]).lower():
            failures.append(f"step {line['step']} {line['action']}: {answer(line)}")


def problem(g, exc):
    return f"{exc!r} after {g.line['action']}: {answer(g.line)}" if g.log else repr(exc)


def compare(result, once, end):
    failures = result["failures"]
    actual = result["actual"] = effects(end)
    expected = result.get("expected", {}).copy()
    if expected and "195_event_kinds.py" in result["migrations"]:
        # The old fixtures train skills and make Keeper edits. Translate only
        # their expected kind column, independently of the migration code.
        aliases = read_aliases(Path(__file__).with_name("event_kinds_195.txt"))
        kinds = {old[3:]: new[3:] for old, new in aliases.items()
                 if new in ("ev_sheet_skill", "ev_keeper_skill")}
        expected["campaign_events"] = [[kinds.get(k, k), iid, field]
                                       for k, iid, field in expected["campaign_events"]]
    for table, rows in actual.items():
        if once[table] != rows:
            failures.append(f"repeat changed {table}")
        if expected and rows != expected[table]:
            failures.append(f"{table} differ from uninterrupted play")

    # A second draw may be refused at Add, leaving a perfectly ordinary sheet.
    # Compare the dice consumed as well as the writes.
    if "expected" in result:
        remaining = Counter((low, high) for line in result["uninterrupted"] for low, high, _ in line["dice"])
        for line in result["upgrade"]:
            for low, high, _ in line["dice"]:
                remaining[low, high] -= 1
                if remaining[low, high] < 0 or line["step"] >= result["repeat_from"]:
                    reply = answer(line).partition("\n")[0]
                    failures.append(f"extra dice at {line['action']}: {reply}")
                    break


async def make(file, kind, std, zh, result):
    with D.prepared_db(D.seed, in_memory=True) as (uri, fixtures), closing(D.connect(uri)) as db:
        g = Table(await D.offline_bot(uri), db, fixtures, std, zh, result["setup"])
        try:
            await g.characters()
            with patch.object(D.play, "it", g.interaction):
                if kind in draft_addresses.CASES:
                    with draft_addresses.dice():
                        await draft_addresses.prepare(g, kind)
                        draft_addresses.issued(g, kind)
                elif kind in RANDOM_POSTS:
                    await random_posts(g, kind)
                else:
                    live = await prepare(g, kind)
                with closing(D.sqlite_open(file)) as dst:
                    db.backup(dst)
                saved = dict(fixtures=fixtures, channel=g.ch, n=g.n, next_id=next(g.ids),
                             messages={str(mid): g.queued[mid] if mid in g.queued else m.save()
                                       for mid, m in g.messages.items()},
                             forms=g.forms, targets=g.targets)
                result["saved"] = saved
                if kind in draft_addresses.CASES:
                    return
                if kind in TABLE_POSTS or kind in RANDOM_POSTS or kind in ("waiting", "history", "help"):
                    return
                start = g.state()
                if kind == "announcement" and not any(r["delivery"] == "pending"
                                                      for r in start["sheet_outbox"].values()):
                    raise D.Missing("no pending sheet change")
                result["initial"] = effects(start)
                g.log = result["uninterrupted"]
                g.write = g.log.append
                await finish(g, kind, live=live)
                result["expected"] = effects(g.state())
        finally:
            await g.bot.close()


async def pending_removal(g, recovery, rollback):
    """Confirm the very same question on the previous release, then on the upgraded one."""
    mid, cid, who = recovery.saved["targets"]["~Confirm"]
    await recovery.press(mid, cid, who)
    messages = [m for m in g.line["messages"] if m["kind"] != "defer"]
    if rollback:
        if len(messages) != 1 or not messages[0].get("private") or not any(word in answer(g.line) for word in NEWER):
            recovery.problems.append("missing private rollback advice for pending removal: " + answer(g.line))
    else:
        if not any(m.get("private") and m.get("message") == mid and m.get("content") == "Saved." for m in messages):
            recovery.problems.append("upgraded Confirm did not replace its original question")
        await recovery.press(mid, cid, who)
        if "already saved" not in answer(g.line):
            recovery.problems.append("upgraded Confirm did not report its saved answer on repeat")
    status = g.db.execute(
        "SELECT q.status, count(r.request) FROM question_records q LEFT JOIN receipts r "
        "ON r.confirmation=json_extract(q.snapshot,'$.button') WHERE q.kind='confirm' "
        "AND json_extract(q.snapshot,'$.button')=? GROUP BY q.question_id", (D.bare_id(cid),)).fetchall()
    if list(map(tuple, status)) != [("open", 0) if rollback else ("answered", 1)]:
        recovery.problems.append(f"unexpected removal question and receipts: {status}")
    clubs = g.db.execute("SELECT count(*) FROM investigator_weapons WHERE investigator_id=? AND name='Club'",
                         (g.iid[P],)).fetchone()[0]
    if clubs != int(rollback):
        recovery.problems.append("unexpected Club count after pending removal")


async def press(file, kind, std, zh, result, *, rollback=False):
    if kind == "draft switch back":
        # Reopening the same warning twice would share one question. Exercise both real
        # buttons independently, with the original quote still open on each press.
        copy = file.with_name("cancel " + file.name)
        shutil.copyfile(file, copy)
        saved = result["saved"]
        for label, target in saved["targets"].items():
            branch = dict(result, saved=dict(saved, targets={label: target}))
            await press_saved(copy if label == "~Cancel" else file, kind, std, zh, branch, rollback=rollback)
            result["migrations"] = branch["migrations"]
        return
    await press_saved(file, kind, std, zh, result, rollback=rollback)


async def press_saved(file, kind, std, zh, result, *, rollback=False):
    saved, failures = result["saved"], result["failures"]
    with closing(D.connect(str(file))) as db:
        result["migrations"] = bootstrap(db)
        g = Table(await D.offline_bot(str(file)), db, saved["fixtures"], std, zh, result["upgrade"])
        g.ch, g.n = saved["channel"], saved["n"]
        for mid, data in saved["messages"].items():
            Message.load(g, mid, data)
        g.ids = itertools.count(saved["next_id"])
        recovery = Recovery(g, kind, saved, failures)
        start = g.state()
        if kind in ("weapon section", "weapon entrance"):
            g.weapon_start = effects(start)
        try:
            with patch.object(D.play, "it", g.interaction):
                await g.restart()
                if kind in draft_addresses.CASES:
                    with draft_addresses.dice():
                        return await draft_addresses.check(g, kind, recovery)
                if (kind in ("single", "shots", "shooter luck")
                        and not Path("apps/discord_bot/play/combat/damage_offers.py").exists()
                        and D.bare_id(saved["targets"]["apply_button"][1]).startswith("jd:")):
                    from engine.text.i18n import render
                    for key in ("armour_button", "apply_button"):
                        await recovery.press(*saved["targets"][key])
                        messages = g.line["messages"]
                        if (effects(start) != effects(g.state()) or len(messages) != 1 or not messages[0]["private"]
                                or messages[0]["content"] != render("control_newer", g.lang)):
                            failures.append(f"{key} must explain rollback privately without writing")
                    return
                if kind in TABLE_POSTS:
                    (mid, cid, who), = saved["targets"].values()
                    before = effects(start)
                    await recovery.press(mid, cid, who)
                    after = effects(g.state())
                    if not Path("cocbot/pulp/table_results.py").exists() and D.bare_id(cid).startswith("jd:"):
                        from engine.text.i18n import render
                        messages = g.line["messages"]
                        if (after != before or len(messages) != 1 or not messages[0]["private"]
                                or messages[0]["content"] != render("control_newer", "both" if kind.endswith("both") else g.lang)):
                            failures.append("rollback must refuse a newer table choice privately without writing")
                        return
                    # A pre-decision Battered re-offer had no link to the original application.
                    if kind == "table replaced" or (kind == "table battered" and not D.bare_id(cid).startswith("jd:")):
                        messages = g.line["messages"]
                        word = "original HP" if kind == "table battered" else "replaced"
                        if not any(m["private"] and word in m["content"] for m in messages):
                            failures.append("missing private explanation for old post")
                        if any(m["kind"] != "edit" and not m["private"] for m in messages):
                            failures.append("published a refusal")
                        if kind == "table battered" and db.execute(
                                "SELECT hp_current FROM investigators WHERE name='Ada'").fetchone()[0] != 12:
                            failures.append("guessed a baseline on an unlinked old reversal")
                        if not any(c["disabled"] for m in messages if m["kind"] == "edit" for c in m["controls"]):
                            failures.append("old post stayed live")
                        return
                    if kind == "table robbed":
                        if not any("珍视之物" in m["content"] for m in g.line["messages"]):
                            failures.append("wrong reading language")
                        return
                    if kind == "table battered":
                        # Both sides can now carry the original 16 HP through the reversal at 12.
                        hp = db.execute("SELECT hp_current FROM investigators WHERE name='Ada'").fetchone()[0]
                        ok = hp == 8 and any(
                            m["kind"] == "edit" and any(c["disabled"] for c in m["controls"])
                            for m in g.line["messages"])
                    elif kind in ("table apply", "table hit"):
                        old = db.execute("SELECT hp_current FROM investigators WHERE name='Ada'").fetchone()[0]
                        ok = old == 22
                    else:
                        labels = [row[0] for row in db.execute("SELECT label FROM campaign_conditions WHERE removed_at IS NULL")]
                        if kind == "table mark":
                            ok = ("Rage, 5 轮" if zh else "Rage, 5 rounds") in labels
                        elif kind.startswith("table picked"):
                            ok = len(labels) == 1 and labels[0].startswith("Phobia: ") and (
                                "Ablutophobia" in labels[0] if not zh else "Ablutophobia" not in labels[0])
                        else:
                            ok = not labels
                    if not ok or before == after:
                        failures.append("wrong original table result after upgrade")
                    await recovery.press(mid, cid, who)
                    if effects(g.state()) != after or not all(m["private"] for m in g.line["messages"]):
                        failures.append("repeat of an upgraded table control changed play or replied publicly")
                    return
                if kind == "pending removal":
                    await pending_removal(g, recovery, rollback)
                    expected = result["initial" if rollback else "expected"]
                    if effects(g.state()) != expected:
                        failures.append("pending removal changed the wrong records")
                    return
                if kind in RANDOM_POSTS:
                    await check_random_posts(g, kind, recovery)
                    return
                if kind == "help":
                    return await check_help(g, recovery, saved, failures, start)
                if kind == "history":
                    return await check_history(g, recovery, saved, failures, result.setdefault("notes", []))
                if kind == "waiting":
                    for name, (mid, cid, who) in saved["targets"].items():
                        await recovery.press(mid, cid, who)
                        check_waiting(g.line, name, cid, saved["messages"][str(mid)], failures)
                    return
                if kind in ("luck", "psychic resist") and not Path("apps/discord_bot/play/rolls/luck_offers.py").exists():
                    mid, cid, who = saved["targets"]["luck_button"]
                    if D.bare_id(cid).startswith("jg:"):
                        await recovery.press(mid, cid, who)
                        from engine.text.i18n import render
                        messages = g.line["messages"]
                        if (len(messages) != 1 or not messages[0]["private"]
                                or messages[0]["content"] != render("action_gone", g.lang)
                                or effects(start) != effects(g.state())):
                            failures.append("unknown offer did not refuse privately without writing")
                        return
                if kind in ("push", "tick") and not Path("engine/discord/action_groups.py").exists():
                    mid, cid, who = saved["targets"][kind + "_button"]
                    if D.bare_id(cid).startswith("jg:"):
                        await recovery.press(mid, cid, who)
                        from engine.text.i18n import render
                        messages = g.line["messages"]
                        if (len(messages) != 1 or not messages[0]["private"]
                                or messages[0]["content"] != render("control_newer", "both" if kind.endswith("both") else g.lang)
                                or effects(start) != effects(g.state())):
                            failures.append("newer control did not refuse privately without writing")
                        return
                if kind == "concealed":
                    if any(m.get("embeds") and not m["private"] for m in saved["messages"].values()):
                        failures.append("the concealed check was posted publicly before the restart")
                    for who in (P, E):
                        await g.cmd("rolls", who=who)
                        if "Spot Hidden" in D.encode(g.line["messages"]):
                            failures.append("player saw concealed check in recent rolls")
                        await g.detail(who, 1)
                        if any(m.get("embeds") or m.get("controls") or "27" in (m.get("content") or "")
                               for m in g.line["messages"]):
                            failures.append("player saw concealed check: " + answer(g.line))
                if any(who == K for _, _, who in saved["targets"].values()):
                    await g.keep("panel")
                completed = False
                try:
                    await finish(g, kind, recovery=recovery)
                    completed = True
                except Exception as exc:
                    failures.append(problem(g, exc))
                    result["traceback"] = traceback.format_exc()
                await recovery.sweep()
                once = effects(g.state())
                result["repeat_from"] = g.n + 1
                await recovery.sweep(repeat=True, completed=completed)
                end = g.state()
                result["final"] = D.delta(start, end)
                compare(result, once, end)
                verify(g, kind, end, failures)
                if kind in CAMPAIGN_POSTS:
                    (_, custom, _), = saved["targets"].values()
                    key = int(D.bare_id(custom).split(":")[1])
                    expected = {"join request": "approve", "deny request": "confirm"}.get(kind, kind.split()[1])
                    settled = db.execute("SELECT status,answer FROM question_records WHERE question_id=?",
                                         (key,)).fetchone()
                    if not settled or tuple(settled) != ("answered", expected):
                        failures.append("the original campaign question did not settle")
        finally:
            await g.bot.close()


async def worker(mode, folder):
    index = folder / "results.json"
    results = {} if mode == "make" else json.loads(index.read_text(encoding="utf8"))
    pending = mode.startswith("pending-")
    mode = mode.removeprefix("pending-")
    # The permanent writer and offer runner use epoch seconds, the game uses datetime.
    with (patch.object(sqlite3, "connect", D.timed_db), patch.object(D, "Message", Message),
          patch.object(time, "time", lambda: D.instant.timestamp())):
        for kind, std, zh in ([("pending removal", False, False)] if pending else sequences()):
            if mode == "restart" and kind not in RANDOM_POSTS:
                continue
            name = kind + (" 7e" if std else " pulp") + (" zh" if zh else "")
            result = results.setdefault(name, dict(setup=[], uninterrupted=[], upgrade=[], failures=[]))
            D.instant = D.epoch
            D.game_dice.set_rng(D.SeqRandom([]))
            file = folder / (name + ".db")
            try:
                if mode == "make":
                    await make(file, kind, std, zh, result)
                elif "saved" not in result:
                    continue
                elif mode == "restart":
                    result["restart"] = []
                    copy = folder / ("restart " + file.name)
                    shutil.copyfile(file, copy)
                    await press(copy, kind, std, zh, dict(result, upgrade=result["restart"]))
                else:
                    await press(file, kind, std, zh, result, rollback=mode == "rollback")
                    if kind in RANDOM_POSTS:
                        before, after = result["restart"], result["upgrade"]
                        if kind == "roll buttons":
                            before, after = list(weapon_results(before)), list(weapon_results(after))
                        if kind == "roll buttons" and "push" in result["saved"]["targets"] and before != after:
                            # The first button is a Push superseded by the later check.
                            messages = after[1]["messages"]
                            if (len(messages) != 1 or not messages[0]["private"]
                                    or "Only the latest roll" not in messages[0]["content"]
                                    or after[1]["post"] != before[1]["post"]):
                                result["failures"].append("old Push did not explain the later roll")
                            before, after = before[2:], after[2:]
                        if (kind.startswith("free draw") and not Path("cocbot/pulp/table_results.py").exists()
                                and D.bare_id(result["saved"]["targets"]["add"][1]).startswith("jd:")):
                            continue  # the private newer-version refusal and unchanged talents are checked above
                        if kind == "roll buttons" and "retry luck" in result["saved"]["targets"]:
                            # Each old opener has been overtaken by another roll on the same sheet.
                            targets = result["saved"]["targets"]
                            for i, name in enumerate(targets, 1):
                                if name not in ("retry luck", "luck", "offers", "hit luck", "heal luck"):
                                    continue
                                messages = after[i]["messages"]
                                mid = str(targets[name][0])
                                if (len(messages) != 1 or not messages[0]["private"]
                                        or messages[0]["kind"] != "send_message"
                                        or messages[0]["content"] != "⚠️ You have rolled again with this investigator "
                                                                     "since; Luck can only be spent on the latest roll."
                                        or messages[0]["embeds"] or messages[0]["controls"]
                                        or after[i]["post"] != result["saved"]["messages"][mid]
                                        or before[i]["action"] != after[i]["action"] or after[i]["dice"]):
                                    result["failures"].append(f"{name} did not explain the later roll privately")
                            unchanged = [0] + [i for i, name in enumerate(targets, 1)
                                               if name not in ("retry luck", "luck", "offers", "hit luck", "heal luck")]
                            before, after = ([log[i] for i in unchanged] + log[len(targets)+1:]
                                             for log in (before, after))
                        if kind in ("roll buttons", "ammunition") and not has_options():
                            # The older executable has no reader for the new private option. Its refusal
                            # is checked above. Compare every other control, including untouched posts.
                            skip = {i for i, target in enumerate(result["saved"]["targets"].values(), 1)
                                    if D.bare_id(target[1]).startswith(("ja:", "weapon:"))}
                            before, after = ([row for i, row in enumerate(log) if i not in skip]
                                             for log in (before, after))
                        if kind in RESTART_CHANGES and len(before) == len(after):
                            before = list(before)
                            for i, name in enumerate(result["saved"]["targets"], 1):
                                if before[i] == after[i]:
                                    continue
                                if (old_screen_transition(result["saved"], name, before[i], after[i])
                                        or kept_public_post(result["saved"], name, before[i], after[i])
                                        or name in RESTART_CHANGES[kind]
                                        and changed_restart(kind, result["saved"], name, before[i], after[i])):
                                    before[i] = after[i]  # local comparison only, keep both original logs
                        if before != after:
                            result["failures"].append("reply or post differs from restarting the old bot")
            except Exception as exc:
                result["failures"].append(f"{mode}: {exc!r}")
                result[mode + "_traceback"] = traceback.format_exc()
            stages = {"make": ("setup", "uninterrupted"), "restart": ("restart",), "press": ("upgrade",),
                      "rollback": ("upgrade",)}
            for stage in stages[mode]:
                check_log(result[stage], result["failures"])
    index.write_text(json.dumps(results, ensure_ascii=False), encoding="utf8")


if __name__ == "__main__":
    asyncio.run(worker(sys.argv[2], Path(sys.argv[3])))

