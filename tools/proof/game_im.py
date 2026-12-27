"""The second game's adapter (Imperium Maledictum): its harness (offline_im.py), fixtures, facts, inventory, casebook."""
from contextlib import contextmanager
import importlib.util
import json
from pathlib import Path
import re

if __package__:
    from . import balances_im, casebook, facts_im, games, inventory_im, offline_game
else:
    import balances_im
    import casebook
    import facts_im
    import games
    import inventory_im
    import offline_game

HERE = Path(__file__).resolve().parent
NAME, LABEL = "im", "Imperium Maledictum"
CASE_PREFIX = "im_"
UI = ("apps.im_bot.", "engine.discord.")                 # where controls are built
PACKAGES = ("engine.", "imbot.", "apps.im_bot.")          # whose exceptions count as refusals
# Command options that carry a stored number, by handle group.
HANDLES = {"sheet": "sheet", "campaign": "campaign", "number": "roll", "contest": "contest", "critical": "critical", "weapon": "weapon",
           "target": "sheet", "patient": "sheet", "row": "affliction", "card": "sheet", "request": "question", "task": "task"}
ACTIONS = True       # each press names its callback, so coverage can tell controls with one caption apart
FOUR_WAYS = True     # coverage enforces that every control the tape shows is attempted every way (FOUR_WAYS_KINDS)
# Every kind of question the game asks (tools/proof/driver.py::question): coverage fails on one not attempted every
# way, or one shown and not listed here. tests/test_proof.py checks that every reason the game's code gives a question
# is in one of them.
QUESTIONS = (
    "extended/gm//extended/False/", "extended/extended//extended/False/",
    "roll/answer/superiority/superiority/False/channel", "roll/answer_p/superiority/superiority/False/private",
    "roll/answer/effect_1/effects/False/channel", "roll/answer_p/effect_1/effects/False/private",
    "roll/start_test//effects/False/channel", "sheet/recover//heal/False/change:",
    "sheet/recover//treatment/False/change:",
    "roll/answer/burn/burn/False/channel", "roll/answer_p/burn/burn/False/private",
    "roll/start_test//burn/False/channel", "roll/start_test//burn/True/invitation channel",
    "roll/start_test//restricted/False/channel", "roll/start_test//restricted+burn/False/channel",
    "roll/start_test//restricted/True/invitation channel",
    "sheet/delete//delete/False/delete:", "sheet/finish//blanks/False/finish:",
    "sheet/edit//xp/False/change:", "sheet/refund//xp/False/change:xp", "sheet/take//xp/False/change:xp",
    "sheet/xp_award//xp/False/change:", "sheet/xp_manual//xp/False/change:",
    "sheet/gm//cast/False/change:", "sheet/edit//standing/False/change:", "sheet/remove//standing/False/change:standing",
    "sheet/fate_other//burn/False/change:", "sheet/heal//heal/False/change:", "sheet/session//session/False/change:",
    "sheet/power//repaired/False/change:armour",   # a collapsed force field switched on as repaired (W18)
    *(f"sheet/remove//remove/False/change:{section}"
      for section in ("armour", "conditions", "critical", "gear", "special", "weapons", "talents", "afflictions")),
    "sheet/corr_burn//burn/False/change:",
)
TABLES = {"sheet": ("characters", "character_id"), "roll": ("tests", "test_id"), "contest": ("contests", "contest_id"),
          "campaign": ("campaign_records", "campaign_id"), "question": ("question_records", "question_id"),
          "affliction": ("im_afflictions", "affliction_id"), "task": ("im_tasks", "task_id"),
          "critical": ("im_critical_wounds", "critical_id"), "weapon": ("im_weapons", "weapon_id")}
facts = facts_im
Balances = balances_im.Balances
check_reference = facts_im.check_reference


class links:
    """Every link in this game's facts is a handle when it is read. Nothing waits for the step's end."""
    def __init__(self, raw):
        pass

    def resolve(self, facts):
        return facts


def open_tree(root, install):
    spec = importlib.util.spec_from_file_location("offline_im", HERE / "offline_im.py")
    r = importlib.util.module_from_spec(spec)
    install(r)
    spec.loader.exec_module(r)
    r.im_sheet = importlib.import_module("imbot.sheet")
    return r


async def registration():
    r = offline_game.harness()
    with r.prepared_db(r.seed) as (uri, _):
        bot = await r.offline_bot(uri)
        try:
            return bot.tree
        finally:
            await bot.close()


def header(r):
    """The game, and a fingerprint of the content the harness installed (the fixture as tests/im_screens.py widens it),
    so a change to the invented content stops playback at its header, even where no case reads it."""
    import hashlib
    return dict(game=NAME, content=hashlib.sha256(r.CONTENT.read_bytes()).hexdigest())


def absent(g, group, number):
    """A number a case types on purpose that names no row of its group (a missing roll, contest or wound). It must be
    below the first stored number of every renumbering (offline_im.FIRST, and each shift only moves numbers up), so
    it can never name a row, nor be read as one in shown text (facts_im matches four digits and more)."""
    table, key = TABLES[group]
    if g.db.execute(f"SELECT 1 FROM {table} WHERE {key}=?", (number,)).fetchone() is not None:
        return False
    if number >= g.r.FIRST:
        raise ValueError(f"{number} names no {group} row, but a number meant to name none must be below "
                         f"{g.r.FIRST}: a renumbering could give a row that number")
    return True


def cases(r, exclusions=()):
    return casebook.selected(casebook.discover(belongs=games.claimed(CASE_PREFIX)), exclusions)


def spec(name, standard, zh):
    if standard or zh:
        raise ValueError(f"{name}: the second game has one ruleset and one language")
    return dict(scenario=name, standard=False, language="en", sheets=False, recovery=True, added=True, fixture="en")


def classes(r):
    return r.Game, r.Game


def inventory(root, tree, r):
    inv = inventory_im.build(root, tree, r)
    for name in QUESTIONS:
        inv.add("question", name, "tools/proof/game_im.py")
        inv.items["question"][name]["uses"] = 1
    return inv


def actor(r, label):
    return label


async def restart(g):
    """The tape decides whether the ready event runs alone or with a press on an old post."""
    uri = g.bot.db_path
    await g.bot.close()
    g.live.clear()
    g.bot = await g.r.offline_bot(uri)


def tolerate(r, name, g, exc, emit):
    return False


@contextmanager
def randomness(r):
    yield     # every die comes from the engine's dice, which each step feeds


def suggestion(ids, option, choice):
    label, value = choice.name, choice.value
    group = {"sheet": "sheet", "contest": "contest", "critical": "critical", "weapon": "weapon", "target": "sheet",
             "card": "sheet", "campaign": "campaign", "task": "task"}.get(option)
    if group and str(value).isdecimal():
        label = re.sub(r"\(#(\d+)\)$", lambda m: f"(#⟨{ids.get(group, m[1])}⟩)", label)
        label = re.sub(r"^#(\d+) ·", lambda m: f"#⟨{ids.get(group, m[1])}⟩ ·", label)
        value = ids.get(group, value)
    elif option == "subject" and isinstance(value, str):
        value = re.sub(r"^@(\d+):", lambda m: f"@⟨{ids.get('sheet', m[1])}⟩:", value)
        value = re.sub(r"\brow:(\d+)$", lambda m: f"row:⟨{ids.get('spec', m[1])}⟩", value)
        label = re.sub(r" #(\d+) \(", lambda m: f" #⟨{ids.get('sheet', m[1])}⟩ (", label)
    return dict(label=label, value=value)


class Setup:
    def __init__(self, game, db):
        self.game, self.db = game, db

    def __getattr__(self, key):
        return getattr(self.db, key)


def prepare(g, instructions):
    """Replay the casebook's fixture changes, each a named change the harness makes before the step's input."""
    for op, *args in instructions:
        values = args.pop()["values"] if args and isinstance(args[-1], dict) and "values" in args[-1] else {}
        FIXTURES[op](g, *(g.reader.ids.raw[a["handle"]] if isinstance(a, dict) and "handle" in a else a for a in args),
                     **values)
        g.db.commit()
        known(g)


def known(g):
    """Rows a fixture made get their handles now, in row order, so the step's own options can name them.
    Recording and playback both call this after each fixture change, so the handles are the same."""
    for table, key, group in facts_im.KNOWN:
        for n, in g.db.execute(f"SELECT {key} FROM {table} ORDER BY {key}").fetchall():
            g.reader.ids.get(group, n)


def _owner(g, who):
    return str(g.uid(who))


def _number(g, name):
    rows = g.db.execute("SELECT character_id FROM characters WHERE name=? ORDER BY character_id DESC", (name,)).fetchall()
    if not rows:
        raise LookupError(f"no sheet named {name}")
    return rows[0][0]


def _sheet(g, name, who, wounds, scores, fate):
    """A finished sheet with wound scores, as tests/im_wounds.py::sheet makes one (names stay as given)."""
    n = g.db.execute("INSERT INTO characters(owner,name,variant) VALUES (?,?,'im')", (_owner(g, who), name)).lastrowid
    g.db.execute("INSERT INTO im_sheets(character_id,fate_total,fate_now,fate_extra,finished,wounds) VALUES (?,?,?,?,1,?)",
                 (n, *fate, wounds))
    g.db.executemany("INSERT INTO im_characteristics VALUES (?,?,?)",
                     [(n, short, score) for short, score in scores.items() if score])


def _rename(g, old, new):
    g.db.execute("UPDATE characters SET name=? WHERE character_id=?", (new, _number(g, old)))


def _training(g, name, skill):
    g.db.execute("INSERT INTO im_skills(character_id,name,advances) VALUES (?,?,1)", (_number(g, name), skill))


def _score(g, name, short, score):
    g.db.execute("INSERT INTO im_characteristics VALUES (?,?,?) ON CONFLICT DO UPDATE SET score=excluded.score",
                 (_number(g, name), short, score))


def _finished(g, name, value):
    g.db.execute("UPDATE im_sheets SET finished=? WHERE character_id=?", (value, _number(g, name)))


def _fate(g, name, total, now, extra):
    g.db.execute("UPDATE im_sheets SET fate_total=?, fate_now=?, fate_extra=? WHERE character_id=?",
                 (total, now, extra, _number(g, name)))


def _wounds(g, name, location, severity, entry, count, treated):
    g.db.executemany("INSERT INTO im_critical_wounds(character_id,location,severity,entry,treated) VALUES (?,?,?,?,?)",
                     [(_number(g, name), location, severity, entry, treated)] * count)


def _specialisation(g, name, skill, special, subject, advances):
    g.db.execute("INSERT INTO im_specialisations(character_id,skill,name,subject,advances) VALUES (?,?,?,?,?)",
                 (_number(g, name), skill, special, subject, advances))


def _highest(g, name):
    """A Critical Wound with the largest row number SQLite allows (tests/im_wounds.py::many_rows)."""
    g.db.execute("INSERT INTO im_critical_wounds(critical_id,character_id,location,severity,entry) "
                 "VALUES (?,?,'Drum',1,'wood-1')", (2**63 - 1, _number(g, name)))


def _overloaded(g, name):
    n = _number(g, name)
    g.db.execute("UPDATE im_sheets SET sundries=7 WHERE character_id=?", (n,))
    g.db.execute("INSERT INTO im_conditions(character_id,name,grade,load) VALUES (?,'Inky',1,1)", (n,))


def _talent_rows(g, name, count):
    """Near the storage limit, or many different reminders on a single subject."""
    g.db.executemany("INSERT INTO im_talents(character_id,entry,taking,source,waived) VALUES (?,?,?,'play',0)",
                     [(_number(g, name), f"hem_{i}", 1) if count == 18 else (_number(g, name), "pollen", i)
                      for i in range(1, count+1)])


def _talent_state(g, name, state):
    """Reach the writer's own guards on an old screen, without the usual intervening revision bump."""
    character = _number(g, name)
    if state == "used":
        g.db.execute("UPDATE im_talents SET used=1 WHERE character_id=?", (character,))
    elif state == "later":
        g.db.execute("INSERT INTO im_talents(character_id,entry,taking,source,waived) VALUES(?,'pollen',2,'play',0)",
                     (character,))
    elif state == "gone":
        g.db.execute("DELETE FROM im_talents WHERE character_id=?", (character,))
    else:
        raise ValueError(state)


def _gear_rows(g, name, count):
    """A Gear section at its row limit (imbot/gear_sheet.py::ROW_LIMIT), each row a plain item."""
    g.db.executemany("INSERT INTO im_gear(character_id,name) VALUES (?,?)",
                     [(_number(g, name), f"Spoon {i}") for i in range(count)])


WEAPON_COLUMNS = {"loaded", "spares", "modifications", "quantity", "traits"}


def _weapon(g, name, entry, **values):
    """A taken weapon's rounds or fittings changed by hand (tests/im_gear.py sets them in SQL), found by its entry."""
    if set(values) - WEAPON_COLUMNS:
        raise ValueError(f"unknown weapon columns {sorted(set(values) - WEAPON_COLUMNS)}")
    g.db.execute(f"UPDATE im_weapons SET {', '.join(k + '=?' for k in values)} WHERE character_id=? AND entry=?",
                 (*values.values(), _number(g, name), entry))


def _armed(g, name, entry):
    """A weapon from the invented list on a sheet, as tests/im_attacks.py::weapon puts one there, loaded full."""
    row = importlib.import_module("imbot.content").content().armoury["weapons"][entry]  # the installed list
    g.db.execute("INSERT INTO im_weapons(character_id,entry,name,type,skill,specialisation,damage,bonus,range,magazine,"
                 "loaded,traits,encumbrance) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                 (_number(g, name), entry, row["name"], row["type"], row["skill"], row["specialisation"], row["damage"],
                  ",".join(row["bonus"]), row["range"], row["magazine"], row["magazine"], ",".join(row["traits"]),
                  row["encumbrance"]))


def _armoured(g, name, piece, areas, value, traits=""):
    """Armour (or a shield, with no areas) worn on a sheet, as tests/im_attacks.py::armour puts it there."""
    g.db.execute("INSERT INTO im_armour(character_id,name,areas,armour,traits) VALUES (?,?,?,?,?)",
                 (_number(g, name), piece, areas, value, traits))


def _revised(g, name):
    """A sheet changed since a post was drawn (an edit elsewhere): its revision, as every sheet change raises it."""
    g.db.execute("UPDATE characters SET revision=revision+1 WHERE character_id=?", (_number(g, name),))


def _collapsed(g, name, entry):
    """A force field that collapsed under its Overload, as an attack leaves it (imbot/attack_apply.py): off, marked."""
    g.db.execute("UPDATE im_armour SET powered=0, collapsed=1 WHERE character_id=? AND entry=?", (_number(g, name), entry))


def _later(g, seconds):
    g.later_by += seconds


def _rules(g, version, *numbers):
    """Rolls saved under rules other than those installed now (a later release changed them): the rolls named by
    their stored numbers (in the tape, their handles), or every roll when none is named."""
    if numbers:
        g.db.executemany("UPDATE tests SET rules_version=? WHERE test_id=?", [(version, n) for n in numbers])
    else:
        g.db.execute("UPDATE tests SET rules_version=?", (version,))


def _old_patron(g, mode):
    """The previous writer knew the four cells and the compact starting pairs only."""
    cid, rev, choices, data = g.db.execute(
        "SELECT campaign_id,revision,choices,gm_data FROM im_patrons").fetchone()
    p, s = json.loads(choices), json.loads(data)
    s.pop("contacts", None)
    if mode in ("creation", "full", "gaps"):
        g.db.execute("DELETE FROM im_patron_reveals WHERE campaign_id=?", (cid,))
        p.update(starting=[["Orchard", 3], ["Orchard", 4], ["Lost", 1]], contact_scores=[1])
        s["rows"][1:3] = [["Orchard", 4, "Quill", ""], ["Fog", -5, "", ""]]
        s["proposal"] = [["Orchard", 3, "", ""], ["", 4, "Quill", ""]]
        if mode == "full":
            p.update(starting=[[f"Past {i}", 2] for i in range(11)], contact_scores=[])
        if mode == "gaps":
            s["rows"][:7] = [["Quarry", -2, "", ""], ["Orchard", 3, "Quill", ""], None,
                             ["Fog", 0, "", ""], ["Later", 1, "", ""], ["Orchard", 4, "", ""], None]
    else:
        rev += 1
        s["notes"] = "Frost"
        if mode == "row":
            s["rows"][0][1] = -7
        g.db.execute("INSERT INTO im_patron_history VALUES (?,?,?,?,?)",
                     (cid, rev, _owner(g, "third"), "updated the patron.", "Earlier edit"))
    g.db.execute("UPDATE im_patrons SET revision=?,choices=?,gm_data=? WHERE campaign_id=?",
                 (rev, json.dumps(p), json.dumps(s), cid))


def _remove_assistant(g):
    def remove():
        from engine.table.roster import roster  # selected tree only
        cid, = g.db.execute("SELECT campaign_id FROM im_patrons").fetchone()
        roster(g.db).set_assistant(g.uid("third"), cid, g.uid("peer"), False)
    g.on_private = remove


def _influence_rate(g, value):
    from imbot.content import content
    if value is None:
        content().patrons.pop("test_sl_per_point", None)
    else:
        content().patrons["test_sl_per_point"] = value


def _older_standing(g, *answers):
    """An earlier handoff and the same boot-time backfill as a migrated installation."""
    from imbot import standing_data
    from imbot.content import content
    for name, contact in zip(answers[::2], answers[1::2], strict=True):
        n = _number(g, name)
        g.db.execute("INSERT INTO im_creation(character_id,handed) VALUES (?,1)", (n,))
        g.db.execute("INSERT INTO im_steps(character_id,step,choice,complete,influence,level,contact) "
                     "VALUES (?,'faction','pipers',1,'Pipers',2,?)", (n, contact))
    g.db.commit()
    standing_data.backfill(g.db, content())
    standing_data.backfill(g.db, content())


def _charts(g, installed):
    from dataclasses import replace
    from imbot import content
    cfg = content.read_file(g.r.CONTENT).corruption if installed else None
    content._loaded = replace(content.content(), corruption=cfg)


FIXTURES = {"older_standing": _older_standing, "charts": _charts, "influence_rate": _influence_rate, "training": _training,
            "old_patron": _old_patron, "remove_assistant": _remove_assistant,
            "sheet": _sheet, "rename": _rename, "score": _score, "finished": _finished, "fate": _fate,
            "wounds": _wounds, "specialisation": _specialisation, "later": _later, "rules": _rules,
            "highest": _highest, "gear_rows": _gear_rows, "weapon": _weapon, "armed": _armed, "armoured": _armoured,
            "talent_rows": _talent_rows, "talent_state": _talent_state, "overloaded": _overloaded,
            "revised": _revised, "collapsed": _collapsed}

# ID shapes older versions drew, by name, for driver.Actions.dead's legacy presses. A menu drawn before its ID got a
# part new on every draw (patron board, join requests) carries the same ID without that last part.
LEGACY = {"unsuffixed": lambda custom, view: custom.rsplit(":", 1)[0]}


class Mixin:
    """The casebook's fixture helpers. Each records its change in the next step's input and makes it now."""
    def fixture(self, op, *args, **values):
        """A stored number among the arguments is given as g.stored(group, n); the tape keeps its handle."""
        self.setup.append([op, *(dict(handle=self.reader.ids.get(a.group, a.number)) if hasattr(a, "group") else a
                                 for a in args), *([dict(values=values)] if values else [])])
        FIXTURES[op](self, *(a.number if hasattr(a, "group") else a for a in args), **values)
        self.db.commit()
        known(self)

    def sheet(self, name="Hazel", who="hero", wounds=0, fate=(3, 3, 0), **scores):
        self.fixture("sheet", name, who, wounds, {**self.r.SCORES, **scores}, list(fate))
        return self.number(name)

    def number(self, name):
        """The stored number of a sheet, to pass as a command's sheet option (the tape keeps a handle)."""
        return _number(self, name)

    def last(self, table, key, **where):
        """The highest stored number in a table (a roll, a contest, a Critical Wound), for a command option,
        among the rows whose columns equal the values given."""
        clause = " AND ".join(f"{k}=?" for k in where) or "1"
        return self.db.execute(f"SELECT max({key}) FROM {table} WHERE {clause}", tuple(where.values())).fetchone()[0]

    def has(self, table, **where):
        """Whether a row with these values is stored, as a person can see on the sheet."""
        clause = " AND ".join(f"{k}=?" for k in where) or "1"
        return self.db.execute(f"SELECT 1 FROM {table} WHERE {clause}", tuple(where.values())).fetchone() is not None

    def condition(self, sheet, name):
        """The stored number of a sheet's condition, to choose its row on the Conditions section."""
        return self.db.execute("SELECT condition_id FROM im_conditions WHERE character_id=? AND name=?",
                               (sheet, name)).fetchone()[0]

    def later(self, seconds):
        self.fixture("later", seconds)

    def person(self, item, msg):
        """An opposed roll's invitation, on the roller's public post, is for anyone but the roller. An attack's
        answers are for the player of the sheet it names (its maker for a combatant card), and its "no answer" for
        the attacker."""
        import driver
        bound = driver._unwrap(getattr(item, "callback", None))        # the roll code the press is bound to
        if (getattr(getattr(bound, "func", None), "__module__", "") == "apps.im_bot.care"
                and "character" in bound.keywords):
            # A treatment on a healer's post belongs to the patient.
            row = self.db.execute("SELECT owner FROM characters WHERE character_id=?",
                                  (bound.keywords["character"],)).fetchone()
            if row:
                for name, ids in self.players.items():
                    if str(ids[0]) == row[0]:
                        return name
        custom = getattr(bound, "keywords", {}).get("custom") or ""
        if custom.startswith("inf:open:"):
            return "third"  # primary GM of the offline patron cases
        posts = importlib.import_module("engine.discord.roll_posts")
        if msg is not None and not msg.flags.ephemeral and custom.startswith(posts.PREFIX):
            if custom.startswith(posts.TURN):
                return msg.poster
            button, _ = posts.decode(custom)
            if button.key == "answer":
                return "!" + msg.poster
            if button.key == "answer_unanswered":
                return msg.poster
            if button.key.startswith(("apply", "decline", "manual")) and button.about.kind == "test":
                # A result's Apply and Decline are for the player of the record each lands on.
                attack = importlib.import_module("imbot.attack_records").of_test(self.db, button.about.id)
                sheet = attack.attacker if button.key.endswith("_back") or button.key.startswith("apply_bw") else attack.target
                found = self.db.execute("SELECT owner FROM characters WHERE character_id=?", (sheet,)).fetchone()
                who = {str(ids[0]): name for name, ids in self.players.items()}
                return who.get(found[0], msg.poster) if found else msg.poster
            if button.key.startswith("answer_"):
                found = self.db.execute("SELECT c.owner FROM contests k JOIN characters c ON k.may = "
                                        "'named:sheet:' || c.character_id WHERE k.contest_id=?",
                                        (button.about.id,)).fetchone()
                who = {str(ids[0]): name for name, ids in self.players.items()}
                return who.get(found[0], msg.poster) if found else msg.poster
        return super().person(item, msg)

    def typed(self, i, mode):
        """A press is a component interaction and a form a modal submission, as Discord delivers them: the shared
        screens answer a press on a private screen in place of that screen only then (replies.on_private_screen)."""
        import discord
        i.type = discord.InteractionType.modal_submit if mode == "submit" else discord.InteractionType.component

    def furnish(self, channel):
        """A located channel can still post and edit, as Discord's channel object can."""
        self.bot.get_channel = self.channels.get
        self.bot.get_partial_messageable = self.room
        room = self.room(channel.id)
        channel.send, channel.get_partial_message = room.send, room.get_partial_message
        return channel

    def shows(self, text):
        """Whether the last step showed this text, as a person reads the screen before pressing."""
        for m in self.line["messages"]:
            parts = [m.get("content") or ""] + [e.get("description") or "" for e in m.get("embeds", [])]
            if any(text in part for part in parts):
                return True
        return False

    async def page(self, sheet, title, who="hero"):
        """The sheet page whose heading is **title**, walked to with Next as a person would."""
        page = await self.cmd("sheet", sheet=sheet, who=who)
        while not self.shows(f"**{title}**"):
            page = await self.press(page, "Next", who=who)
        return page

    async def wounds_page(self, sheet, who="hero"):
        """The sheet page that lists Critical Wounds and conditions (tests/im_wounds.py::wounds_page)."""
        return await self.page(sheet, "Critical Wounds", who)

    async def section(self, sheet, title, row=None, who="hero", page=None):
        """A section opened from its page's button, then a row chosen from its menu."""
        page = await self.press(await self.page(sheet, page or title, who), title, who=who)
        return await self.press(page, self.r.MENU, who=who, value=row) if row else page

    async def pick(self, posts, value, who="hero", feed=()):
        """Choose an option by its value, in whichever menu of the post offers it (the picker has two)."""
        for view, msg in reversed(posts.views):
            for item in getattr(view, "children", ()):
                if hasattr(item, "options") and any(o.value == value for o in item.options):
                    return await self.click((view, msg, item), "menu", who, value, feed)
        raise self.r.Missing(f"no menu offers {value}")

    async def fill(self, posts, *values, who="hero", feed=()):
        """Answer a form's fields in order, as a person types them."""
        return await self.submit(posts, who=who, feed=feed, **{f"#{i}": v for i, v in enumerate(values)})


SECTION_TABLES = ("im_armour", "im_conditions", "im_critical_wounds", "im_gear", "im_specialisations", "im_weapons",
                  "im_talents", "im_afflictions", "im_standing")


def shift(seed, uniform_width, cross_digits=False):
    """Each allocated table starts elsewhere in its four-digit range (offline_im.number_ranges), so every stored
    number differs and keeps its width. Two probes, each reported, never a gate on its own:
    --uniform-width moves every start to six digits, for displays whose layout depends on a number's length;
    --cross-digits starts each section table five rows below a different power of ten (9995, 99995, …), so a
    scenario with several rows crosses a digit boundary inside one table, for anything ordered by text."""
    def shifted(db):
        if db.execute("PRAGMA database_list").fetchone()[2]:
            raise ValueError("expected an in-memory fixture")
        rows = db.execute("SELECT name, seq FROM sqlite_sequence ORDER BY name").fetchall()
        sections = 0
        for i, (name, seq) in enumerate(rows, 1):
            if db.execute(f'SELECT 1 FROM "{name}" LIMIT 1').fetchone():
                raise ValueError(f"unexpected seed rows in {name}")
            if cross_digits and name in SECTION_TABLES:
                sections += 1
                value = 10 ** (3 + sections) - 6
            elif uniform_width:
                value = seq + 100000
            else:
                value = seq + 401 + i
            db.execute("UPDATE sqlite_sequence SET seq=? WHERE name=?", (value, name))
        db.commit()
        print(f"Shifted {len(rows)} tables", *(name for name, _ in rows), flush=True)
        return seed(db)
    return shifted
